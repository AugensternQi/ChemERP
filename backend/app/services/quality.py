"""Chemical documents, qualifications, complaints and compliance alerts. See DECISIONS D-23."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, exists, func, select

from app.deps import Ctx
from app.models import (Customer, Driver, InventoryBalance, InventoryBatch, LogisticsProvider, Product, QualityComplaint,
                        QualityDocument, Qualification, SalesShipment, SalesShipmentLine, Supplier, Vehicle, Warehouse)
from app.models.quality import CERT_TYPES, COMPLAINT_STATUS, QDOC_TYPES
from app.numbers import biz_today
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no
from app.services.trade_common import tenant_settings


# ------------------------------------------------------------------ documents
def create_document(ctx: Ctx, data) -> QualityDocument:
    p = get_owned(ctx, Product, data.product_id, "商品")
    sup = get_owned(ctx, Supplier, data.supplier_id, "供应商") if data.supplier_id else None
    batch = (data.batch_no or "").strip() or None
    if data.doc_type == "COA" and not batch:
        raise BizError("质检报告（COA）必须填写批号")
    if data.doc_type == "COA" and not sup:
        b = ctx.db.execute(select(InventoryBatch).where(InventoryBatch.tenant_id == ctx.tenant_id,
                                                        InventoryBatch.product_id == p.id,
                                                        InventoryBatch.batch_no == batch)).scalar_one_or_none()
        if b and b.supplier_id:
            sup = ctx.db.get(Supplier, b.supplier_id)
    title = data.title or f"{p.name} {QDOC_TYPES[data.doc_type].split(' ')[-1]}" + (f" 批号{batch}" if batch else "")
    d = QualityDocument(tenant_id=ctx.tenant_id, doc_type=data.doc_type, product_id=p.id, batch_no=batch,
                        supplier_id=sup.id if sup else None, title=title, version=data.version, language=data.language,
                        issue_date=data.issue_date, expiry_date=data.expiry_date, status="active",
                        test_results=data.test_results, remark=data.remark, created_by=ctx.user.id)
    if data.doc_type in ("SDS", "TDS"):  # a new version supersedes the active one(s) of the same language
        for old in ctx.db.execute(select(QualityDocument).where(
                QualityDocument.tenant_id == ctx.tenant_id, QualityDocument.product_id == p.id,
                QualityDocument.doc_type == data.doc_type, QualityDocument.language == data.language,
                QualityDocument.status == "active").with_for_update()).scalars():
            old.status = "superseded"
    ctx.db.add(d)
    ctx.db.flush()
    audit(ctx, "create", "quality_document", d.id, f"登记{QDOC_TYPES[d.doc_type]}：{d.title}")
    return d


def update_document(ctx: Ctx, did: int, data) -> QualityDocument:
    d = get_owned(ctx, QualityDocument, did, "文件", lock=True)
    if data.title:
        d.title = data.title
    for k in ("version", "issue_date", "expiry_date", "test_results", "remark"):
        setattr(d, k, getattr(data, k))
    audit(ctx, "update", "quality_document", d.id, f"修改文件：{d.title}")
    return d


def batch_links(ctx: Ctx, product_id: int, batch_no: str) -> dict:
    docs = ctx.db.execute(select(QualityDocument).where(
        QualityDocument.tenant_id == ctx.tenant_id, QualityDocument.product_id == product_id,
        QualityDocument.status == "active",
        ((QualityDocument.doc_type == "COA") & (QualityDocument.batch_no == batch_no)) |
        (QualityDocument.doc_type.in_(("SDS", "TDS")))).order_by(QualityDocument.doc_type)).scalars().all()
    comps = ctx.db.execute(select(QualityComplaint, Customer.name).join(Customer, Customer.id == QualityComplaint.customer_id)
                           .where(QualityComplaint.tenant_id == ctx.tenant_id, QualityComplaint.product_id == product_id,
                                  QualityComplaint.batch_no == batch_no)).all() if ctx.can("quality:read") else []
    from app.serialize import row
    return {"documents": [row(d, doc_type_label=QDOC_TYPES[d.doc_type]) for d in docs] if ctx.can("quality:read") else [],
            "complaints": [row(c, customer_name=n, status_label=COMPLAINT_STATUS[c.status]) for c, n in comps]}


# ------------------------------------------------------------------ qualifications
def _party(ctx: Ctx, party_type: str, party_id: int | None):
    if party_type == "company":
        return None, None
    if not party_id:
        raise BizError("请选择往来单位")
    if party_type == "supplier":
        return get_owned(ctx, Supplier, party_id, "供应商").id, None
    return None, get_owned(ctx, Customer, party_id, "客户").id


def save_qualification(ctx: Ctx, data, qid: int | None = None) -> Qualification:
    if data.cert_type not in CERT_TYPES:
        raise BizError("证照类型无效")
    if data.issue_date and data.expiry_date and data.expiry_date < data.issue_date:
        raise BizError("有效期不能早于发证日期")
    sid, cid = _party(ctx, data.party_type, data.party_id)
    q = get_owned(ctx, Qualification, qid, "证照", lock=True) if qid else Qualification(tenant_id=ctx.tenant_id, created_by=ctx.user.id)
    q.party_type, q.supplier_id, q.customer_id = data.party_type, sid, cid
    for k in ("cert_type", "cert_no", "issuer", "scope", "issue_date", "expiry_date", "remark"):
        setattr(q, k, getattr(data, k))
    if not qid:
        ctx.db.add(q)
    ctx.db.flush()
    audit(ctx, "update" if qid else "create", "qualification", q.id, f"{'修改' if qid else '登记'}证照：{CERT_TYPES[q.cert_type]} {q.cert_no or ''}")
    return q


# ------------------------------------------------------------------ complaints
def create_complaint(ctx: Ctx, data, idem: str | None):
    from app.services import stock
    if (e := find_by_idem(ctx, QualityComplaint, idem)):
        return e, False
    cust = get_owned(ctx, Customer, data.customer_id, "客户")
    p = get_owned(ctx, Product, data.product_id, "商品")
    batch = (data.batch_no or "").strip() or None
    sh = None
    if data.shipment_id:
        sh = get_owned(ctx, SalesShipment, data.shipment_id, "销售出库单")
        if sh.customer_id != cust.id:
            raise BizError("出库单不属于该客户")
    b = None
    if batch:
        b = ctx.db.execute(select(InventoryBatch).where(InventoryBatch.tenant_id == ctx.tenant_id,
                                                        InventoryBatch.product_id == p.id,
                                                        InventoryBatch.batch_no == batch)).scalar_one_or_none()
    d = data.complaint_date or biz_today()
    c = QualityComplaint(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "TS", d), customer_id=cust.id, product_id=p.id,
                         batch_no=batch, shipment_id=sh.id if sh else None, complaint_date=d, issue_type=data.issue_type,
                         severity=data.severity, description=data.description, status="open",
                         supplier_id=b.supplier_id if b else None, owner_id=ctx.user.id, created_by=ctx.user.id,
                         idempotency_key=idem)
    ctx.db.add(c)
    ctx.db.flush()
    audit(ctx, "create", "quality_complaint", c.id, f"质量投诉 {cust.name}：{p.name}" + (f" 批号{batch}" if batch else "")
          + f"（{data.issue_type}）", c.doc_no)
    if data.hold_batch:
        if not b:
            raise BizError("该批次不存在，无法冻结")
        if not ctx.can("quality:write"):
            raise BizError("无权限冻结批次", 403)
        if b.status != "hold":
            stock.set_hold(ctx, b.id, True, f"质量投诉 {c.doc_no}")
    return c, True


def update_complaint(ctx: Ctx, cid: int, data) -> QualityComplaint:
    c = get_owned(ctx, QualityComplaint, cid, "质量投诉", lock=True)
    if c.status == "closed":
        raise BizError("投诉已关闭", 409)
    for k in ("root_cause", "corrective_action", "resolution", "severity", "owner_id"):
        v = getattr(data, k)
        if v is not None:
            setattr(c, k, v)
    audit(ctx, "update", "quality_complaint", c.id, "更新投诉处理信息", c.doc_no)
    return c


def complaint_action(ctx: Ctx, cid: int, action: str, note: str | None) -> QualityComplaint:
    c = get_owned(ctx, QualityComplaint, cid, "质量投诉", lock=True)
    rules = {"investigate": ({"open"}, "investigating", "开始调查"), "resolve": ({"open", "investigating"}, "resolved", "处理完成"),
             "close": ({"resolved"}, "closed", "关闭"), "reopen": ({"resolved", "closed"}, "investigating", "重新打开")}
    src, dst, label = rules[action]
    if c.status not in src:
        raise BizError(f"当前状态不能{label}", 409)
    if action == "resolve" and not (c.resolution and c.root_cause):
        raise BizError("请先填写原因分析和处理结果")
    c.status = dst
    c.closed_at = datetime.now(timezone.utc) if dst == "closed" else None
    audit(ctx, action, "quality_complaint", c.id, f"投诉{label}" + (f"：{note}" if note else ""), c.doc_no)
    return c


def complaint_impact(ctx: Ctx, c: QualityComplaint) -> dict:
    """Affected-batch view: every customer that received the batch, stock still on hand, batch status, documents."""
    if not c.batch_no:
        return {"customers": [], "shipments": [], "stock": [], "batch": None}
    ships = ctx.db.execute(
        select(SalesShipment.id, SalesShipment.doc_no, SalesShipment.biz_date, SalesShipment.order_id, Customer.id,
               Customer.name, Customer.contact_name, Customer.phone, func.sum(SalesShipmentLine.qty - SalesShipmentLine.returned_qty))
        .join(SalesShipment, SalesShipment.id == SalesShipmentLine.shipment_id)
        .join(Customer, Customer.id == SalesShipment.customer_id)
        .where(SalesShipmentLine.tenant_id == ctx.tenant_id, SalesShipmentLine.product_id == c.product_id,
               SalesShipmentLine.batch_no == c.batch_no)
        .group_by(SalesShipment.id, Customer.id).order_by(SalesShipment.biz_date)).all()
    stock_rows = ctx.db.execute(select(Warehouse.name, InventoryBalance.qty).join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
                                .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBalance.product_id == c.product_id,
                                       InventoryBalance.batch_no == c.batch_no, InventoryBalance.qty > 0,
                                       Warehouse.is_virtual.is_(False))).all()
    b = ctx.db.execute(select(InventoryBatch).where(InventoryBatch.tenant_id == ctx.tenant_id,
                                                    InventoryBatch.product_id == c.product_id,
                                                    InventoryBatch.batch_no == c.batch_no)).scalar_one_or_none()
    custs: dict = {}
    for sid, dn, bd, oid, cust_id, name, contact, phone, q in ships:
        x = custs.setdefault(cust_id, {"customer_id": cust_id, "customer_name": name, "contact": contact, "phone": phone,
                                       "qty": 0, "shipments": 0, "is_complainant": cust_id == c.customer_id})
        x["qty"] += q
        x["shipments"] += 1
    from app.serialize import ser
    return ser({"batch": {"id": b.id, "status": b.status, "hold_reason": b.hold_reason, "expiry_date": b.expiry_date} if b else None,
                "customers": list(custs.values()),
                "shipments": [{"id": s[0], "doc_no": s[1], "biz_date": s[2], "order_id": s[3], "customer_name": s[5], "qty": s[8]}
                              for s in ships],
                "stock": [{"warehouse_name": w, "qty": q} for w, q in stock_rows]})


# ------------------------------------------------------------------ alerts
def alerts(ctx: Ctx) -> list[dict]:
    """Compliance alerts: expiring/expired qualifications (parties, own company, carriers), SDS due for review,
    batches in stock without COA, open complaints."""
    today = biz_today()
    days = int(tenant_settings(ctx)["cert_alert_days"])
    horizon = today + timedelta(days=days)
    out = []

    def add(kind, level, text, link, date_=None):
        out.append({"type": kind, "level": level, "text": text, "link": link, "date": date_.isoformat() if date_ else None})
    if ctx.can("quality:read"):
        q = (select(Qualification, Supplier.name, Customer.name).outerjoin(Supplier, Supplier.id == Qualification.supplier_id)
             .outerjoin(Customer, Customer.id == Qualification.customer_id)
             .where(Qualification.tenant_id == ctx.tenant_id, Qualification.expiry_date.is_not(None),
                    Qualification.expiry_date <= horizon).order_by(Qualification.expiry_date))
        for ql, sn, cn in ctx.db.execute(q).all():
            who = sn or cn or "本公司"
            exp = ql.expiry_date < today
            add("qualification", "error" if exp else "warning",
                f"{who} 的{CERT_TYPES.get(ql.cert_type, ql.cert_type)}{'已过期' if exp else '即将到期'}（{ql.expiry_date}）",
                f"/quality/qualifications?id={ql.id}", ql.expiry_date)
        for s in ctx.db.execute(select(Supplier).where(Supplier.tenant_id == ctx.tenant_id, Supplier.license_expiry.is_not(None),
                                                       Supplier.license_expiry <= horizon, Supplier.is_active)).scalars():
            if not ctx.db.execute(select(exists().where(Qualification.supplier_id == s.id, Qualification.expiry_date > s.license_expiry))).scalar():
                add("qualification", "error" if s.license_expiry < today else "warning",
                    f"供应商 {s.name} 资质证照{'已过期' if s.license_expiry < today else '即将到期'}（{s.license_expiry}）",
                    f"/suppliers?id={s.id}", s.license_expiry)
        for d, pn in ctx.db.execute(select(QualityDocument, Product.name).join(Product, Product.id == QualityDocument.product_id)
                                    .where(QualityDocument.tenant_id == ctx.tenant_id, QualityDocument.status == "active",
                                           QualityDocument.doc_type == "SDS", QualityDocument.expiry_date.is_not(None),
                                           QualityDocument.expiry_date <= horizon)).all():
            add("sds", "warning", f"{pn} 的 SDS 需复审更新（{d.expiry_date}）", f"/quality/documents?id={d.id}", d.expiry_date)
        hz = ctx.db.execute(select(Product.name).where(Product.tenant_id == ctx.tenant_id, Product.is_active, Product.is_hazardous,
                                                       ~exists().where(QualityDocument.product_id == Product.id,
                                                                       QualityDocument.doc_type == "SDS",
                                                                       QualityDocument.status == "active"))).scalars().all()
        for n in hz:
            add("sds_missing", "warning", f"危险化学品 {n} 缺少有效 SDS", "/quality/documents?doc_type=SDS")
        no_coa = ctx.db.execute(
            select(Product.name, InventoryBatch.batch_no, InventoryBatch.product_id)
            .join(Product, Product.id == InventoryBatch.product_id)
            .where(InventoryBatch.tenant_id == ctx.tenant_id,
                   exists().where(and_(InventoryBalance.product_id == InventoryBatch.product_id,
                                       InventoryBalance.batch_no == InventoryBatch.batch_no, InventoryBalance.qty > 0,
                                       InventoryBalance.tenant_id == ctx.tenant_id)),
                   ~exists().where(and_(QualityDocument.product_id == InventoryBatch.product_id,
                                        QualityDocument.batch_no == InventoryBatch.batch_no,
                                        QualityDocument.doc_type == "COA")))
            .order_by(InventoryBatch.id.desc()).limit(20)).all()
        for n, bn, pid in no_coa:
            add("coa_missing", "info", f"批次 {n} [{bn}] 在库但无质检报告（COA）",
                f"/inventory/trace?product_id={pid}&batch_no={bn}")
        for c, cn in ctx.db.execute(select(QualityComplaint, Customer.name).join(Customer, Customer.id == QualityComplaint.customer_id)
                                    .where(QualityComplaint.tenant_id == ctx.tenant_id,
                                           QualityComplaint.status.in_(("open", "investigating")))).all():
            add("complaint", "error" if c.severity == "high" else "warning",
                f"质量投诉 {c.doc_no}（{cn}，{c.issue_type}）{COMPLAINT_STATUS[c.status]}", f"/quality/complaints?id={c.id}",
                c.complaint_date)
    if ctx.can("master:read"):
        for model, label, col, name_col, link in (
                (LogisticsProvider, "物流商运输许可证", LogisticsProvider.license_expiry, LogisticsProvider.name, "/logistics/providers"),
                (Vehicle, "车辆道路运输证", Vehicle.permit_expiry, Vehicle.plate_no, "/logistics/vehicles"),
                (Driver, "司机从业资格证", Driver.qualification_expiry, Driver.name, "/logistics/drivers")):
            for n, e in ctx.db.execute(select(name_col, col).where(model.tenant_id == ctx.tenant_id, model.is_active,
                                                                   col.is_not(None), col <= horizon)).all():
                add("logistics_cert", "error" if e < today else "warning",
                    f"{n} {label}{'已过期' if e < today else '即将到期'}（{e}）", link, e)
    return out
