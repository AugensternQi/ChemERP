"""Printable documents: one data builder feeds both the browser print page and server-side PDF. See D-22.

Prices appear only when the user may see them (sales:price for sales-side documents, cost:view for purchase side);
delivery notes print without prices by default (warehouse copy) and with prices on request.
"""
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select

from app.deps import Ctx
from app.models import (Customer, Delivery, Driver, LogisticsProvider, Product, PurchaseOrder, PurchaseReceipt, Quotation,
                        SalesOrder, SalesOrderLine, SalesShipment, Supplier, Tenant, User, Vehicle, Warehouse)
from app.numbers import ZERO, money
from app.services.common import get_owned

TYPES = {"delivery_note": "送货单", "sales_order": "销售订单", "quotation": "报价单", "purchase_order": "采购订单",
         "purchase_receipt": "入库单"}


def _q(v) -> str:
    if v is None:
        return ""
    s = format(Decimal(v).normalize(), "f")
    return s


def _m(v) -> str:
    return f"{money(v):,.2f}"


def _company(ctx: Ctx) -> dict:
    t = ctx.db.get(Tenant, ctx.tenant_id)
    c = (t.settings or {}).get("company", {}) or {}
    return {"name": t.name, **{k: c.get(k) for k in ("address", "phone", "tax_no", "bank")}}


def _pkg(p: Product, qty) -> str:
    if p.package_size and p.package_unit and p.package_size > 0:
        n = Decimal(qty) / p.package_size
        return f"{_q(n.quantize(Decimal('0.01')))}{p.package_unit}"
    return ""


def _prod(ctx, ids):
    return {p.id: p for p in ctx.db.execute(select(Product).where(Product.id.in_(set(ids) or {0}))).scalars()}


def _perm(ctx: Ctx, perm: str):
    if not ctx.can(perm):
        raise HTTPException(403, f"无权限：{perm}")


def build(ctx: Ctx, doc_type: str, doc_id: int, with_price: bool = False) -> dict:
    if doc_type not in TYPES:
        raise HTTPException(404, "未知单据类型")
    return globals()[f"_{doc_type}"](ctx, doc_id, with_price)


def _delivery_note(ctx: Ctx, sid: int, with_price: bool) -> dict:
    from app.services.sales import get_visible_order
    _perm(ctx, "sales:read")
    sh = get_owned(ctx, SalesShipment, sid, "销售出库单")
    so = get_visible_order(ctx, sh.order_id)
    price = with_price and ctx.can("sales:price")
    cust = ctx.db.get(Customer, sh.customer_id)
    olines = {l.id: l for l in so.lines}
    prods = _prod(ctx, [l.product_id for l in sh.lines])
    dlv = ctx.db.execute(select(Delivery).where(Delivery.shipment_id == sh.id, Delivery.tenant_id == ctx.tenant_id)).scalar_one_or_none()
    carrier, vehicle, driver = sh.carrier, sh.vehicle_no, sh.driver
    if dlv:
        if dlv.provider_id:
            carrier = ctx.db.get(LogisticsProvider, dlv.provider_id).name
        if dlv.vehicle_id:
            vehicle = ctx.db.get(Vehicle, dlv.vehicle_id).plate_no
        if dlv.driver_id:
            d = ctx.db.get(Driver, dlv.driver_id)
            driver = f"{d.name} {d.phone or ''}".strip()
    cols = [("no", "序号", "c"), ("name", "品名 / 规格", "l"), ("cas", "CAS号", "l"), ("batch", "批号", "l"),
            ("ordered", "订单数量", "r"), ("delivered", "本次实发", "r"), ("settle", "结算数量", "r"), ("unit", "单位", "c"),
            ("pkg", "包装件数", "r")]
    if price:
        cols += [("price", "含税单价", "r"), ("amount", "金额", "r")]
    rows, tq, ts = [], ZERO, ZERO
    for i, l in enumerate(sh.lines, 1):
        p, ol = prods[l.product_id], olines[l.order_line_id]
        ordered = f"{_q(ol.unit_qty)}{ol.unit}" + (f"（{_q(ol.qty)}{p.base_unit}）" if ol.unit != p.base_unit else "")
        r = {"no": i, "name": " ".join(x for x in [p.name, p.spec, p.grade] if x), "cas": p.cas_no or "",
             "batch": l.batch_no, "ordered": ordered, "delivered": _q(l.qty), "settle": _q(l.settle_qty),
             "unit": p.base_unit, "pkg": _pkg(p, l.qty), "hazardous": p.is_hazardous}
        if price:
            r.update(price=f"{_q(ol.entry_price)}/{ol.unit}", amount=_m(l.amount))
        rows.append(r)
        tq += l.qty
        ts += l.settle_qty
    totals = [["实发合计", _q(tq)], ["结算合计", _q(ts)]]
    if price:
        totals.append(["货款合计（含税）", _m(sh.total_amount)])
        if sh.customer_charge_amount:
            totals.append(["代收运费", _m(sh.customer_charge_amount)])
    notes = ["“本次实发”为实际出库数量；“结算数量”为按客户签收/过磅确认的计价数量。",
             "请收货人核对品名、批号、数量及包装完好后签收；如有差异请在签收栏注明。"]
    if any(r["hazardous"] for r in rows):
        notes.append("本单含危险化学品，须由具备资质的承运人运输，随车携带安全技术说明书（SDS）。")
    return {"type": "delivery_note", "title": "送 货 单", "doc_no": sh.doc_no, "company": _company(ctx),
            "party_label": "收货单位", "party": {"name": cust.name, "contact": cust.contact_name, "phone": cust.phone,
                                               "address": sh.delivery_address or cust.delivery_address or cust.address},
            "meta": [["发货日期", sh.biz_date.isoformat()], ["销售订单", so.doc_no],
                     ["发货仓库", ctx.db.get(Warehouse, sh.warehouse_id).name], ["承运单位", carrier or ""],
                     ["车牌号", vehicle or ""], ["司机", driver or ""], ["运单号", dlv.doc_no if dlv else ""]],
            "columns": [{"key": k, "label": lab, "align": a} for k, lab, a in cols], "rows": rows, "totals": totals,
            "notes": notes, "signatures": ["发货人", "承运人（司机）", "收货人签收（日期）"], "with_price": price}


def _order_doc(ctx, o, lines, title, party_label, party, meta, price, notes, signatures, doc_type):
    prods = _prod(ctx, [l.product_id for l in lines])
    cols = [("no", "序号", "c"), ("name", "品名 / 规格", "l"), ("cas", "CAS号", "l"), ("qty", "数量", "r"),
            ("unit", "单位", "c")]
    if price:
        cols += [("price", "含税单价", "r"), ("amount", "金额", "r")]
    cols.append(("remark", "备注", "l"))
    rows = []
    for i, l in enumerate(lines, 1):
        p = prods[l.product_id]
        unit = getattr(l, "unit", None) or p.base_unit
        qty = getattr(l, "unit_qty", None) or l.qty
        if isinstance(l, SalesOrderLine) or hasattr(l, "entry_price"):
            qty = l.unit_qty
            up = l.entry_price
        else:
            up = l.unit_price
        r = {"no": i, "name": " ".join(x for x in [p.name, p.spec, p.grade, p.purity] if x), "cas": p.cas_no or "",
             "qty": _q(qty), "unit": unit, "remark": l.remark or ""}
        if price:
            r.update(price=_q(up), amount=_m(l.amount))
        rows.append(r)
    totals = [["合计金额（含税）", _m(o.total_amount)]] if price else []
    if price:
        totals.append(["大写", rmb_upper(o.total_amount)])
    return {"type": doc_type, "title": title, "doc_no": o.doc_no, "company": _company(ctx), "party_label": party_label,
            "party": party, "meta": meta, "columns": [{"key": k, "label": lab, "align": a} for k, lab, a in cols],
            "rows": rows, "totals": totals, "notes": notes, "signatures": signatures, "with_price": price}


def _sales_order(ctx: Ctx, oid: int, with_price: bool) -> dict:
    from app.services.sales import get_visible_order
    _perm(ctx, "sales:read")
    so = get_visible_order(ctx, oid)
    cust = ctx.db.get(Customer, so.customer_id)
    sp = ctx.db.get(User, so.salesperson_id) if so.salesperson_id else None
    return _order_doc(ctx, so, so.lines, "销 售 订 单", "客户", {"name": cust.name, "contact": cust.contact_name,
                      "phone": cust.phone, "address": so.delivery_address or cust.address},
                      [["订单日期", so.order_date.isoformat()], ["交货日期", so.delivery_date.isoformat() if so.delivery_date else ""],
                       ["业务员", sp.display_name if sp else ""], ["付款期限", f"{cust.payment_terms_days} 天"]],
                      ctx.can("sales:price"), [so.remark] if so.remark else [], ["客户确认（盖章）", "业务员", "审核"],
                      "sales_order")


def _quotation(ctx: Ctx, qid: int, with_price: bool) -> dict:
    from app.services.commercial import get_visible
    _perm(ctx, "sales:price")
    q = get_visible(ctx, Quotation, qid, "报价单")
    cust = ctx.db.get(Customer, q.customer_id)
    sp = ctx.db.get(User, q.salesperson_id) if q.salesperson_id else None
    notes = [x for x in [f"交货条款：{q.delivery_terms}" if q.delivery_terms else None,
                         f"付款条款：{q.payment_terms}" if q.payment_terms else None,
                         f"本报价有效期至 {q.valid_until.isoformat()}，价格含增值税。", q.remark] if x]
    return _order_doc(ctx, q, q.lines, "报 价 单", "客户", {"name": cust.name, "contact": cust.contact_name,
                      "phone": cust.phone, "address": cust.address},
                      [["报价日期", q.quote_date.isoformat()], ["有效期至", q.valid_until.isoformat()],
                       ["业务员", sp.display_name if sp else ""], ["电话", sp.phone if sp and sp.phone else ""]],
                      True, notes, ["报价单位（盖章）", "客户确认"], "quotation")


def _purchase_order(ctx: Ctx, oid: int, with_price: bool) -> dict:
    _perm(ctx, "purchase:read")
    po = get_owned(ctx, PurchaseOrder, oid, "采购订单")
    sup = ctx.db.get(Supplier, po.supplier_id)
    meta = [["订单日期", po.order_date.isoformat()], ["要求到货", po.expected_date.isoformat() if po.expected_date else ""],
            ["付款期限", f"{sup.payment_terms_days} 天"]]
    if po.direct_ship and po.ship_to_address:
        meta.append(["直发收货地址", po.ship_to_address])
    return _order_doc(ctx, po, po.lines, "采 购 订 单", "供应商", {"name": sup.name, "contact": sup.contact_name,
                      "phone": sup.phone, "address": sup.address}, meta, ctx.can("cost:view"),
                      ["请随货提供每批次质检报告（COA）及安全技术说明书（SDS）。"] + ([po.remark] if po.remark else []),
                      ["采购方（盖章）", "供应商确认（盖章）"], "purchase_order")


def _purchase_receipt(ctx: Ctx, rid: int, with_price: bool) -> dict:
    _perm(ctx, "purchase:read")
    rc = get_owned(ctx, PurchaseReceipt, rid, "采购入库单")
    po = ctx.db.get(PurchaseOrder, rc.order_id)
    sup = ctx.db.get(Supplier, rc.supplier_id)
    prods = _prod(ctx, [l.product_id for l in rc.lines])
    price = ctx.can("cost:view")
    cols = [("no", "序号", "c"), ("name", "品名 / 规格", "l"), ("batch", "批号", "l"), ("qty", "实收数量", "r"),
            ("settle", "结算数量", "r"), ("unit", "单位", "c")] + ([("amount", "金额", "r")] if price else [])
    rows = [{"no": i, "name": " ".join(x for x in [prods[l.product_id].name, prods[l.product_id].spec] if x),
             "batch": l.batch_no, "qty": _q(l.qty), "settle": _q(l.settle_qty), "unit": prods[l.product_id].base_unit,
             **({"amount": _m(l.amount)} if price else {})} for i, l in enumerate(rc.lines, 1)]
    return {"type": "purchase_receipt", "title": "入 库 单", "doc_no": rc.doc_no, "company": _company(ctx),
            "party_label": "供应商", "party": {"name": sup.name, "contact": sup.contact_name, "phone": sup.phone,
                                             "address": sup.address},
            "meta": [["入库日期", rc.biz_date.isoformat()], ["采购订单", po.doc_no],
                     ["仓库", ctx.db.get(Warehouse, rc.warehouse_id).name]],
            "columns": [{"key": k, "label": lab, "align": a} for k, lab, a in cols], "rows": rows,
            "totals": [["金额合计", _m(rc.total_amount)]] if price else [], "notes": [],
            "signatures": ["送货人", "仓管员", "质检"], "with_price": price}


DIGITS = "零壹贰叁肆伍陆柒捌玖"
UNITS = ["", "拾", "佰", "仟"]
BIG = ["", "万", "亿", "兆"]


def rmb_upper(v) -> str:
    """Chinese uppercase amount for printed documents, e.g. 1234.50 -> 壹仟贰佰叁拾肆元伍角整."""
    v = money(v)
    neg = v < 0
    v = abs(v)
    yuan = int(v)
    jiao, fen = int(v * 10) % 10, int(v * 100) % 10
    if yuan == 0 and jiao == 0 and fen == 0:
        return "零元整"
    parts, group_i, zero_pending = [], 0, False
    s = ""
    n = yuan
    while n > 0:
        g = n % 10000
        gs = ""
        z = False
        for i in range(4):
            d = (g // 10 ** i) % 10
            if d:
                gs = DIGITS[d] + UNITS[i] + ("零" if z and gs else "") + gs
                z = False
            else:
                z = True
        if g:
            s = gs + BIG[group_i] + ("零" if zero_pending and s else "") + s
            zero_pending = g < 1000
        else:
            zero_pending = True if s else zero_pending
        n //= 10000
        group_i += 1
    out = (s + "元") if s else ""
    if jiao:
        out += DIGITS[jiao] + "角"
    elif fen and s:
        out += "零"
    if fen:
        out += DIGITS[fen] + "分"
    else:
        out += "整"
    _ = parts
    return ("负" if neg else "") + out
