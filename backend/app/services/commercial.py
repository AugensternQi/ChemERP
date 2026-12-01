"""Inquiries, sales quotations, supplier quotations and contracts. See DECISIONS D-21.

None of these documents touch stock or AR/AP. Conversions create *draft* orders through the normal order services.
"""
from datetime import timedelta

from sqlalchemy import func, select

from app.deps import Ctx
from app.models import (Contract, ContractLine, Customer, Inquiry, InquiryLine, Product, PurchaseOrder, Quotation,
                        QuotationLine, SalesOrder, Supplier, SupplierQuote, SupplierQuoteLine, User)
from app.numbers import ZERO, biz_today, line_amount, money, price
from app.schemas.trade import OrderLineIn, PurchaseOrderIn, SalesOrderIn
from app.services import inventory
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no
from app.services.trade_common import check_products, tenant_settings
from app.services.units import resolve_factor


def _fill(ctx: Ctx, doc, lines_in, line_cls, extra=None) -> None:
    products = check_products(ctx, [l.product_id for l in lines_in])
    doc.lines.clear()
    total = ZERO
    for i, l in enumerate(lines_in, 1):
        p = products[l.product_id]
        unit, factor = resolve_factor(ctx, p, l.unit)
        amt = line_amount(l.qty, l.unit_price)
        kw = extra(p, l, factor) if extra else {}
        doc.lines.append(line_cls(tenant_id=ctx.tenant_id, line_no=i, product_id=p.id, unit=unit, unit_factor=factor,
                                  qty=l.qty, unit_price=l.unit_price, amount=amt, remark=l.remark, **kw))
        total += amt
    if hasattr(doc, "total_amount") and not isinstance(doc, Contract):
        doc.total_amount = money(total)
    return money(total)


def _own_filter(ctx: Ctx, model, stmt):
    if ctx.can("sales:read_all"):
        return stmt
    return stmt.where((model.salesperson_id == ctx.user.id) | (model.created_by == ctx.user.id))


def get_visible(ctx: Ctx, model, obj_id: int, label: str, lock: bool = False):
    obj = get_owned(ctx, model, obj_id, label, lock=lock)
    if hasattr(model, "salesperson_id") and not ctx.can("sales:read_all") and \
            ctx.user.id not in (obj.salesperson_id, obj.created_by):
        raise BizError(f"{label}不存在", 404)
    return obj


def visible_stmt(ctx: Ctx, model, stmt):
    return _own_filter(ctx, model, stmt)


def _salesperson(ctx: Ctx, cust: Customer | None, sp_id: int | None) -> int:
    if sp_id:
        return get_owned(ctx, User, sp_id, "业务员").id
    return (cust.salesperson_id if cust else None) or ctx.user.id


# ------------------------------------------------------------------ inquiries
def create_inquiry(ctx: Ctx, data, idem):
    if (e := find_by_idem(ctx, Inquiry, idem)):
        return e, False
    cust = get_owned(ctx, Customer, data.customer_id, "客户") if data.customer_id else None
    if not cust and not (data.prospect_name or "").strip():
        raise BizError("请选择客户或填写潜在客户名称")
    d = data.inquiry_date or biz_today()
    inq = Inquiry(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "XJ", d), customer_id=cust.id if cust else None,
                  prospect_name=None if cust else data.prospect_name.strip(), contact=data.contact, inquiry_date=d,
                  required_date=data.required_date, salesperson_id=_salesperson(ctx, cust, data.salesperson_id),
                  status="open", source=data.source, remark=data.remark, created_by=ctx.user.id, idempotency_key=idem)
    _fill(ctx, inq, data.lines, InquiryLine)
    ctx.db.add(inq)
    ctx.db.flush()
    audit(ctx, "create", "inquiry", inq.id, f"新建询价 {cust.name if cust else inq.prospect_name}", inq.doc_no)
    return inq, True


def update_inquiry(ctx: Ctx, inq_id: int, data):
    inq = get_visible(ctx, Inquiry, inq_id, "询价单", lock=True)
    if inq.status != "open":
        raise BizError("只有未报价的询价单可以修改", 409)
    cust = get_owned(ctx, Customer, data.customer_id, "客户") if data.customer_id else None
    inq.customer_id, inq.prospect_name = (cust.id if cust else None), (None if cust else data.prospect_name)
    inq.contact, inq.required_date, inq.source, inq.remark = data.contact, data.required_date, data.source, data.remark
    _fill(ctx, inq, data.lines, InquiryLine)
    audit(ctx, "update", "inquiry", inq.id, "修改询价单", inq.doc_no)
    return inq


def inquiry_status(ctx: Ctx, inq_id: int, action: str, reason: str | None):
    inq = get_visible(ctx, Inquiry, inq_id, "询价单", lock=True)
    rules = {"lost": ({"open", "quoted"}, "lost", "标记丢单"), "close": ({"open", "quoted"}, "closed", "关闭"),
             "reopen": ({"lost", "closed"}, "open", "重新打开")}
    src, dst, label = rules[action]
    if inq.status not in src:
        raise BizError(f"当前状态不能{label}", 409)
    inq.status = dst
    if action == "lost":
        inq.lost_reason = reason
    audit(ctx, action, "inquiry", inq.id, f"询价单{label}" + (f"：{reason}" if reason else ""), inq.doc_no)
    return inq


# ------------------------------------------------------------------ sales quotations
def effective_status(q) -> str:
    if q.status in ("draft", "sent") and q.valid_until < biz_today():
        return "expired"
    return q.status


def _ref_cost(ctx, p: Product):
    return price(inventory.avg_unit_cost(ctx, p.id) or p.purchase_price or ZERO)


def create_quotation(ctx: Ctx, data, idem):
    if (e := find_by_idem(ctx, Quotation, idem)):
        return e, False
    cust = get_owned(ctx, Customer, data.customer_id, "客户")
    if not cust.is_active:
        raise BizError("客户已停用")
    inq = None
    if data.inquiry_id:
        inq = get_visible(ctx, Inquiry, data.inquiry_id, "询价单", lock=True)
        if inq.status not in ("open", "quoted"):
            raise BizError("询价单已关闭或已成交/丢单", 409)
        if inq.customer_id and inq.customer_id != cust.id:
            raise BizError("报价客户与询价客户不一致")
    d = data.quote_date or biz_today()
    valid = data.valid_until or d + timedelta(days=int(tenant_settings(ctx)["quote_valid_days"]))
    if valid < d:
        raise BizError("有效期不能早于报价日期")
    q = Quotation(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "BJ", d), customer_id=cust.id,
                  inquiry_id=inq.id if inq else None, salesperson_id=_salesperson(ctx, cust, data.salesperson_id),
                  quote_date=d, valid_until=valid, status="draft", delivery_terms=data.delivery_terms,
                  payment_terms=data.payment_terms, remark=data.remark, created_by=ctx.user.id, idempotency_key=idem)
    _fill(ctx, q, data.lines, QuotationLine, lambda p, l, f: {"ref_unit_cost": _ref_cost(ctx, p)})
    ctx.db.add(q)
    ctx.db.flush()
    if inq:
        if not inq.customer_id:  # prospect became a customer
            inq.customer_id, inq.prospect_name = cust.id, None
        inq.status = "quoted"
    audit(ctx, "create", "quotation", q.id, f"新建报价 {cust.name} ¥{q.total_amount}，有效期至 {valid}", q.doc_no)
    return q, True


def update_quotation(ctx: Ctx, qid: int, data):
    q = get_visible(ctx, Quotation, qid, "报价单", lock=True)
    if q.status not in ("draft", "sent"):
        raise BizError("只有草稿或已发送的报价可以修改", 409)
    cust = get_owned(ctx, Customer, data.customer_id, "客户")
    q.customer_id = cust.id
    q.quote_date = data.quote_date or q.quote_date
    q.valid_until = data.valid_until or q.valid_until
    if q.valid_until < q.quote_date:
        raise BizError("有效期不能早于报价日期")
    q.delivery_terms, q.payment_terms, q.remark = data.delivery_terms, data.payment_terms, data.remark
    _fill(ctx, q, data.lines, QuotationLine, lambda p, l, f: {"ref_unit_cost": _ref_cost(ctx, p)})
    audit(ctx, "update", "quotation", q.id, f"修改报价 ¥{q.total_amount}，有效期至 {q.valid_until}", q.doc_no)
    return q


def quotation_action(ctx: Ctx, qid: int, action: str, reason: str | None):
    q = get_visible(ctx, Quotation, qid, "报价单", lock=True)
    rules = {"send": ({"draft"}, "sent", "发送"), "accept": ({"sent"}, "accepted", "客户接受"),
             "reject": ({"draft", "sent"}, "rejected", "客户拒绝"), "cancel": ({"draft", "sent", "accepted"}, "cancelled", "作废")}
    src, dst, label = rules[action]
    if q.status not in src:
        raise BizError(f"当前状态不能{label}", 409)
    if action in ("send", "accept") and effective_status(q) == "expired":
        raise BizError(f"报价已过期（有效期至 {q.valid_until}），请修改有效期后重新报价", 409)
    q.status = dst
    if action == "reject" and q.inquiry_id:
        inq = ctx.db.get(Inquiry, q.inquiry_id)
        if inq.status == "quoted":
            inq.status, inq.lost_reason = "lost", reason or "报价被拒"
    audit(ctx, action, "quotation", q.id, f"报价{label}" + (f"：{reason}" if reason else ""), q.doc_no)
    return q


def _pick(lines, ids):
    chosen = [l for l in lines if ids is None or l.id in ids]
    if not chosen:
        raise BizError("请选择要转换的明细")
    return chosen


def convert_quotation(ctx: Ctx, qid: int, data, idem):
    from app.services import sales
    if idem and (so := find_by_idem(ctx, SalesOrder, idem)):
        return so, False
    q = get_visible(ctx, Quotation, qid, "报价单", lock=True)
    if q.status not in ("draft", "sent", "accepted"):
        raise BizError("该报价已转订单、被拒或已作废", 409)
    if effective_status(q) == "expired":
        raise BizError(f"报价已过期（有效期至 {q.valid_until}），不能转订单", 409)
    lines = [OrderLineIn(product_id=l.product_id, unit=l.unit, qty=l.qty, unit_price=l.unit_price, remark=l.remark)
             for l in _pick(q.lines, data.lines)]
    cust = ctx.db.get(Customer, q.customer_id)
    so, created = sales.create_order(ctx, SalesOrderIn(
        customer_id=q.customer_id, salesperson_id=q.salesperson_id, order_date=data.order_date,
        delivery_date=data.delivery_date, delivery_address=cust.delivery_address,
        remark=f"由报价单 {q.doc_no} 转入" + (f"；{q.remark}" if q.remark else ""), lines=lines), idem)
    so.quotation_id = q.id
    q.status, q.sales_order_id = "converted", so.id
    if q.inquiry_id:
        inq = ctx.db.get(Inquiry, q.inquiry_id)
        if inq.status in ("open", "quoted"):
            inq.status = "won"
    audit(ctx, "convert", "quotation", q.id, f"报价转销售订单 {so.doc_no}", q.doc_no)
    return so, created


# ------------------------------------------------------------------ supplier quotations
def supplier_quote_status(sq) -> str:
    if sq.status == "valid" and sq.valid_until < biz_today():
        return "expired"
    return sq.status


def create_supplier_quote(ctx: Ctx, data, idem):
    if (e := find_by_idem(ctx, SupplierQuote, idem)):
        return e, False
    sup = get_owned(ctx, Supplier, data.supplier_id, "供应商")
    d = data.quote_date or biz_today()
    valid = data.valid_until or d + timedelta(days=int(tenant_settings(ctx)["quote_valid_days"]))
    if valid < d:
        raise BizError("有效期不能早于报价日期")
    sq = SupplierQuote(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "GB", d), supplier_id=sup.id, quote_date=d,
                       valid_until=valid, supplier_ref=data.supplier_ref, status="valid", remark=data.remark,
                       created_by=ctx.user.id, idempotency_key=idem)
    _fill(ctx, sq, data.lines, SupplierQuoteLine,
          lambda p, l, f: {"base_price": price(l.unit_price / f), "lead_days": l.lead_days, "min_qty": l.min_qty})
    ctx.db.add(sq)
    ctx.db.flush()
    audit(ctx, "create", "supplier_quote", sq.id, f"登记供应商报价 {sup.name}，有效期至 {valid}", sq.doc_no)
    return sq, True


def update_supplier_quote(ctx: Ctx, sid: int, data):
    sq = get_owned(ctx, SupplierQuote, sid, "供应商报价", lock=True)
    if sq.status != "valid":
        raise BizError("已作废或已转采购的报价不能修改", 409)
    sq.supplier_id = get_owned(ctx, Supplier, data.supplier_id, "供应商").id
    sq.quote_date = data.quote_date or sq.quote_date
    sq.valid_until = data.valid_until or sq.valid_until
    sq.supplier_ref, sq.remark = data.supplier_ref, data.remark
    _fill(ctx, sq, data.lines, SupplierQuoteLine,
          lambda p, l, f: {"base_price": price(l.unit_price / f), "lead_days": l.lead_days, "min_qty": l.min_qty})
    audit(ctx, "update", "supplier_quote", sq.id, "修改供应商报价", sq.doc_no)
    return sq


def void_supplier_quote(ctx: Ctx, sid: int, reason: str | None):
    sq = get_owned(ctx, SupplierQuote, sid, "供应商报价", lock=True)
    if sq.status != "valid":
        raise BizError("该报价已作废或已转采购", 409)
    sq.status = "void"
    audit(ctx, "void", "supplier_quote", sq.id, "作废供应商报价" + (f"：{reason}" if reason else ""), sq.doc_no)
    return sq


def convert_supplier_quote(ctx: Ctx, sid: int, data, idem):
    from app.services import purchase
    if idem and (po := find_by_idem(ctx, PurchaseOrder, idem)):
        return po, False
    sq = get_owned(ctx, SupplierQuote, sid, "供应商报价", lock=True)
    if supplier_quote_status(sq) != "valid":
        raise BizError("报价已过期、作废或已转采购，不能生成采购订单", 409)
    lines = [OrderLineIn(product_id=l.product_id, unit=l.unit, qty=l.qty, unit_price=l.unit_price, remark=l.remark)
             for l in _pick(sq.lines, data.lines)]
    po, created = purchase.create_order(ctx, PurchaseOrderIn(supplier_id=sq.supplier_id, order_date=data.order_date,
                                                             remark=f"由供应商报价 {sq.doc_no} 转入", lines=lines), idem)
    po.supplier_quote_id = sq.id
    sq.status, sq.purchase_order_id = "converted", po.id
    audit(ctx, "convert", "supplier_quote", sq.id, f"供应商报价转采购订单 {po.doc_no}", sq.doc_no)
    return po, created


# ------------------------------------------------------------------ contracts
def _party(ctx: Ctx, kind: str, party_id: int):
    return get_owned(ctx, Customer, party_id, "客户") if kind == "sales" else get_owned(ctx, Supplier, party_id, "供应商")


def create_contract(ctx: Ctx, data, idem):
    if (e := find_by_idem(ctx, Contract, idem)):
        return e, False
    party = _party(ctx, data.kind, data.party_id)
    if data.start_date and data.end_date and data.end_date < data.start_date:
        raise BizError("合同结束日期不能早于开始日期")
    d = data.sign_date or biz_today()
    c = Contract(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "HT", d), kind=data.kind, contract_no=data.contract_no,
                 title=data.title, customer_id=party.id if data.kind == "sales" else None,
                 supplier_id=party.id if data.kind == "purchase" else None, sign_date=data.sign_date,
                 start_date=data.start_date, end_date=data.end_date, status="draft",
                 payment_terms=data.payment_terms, delivery_terms=data.delivery_terms, quality_terms=data.quality_terms,
                 remark=data.remark, created_by=ctx.user.id, idempotency_key=idem, total_amount=ZERO)
    if data.quotation_id:
        if data.kind != "sales":
            raise BizError("只有销售合同可以关联报价单")
        q = get_visible(ctx, Quotation, data.quotation_id, "报价单")
        if q.customer_id != party.id:
            raise BizError("报价单客户与合同客户不一致")
        c.quotation_id = q.id
    lines_total = _fill(ctx, c, data.lines, ContractLine)
    c.total_amount = money(data.total_amount) if data.total_amount is not None else lines_total
    ctx.db.add(c)
    ctx.db.flush()
    audit(ctx, "create", "contract", c.id, f"新建{'销售' if c.kind == 'sales' else '采购'}合同 {party.name}：{c.title}", c.doc_no)
    return c, True


def update_contract(ctx: Ctx, cid: int, data):
    c = get_owned(ctx, Contract, cid, "合同", lock=True)
    if c.status != "draft":
        raise BizError("只有草稿合同可以修改", 409)
    if data.kind != c.kind:
        raise BizError("不能修改合同类型")
    party = _party(ctx, c.kind, data.party_id)
    c.customer_id = party.id if c.kind == "sales" else None
    c.supplier_id = party.id if c.kind == "purchase" else None
    for k in ("title", "contract_no", "sign_date", "start_date", "end_date", "payment_terms", "delivery_terms",
              "quality_terms", "remark"):
        setattr(c, k, getattr(data, k))
    lines_total = _fill(ctx, c, data.lines, ContractLine)
    c.total_amount = money(data.total_amount) if data.total_amount is not None else lines_total
    audit(ctx, "update", "contract", c.id, "修改合同", c.doc_no)
    return c


def contract_action(ctx: Ctx, cid: int, action: str, reason: str | None):
    c = get_owned(ctx, Contract, cid, "合同", lock=True)
    rules = {"activate": ({"draft"}, "active", "生效"), "complete": ({"active"}, "completed", "执行完毕"),
             "terminate": ({"draft", "active"}, "terminated", "终止"), "reopen": ({"completed"}, "active", "重新生效")}
    src, dst, label = rules[action]
    if c.status not in src:
        raise BizError(f"当前状态不能{label}", 409)
    if action == "terminate" and not (reason or "").strip():
        raise BizError("请填写终止原因")
    c.status = dst
    audit(ctx, action, "contract", c.id, f"合同{label}" + (f"：{reason}" if reason else ""), c.doc_no)
    return c


def check_order_contract(ctx: Ctx, contract_id: int | None, kind: str, party_id: int):
    if not contract_id:
        return None
    c = get_owned(ctx, Contract, contract_id, "合同")
    if c.kind != kind or (c.customer_id if kind == "sales" else c.supplier_id) != party_id:
        raise BizError("所选合同与订单的往来单位不一致")
    if c.status != "active":
        raise BizError("合同未生效或已结束，不能下单", 409)
    return c


def contract_execution(ctx: Ctx, c: Contract) -> dict:
    model = SalesOrder if c.kind == "sales" else PurchaseOrder
    ordered, n = ctx.db.execute(select(func.coalesce(func.sum(model.total_amount), 0), func.count(model.id))
                                .where(model.contract_id == c.id, model.tenant_id == ctx.tenant_id,
                                       model.status.notin_(("cancelled", "draft")))).one()
    return {"ordered_amount": money(ordered), "order_count": n,
            "remaining_amount": money(c.total_amount - ordered) if c.total_amount > 0 else None,
            "days_to_end": (c.end_date - biz_today()).days if c.end_date else None}


def contract_to_order(ctx: Ctx, cid: int, data, idem):
    from app.services import purchase, sales
    model = None
    c = get_owned(ctx, Contract, cid, "合同", lock=True)
    model = SalesOrder if c.kind == "sales" else PurchaseOrder
    if idem and (o := find_by_idem(ctx, model, idem)):
        return o, False
    if c.status != "active":
        raise BizError("合同未生效或已结束，不能下单", 409)
    if not c.lines:
        raise BizError("合同没有商品明细，请直接新建订单并选择该合同")
    lines = [OrderLineIn(product_id=l.product_id, unit=l.unit, qty=l.qty, unit_price=l.unit_price, remark=l.remark)
             for l in _pick(c.lines, data.lines)]
    remark = f"依据合同 {c.contract_no or c.doc_no}"
    if c.kind == "sales":
        cust = ctx.db.get(Customer, c.customer_id)
        o, created = sales.create_order(ctx, SalesOrderIn(customer_id=c.customer_id, order_date=data.order_date,
                                                          delivery_date=data.delivery_date,
                                                          delivery_address=cust.delivery_address, remark=remark,
                                                          lines=lines), idem)
    else:
        o, created = purchase.create_order(ctx, PurchaseOrderIn(supplier_id=c.supplier_id, order_date=data.order_date,
                                                                remark=remark, lines=lines), idem)
    o.contract_id = c.id
    audit(ctx, "convert", "contract", c.id, f"依据合同生成订单 {o.doc_no}", c.doc_no)
    return o, created
