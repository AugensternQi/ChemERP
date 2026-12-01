"""Business intelligence. Every figure is computed from posted documents (no stored aggregates); every list row can be
drilled down to source documents. Visibility: sales figures need sales:price, profit needs profit:view, purchase/
inventory values need cost:view, cash needs finance:read; salespeople without sales:read_all see only their own data."""
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Date, cast, func, literal_column, or_, select

from app.deps import Ctx, get_ctx, require
from app.models import (Allocation, Customer, Delivery, Inquiry, InventoryMovement, OpenItem, Payment, Product,
                        ProductCategory, PurchaseOrder, PurchaseOrderLine, PurchaseReceipt, PurchaseReturn, Quotation,
                        SalesOrder, SalesShipment, Supplier, SupplierQuote, SupplierQuoteLine, User, Warehouse)
from app.numbers import ZERO, D, biz_today, money, price
from app.serialize import ser
from app.services import profit as pf
from app.services.trade_common import tenant_settings

router = APIRouter(prefix="/api/reports", tags=["reports"])
GRAN = {"day": "day", "week": "week", "month": "month"}


def _range(date_from: date | None, date_to: date | None, default_days: int = 30) -> tuple[date, date]:
    t = date_to or biz_today()
    f = date_from or (t - timedelta(days=default_days - 1))
    if f > t:
        raise HTTPException(400, "开始日期不能晚于结束日期")
    if (t - f).days > 3660:
        raise HTTPException(400, "查询区间不能超过10年")
    return f, t


def _need(ctx: Ctx, *perms):
    missing = [p for p in perms if not ctx.can(p)]
    if missing:
        raise HTTPException(403, f"无权限：{', '.join(missing)}")


def _own_sp(ctx: Ctx, salesperson_id: int | None) -> int | None:
    """Salespeople without sales:read_all are limited to their own figures."""
    return salesperson_id if ctx.can("sales:read_all") else ctx.user.id


def _period(col, gran: str):
    # granularity is inlined (whitelisted) so SELECT and GROUP BY are the identical expression
    return cast(func.date_trunc(literal_column(f"'{GRAN.get(gran, 'day')}'"), col), Date)


def _periods(f: date, t: date, gran: str) -> list[date]:
    out, d = [], f
    if gran == "month":
        d = f.replace(day=1)
        while d <= t:
            out.append(d)
            d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    elif gran == "week":
        d = f - timedelta(days=f.weekday())
        while d <= t:
            out.append(d)
            d += timedelta(days=7)
    else:
        while d <= t:
            out.append(d)
            d += timedelta(days=1)
    return out


# ------------------------------------------------------------------ profit summary (period)
@router.get("/profit-summary")
def profit_summary(date_from: date | None = None, date_to: date | None = None, customer_id: int | None = None,
                   salesperson_id: int | None = None, product_id: int | None = None,
                   ctx: Ctx = Depends(require("profit:view", "sales:price"))):
    d1, d2 = _range(date_from, date_to)
    out = pf.totals(ctx, date_from=d1, date_to=d2, customer_id=customer_id, salesperson_id=_own_sp(ctx, salesperson_id),
                    product_id=product_id)
    return ser({"date_from": d1, "date_to": d2, **out})


# ------------------------------------------------------------------ trends
@router.get("/sales-trend")
def sales_trend(date_from: date | None = None, date_to: date | None = None, granularity: str = "day",
                customer_id: int | None = None, salesperson_id: int | None = None, product_id: int | None = None,
                ctx: Ctx = Depends(require("sales:read", "sales:price"))):
    d1, d2 = _range(date_from, date_to)
    gf = pf.goods_facts(ctx)
    per = _period(gf.c.biz_date, granularity)
    w = [gf.c.biz_date.between(d1, d2)]
    sp = _own_sp(ctx, salesperson_id)
    for col, v in (("customer_id", customer_id), ("salesperson_id", sp), ("product_id", product_id)):
        if v:
            w.append(gf.c[col] == v)
    rows = {p: r for p, *r in ctx.db.execute(
        select(per, func.sum(gf.c.amount), func.sum(gf.c.amount / (1 + gf.c.tax_rate)),
               func.sum(gf.c.cost / (1 + gf.c.tax_rate)), func.sum(gf.c.qty), func.count(func.distinct(gf.c.order_id)))
        .where(*w).group_by(per)).all()}
    show_profit = ctx.can("profit:view")
    series = []
    for p in _periods(d1, d2, granularity):
        a, rn, cn, q, n = rows.get(p, (0, 0, 0, 0, 0))
        pt = {"period": p, "revenue": money(a), "revenue_net": money(rn), "qty": D(q), "orders": n}
        if show_profit:
            pt["gross_profit"] = money(D(rn) - D(cn))
        series.append(pt)
    so_stmt = select(_period(SalesOrder.order_date, granularity), func.sum(SalesOrder.total_amount), func.count()).where(
        SalesOrder.tenant_id == ctx.tenant_id, SalesOrder.order_date.between(d1, d2),
        SalesOrder.status.notin_(("draft", "cancelled")))
    if sp:
        so_stmt = so_stmt.where(SalesOrder.salesperson_id == sp)
    if customer_id:
        so_stmt = so_stmt.where(SalesOrder.customer_id == customer_id)
    booked = {p: (a, n) for p, a, n in ctx.db.execute(so_stmt.group_by(_period(SalesOrder.order_date, granularity))).all()}
    for pt in series:
        a, n = booked.get(pt["period"], (0, 0))
        pt["booked"], pt["booked_orders"] = money(a), n
    totals = pf.totals(ctx, date_from=d1, date_to=d2, customer_id=customer_id, salesperson_id=sp, product_id=product_id)
    if not show_profit:
        totals = {k: v for k, v in totals.items() if k in ("revenue", "revenue_net", "freight_income")}
    return ser({"date_from": d1, "date_to": d2, "granularity": granularity, "series": series, "totals": totals})


@router.get("/purchase-trend")
def purchase_trend(date_from: date | None = None, date_to: date | None = None, granularity: str = "day",
                   supplier_id: int | None = None, ctx: Ctx = Depends(require("purchase:read", "cost:view"))):
    d1, d2 = _range(date_from, date_to)
    def q(model, sign):
        per = _period(model.biz_date, granularity)
        s = (select(per, func.sum(model.total_amount) * sign, func.count()).where(
            model.tenant_id == ctx.tenant_id, model.biz_date.between(d1, d2)))
        if supplier_id:
            s = s.where(model.supplier_id == supplier_id)
        return {p: (a, n) for p, a, n in ctx.db.execute(s.group_by(per)).all()}
    rc, rt = q(PurchaseReceipt, 1), q(PurchaseReturn, -1)
    chg = {p: a for p, a in ctx.db.execute(
        select(_period(PurchaseReceipt.biz_date, granularity), func.sum(PurchaseReceipt.charge_amount))
        .where(PurchaseReceipt.tenant_id == ctx.tenant_id, PurchaseReceipt.biz_date.between(d1, d2),
               *([PurchaseReceipt.supplier_id == supplier_id] if supplier_id else [])).group_by(_period(PurchaseReceipt.biz_date, granularity))).all()}
    series = []
    for p in _periods(d1, d2, granularity):
        a, n = rc.get(p, (0, 0))
        r, _ = rt.get(p, (0, 0))
        series.append({"period": p, "received": money(a), "returned": money(-D(r)), "net": money(D(a) + D(r)),
                       "charges": money(chg.get(p, 0)), "receipts": n})
    top = [ser({"supplier_id": i, "name": n, "amount": a}) for i, n, a in ctx.db.execute(
        select(Supplier.id, Supplier.name, func.sum(PurchaseReceipt.total_amount)).join(Supplier, Supplier.id == PurchaseReceipt.supplier_id)
        .where(PurchaseReceipt.tenant_id == ctx.tenant_id, PurchaseReceipt.biz_date.between(d1, d2))
        .group_by(Supplier.id, Supplier.name).order_by(func.sum(PurchaseReceipt.total_amount).desc()).limit(10)).all()]
    return ser({"date_from": d1, "date_to": d2, "series": series, "top_suppliers": top,
                "total": money(sum((x["net"] for x in series), ZERO))})


# ------------------------------------------------------------------ profitability by dimension
DIMS = {"product", "customer", "salesperson", "category"}


@router.get("/profitability")
def profitability(dim: str = "product", date_from: date | None = None, date_to: date | None = None,
                  customer_id: int | None = None, product_id: int | None = None, salesperson_id: int | None = None,
                  sort: str = "gross_profit", ctx: Ctx = Depends(require("profit:view", "sales:price"))):
    if dim not in DIMS:
        raise HTTPException(400, "无效维度")
    d1, d2 = _range(date_from, date_to)
    sp = _own_sp(ctx, salesperson_id)
    gf, cf = pf.goods_facts(ctx), pf.charge_facts(ctx)
    gw = [gf.c.biz_date.between(d1, d2)]
    cw = [cf.c.biz_date.between(d1, d2)]
    for col, v in (("customer_id", customer_id), ("salesperson_id", sp)):
        if v:
            gw.append(gf.c[col] == v)
            cw.append(cf.c[col] == v)
    if product_id:
        gw.append(gf.c.product_id == product_id)
    if dim == "category":
        key_g = Product.category_id
        base = select(key_g.label("k"), func.sum(gf.c.amount), func.sum(gf.c.cost), func.sum(gf.c.amount / (1 + gf.c.tax_rate)),
                      func.sum(gf.c.cost / (1 + gf.c.tax_rate)), func.sum(gf.c.qty), func.count(func.distinct(gf.c.order_id))
                      ).join(Product, Product.id == gf.c.product_id)
    else:
        key_g = gf.c[f"{dim}_id"]
        base = select(key_g.label("k"), func.sum(gf.c.amount), func.sum(gf.c.cost), func.sum(gf.c.amount / (1 + gf.c.tax_rate)),
                      func.sum(gf.c.cost / (1 + gf.c.tax_rate)), func.sum(gf.c.qty), func.count(func.distinct(gf.c.order_id)))
    goods = {k: r for k, *r in ctx.db.execute(base.where(*gw).group_by(key_g)).all()}
    charges: dict = {}
    if dim in ("customer", "salesperson"):
        for k, kind, a in ctx.db.execute(select(cf.c[f"{dim}_id"], cf.c.kind, func.sum(cf.c.amount)).where(*cw)
                                         .group_by(cf.c[f"{dim}_id"], cf.c.kind)).all():
            charges.setdefault(k, {})[kind] = a
    names = _dim_names(ctx, dim, set(goods) | set(charges))
    fr = D(tenant_settings(ctx)["freight_tax_rate"])
    rows = []
    for k in set(goods) | set(charges):
        g = goods.get(k, (0, 0, 0, 0, 0, 0))
        c = charges.get(k, {})
        m = pf.compose(ctx, revenue=g[0], cost=g[1], revenue_net=g[2], cost_net=g[3], income=c.get("income", 0),
                       freight=c.get("freight", 0), late_cogs=c.get("late_cogs", 0), fr=fr)
        rows.append({"key": k, "name": names.get(k, "（未分类）" if dim == "category" else "（未归属）" if k is None else str(k)),
                     "qty": D(g[4]), "orders": g[5], **m})
    rows.sort(key=lambda r: (r.get(sort) is None, -(r.get(sort) or 0) if sort not in ("name",) else r["name"]))
    total = pf.totals(ctx, date_from=d1, date_to=d2, customer_id=customer_id, salesperson_id=sp, product_id=product_id)
    return ser({"date_from": d1, "date_to": d2, "dim": dim, "items": rows, "totals": total})


def _dim_names(ctx: Ctx, dim: str, keys) -> dict:
    keys = {k for k in keys if k is not None}
    if not keys:
        return {}
    model = {"product": Product, "customer": Customer, "category": ProductCategory, "salesperson": User}[dim]
    col = model.display_name if model is User else model.name
    extra = []
    if model is Product:
        return {i: f"{c} {n}" for i, c, n in ctx.db.execute(select(Product.id, Product.code, Product.name).where(Product.id.in_(keys))).all()}
    return dict(ctx.db.execute(select(model.id, col, *extra).where(model.id.in_(keys), model.tenant_id == ctx.tenant_id)).all())


@router.get("/drill")
def drill(dim: str, key: int | None = None, date_from: date | None = None, date_to: date | None = None,
          ctx: Ctx = Depends(require("sales:read", "sales:price"))):
    """Source documents behind a report row: shipment/return lines (+ freight/late cost documents)."""
    if dim not in DIMS:
        raise HTTPException(400, "无效维度")
    d1, d2 = _range(date_from, date_to)
    gf, cf = pf.goods_facts(ctx), pf.charge_facts(ctx)
    w = [gf.c.biz_date.between(d1, d2)]
    sp = None if ctx.can("sales:read_all") else ctx.user.id
    if sp:
        w.append(gf.c.salesperson_id == sp)
    if dim == "category":
        w.append(Product.category_id == key if key else Product.category_id.is_(None))
    else:
        w.append(gf.c[f"{dim}_id"] == key if key else gf.c[f"{dim}_id"].is_(None))
    show_profit = ctx.can("profit:view")
    rows = ctx.db.execute(select(gf, Product.name, Customer.name).join(Product, Product.id == gf.c.product_id)
                          .join(Customer, Customer.id == gf.c.customer_id).where(*w)
                          .order_by(gf.c.biz_date.desc(), gf.c.doc_no).limit(2000)).all()
    items = []
    for r in rows:
        m = r._mapping
        it = {"biz_date": m["biz_date"], "doc_type": m["doc_type"], "doc_id": m["doc_id"], "doc_no": m["doc_no"],
              "order_id": m["order_id"], "customer_name": r[-1], "product_name": r[-2], "qty": m["qty"], "amount": m["amount"]}
        if show_profit:
            it["cost"] = m["cost"]
            it["gross_profit"] = money(D(m["amount"]) / (1 + m["tax_rate"]) - D(m["cost"]) / (1 + m["tax_rate"]))
        items.append(it)
    charges = []
    if dim in ("customer", "salesperson") and show_profit:
        cw = [cf.c.biz_date.between(d1, d2), cf.c[f"{dim}_id"] == key if key else cf.c[f"{dim}_id"].is_(None)]
        if sp:
            cw.append(cf.c.salesperson_id == sp)
        charges = [dict(r._mapping) for r in ctx.db.execute(select(cf).where(*cw).order_by(cf.c.biz_date.desc())).all()]
    return ser({"items": items, "charges": charges})


# ------------------------------------------------------------------ supplier price comparison
@router.get("/supplier-prices")
def supplier_prices(product_id: int, date_from: date | None = None, date_to: date | None = None,
                    ctx: Ctx = Depends(require("purchase:read", "cost:view"))):
    d1, d2 = _range(date_from, date_to, 365)
    p = ctx.db.get(Product, product_id)
    if not p or p.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "商品不存在")
    base_price = PurchaseOrderLine.entry_price / PurchaseOrderLine.unit_factor
    scope = (PurchaseOrder.tenant_id == ctx.tenant_id, PurchaseOrderLine.product_id == product_id,
             PurchaseOrder.status.notin_(("draft", "cancelled")), PurchaseOrder.order_date.between(d1, d2))
    agg = ctx.db.execute(
        select(Supplier.id, Supplier.name, func.count(), func.min(base_price), func.max(base_price),
               func.sum(PurchaseOrderLine.amount) / func.nullif(func.sum(PurchaseOrderLine.qty), 0),
               func.sum(PurchaseOrderLine.qty), func.max(PurchaseOrder.order_date))
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id).join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
        .where(*scope).group_by(Supplier.id, Supplier.name)).all()
    points = ctx.db.execute(select(PurchaseOrder.order_date, Supplier.name, base_price, PurchaseOrder.doc_no, PurchaseOrder.id)
                            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
                            .join(Supplier, Supplier.id == PurchaseOrder.supplier_id).where(*scope)
                            .order_by(PurchaseOrder.order_date)).all()
    last = {}
    for dt, sn, bp, dn, oid in points:
        last[sn] = (dt, bp, dn, oid)
    quotes = ctx.db.execute(select(Supplier.id, Supplier.name, SupplierQuoteLine.base_price, SupplierQuoteLine.lead_days,
                                   SupplierQuote.valid_until, SupplierQuote.doc_no, SupplierQuote.id)
                            .join(SupplierQuote, SupplierQuote.id == SupplierQuoteLine.quote_id)
                            .join(Supplier, Supplier.id == SupplierQuote.supplier_id)
                            .where(SupplierQuote.tenant_id == ctx.tenant_id, SupplierQuoteLine.product_id == product_id,
                                   SupplierQuote.status == "valid", SupplierQuote.valid_until >= biz_today())
                            .order_by(SupplierQuoteLine.base_price)).all()
    rows = {}
    for sid, sn, n, mn, mx, avg, q, ld in agg:
        lp = last.get(sn)
        rows[sid] = {"supplier_id": sid, "supplier_name": sn, "orders": n, "min_price": price(mn), "max_price": price(mx),
                     "avg_price": price(avg) if avg is not None else None, "qty": q, "last_date": ld,
                     "last_price": price(lp[1]) if lp else None, "last_doc_no": lp[2] if lp else None, "last_order_id": lp[3] if lp else None}
    for sid, sn, bp, lead, vu, dn, qid in quotes:
        r = rows.setdefault(sid, {"supplier_id": sid, "supplier_name": sn, "orders": 0})
        if "quote_price" not in r:
            r.update(quote_price=bp, quote_lead_days=lead, quote_valid_until=vu, quote_doc_no=dn, quote_id=qid)
    items = sorted(rows.values(), key=lambda r: (r.get("quote_price") or r.get("last_price") or Decimal("1e18")))
    best = items[0]["supplier_id"] if items else None
    return ser({"product": {"id": p.id, "name": p.name, "code": p.code, "base_unit": p.base_unit}, "items": items, "best_supplier_id": best,
                "points": [{"date": dt, "supplier_name": sn, "price": price(bp), "doc_no": dn, "order_id": oid} for dt, sn, bp, dn, oid in points]})


# ------------------------------------------------------------------ salesperson performance
@router.get("/salesperson")
def salesperson_performance(date_from: date | None = None, date_to: date | None = None,
                            ctx: Ctx = Depends(require("sales:read", "sales:price"))):
    d1, d2 = _range(date_from, date_to)
    only = None if ctx.can("sales:read_all") else ctx.user.id
    show_profit = ctx.can("profit:view")
    users = {u.id: u for u in ctx.db.execute(select(User).where(User.tenant_id == ctx.tenant_id)).scalars()}
    gf = pf.goods_facts(ctx)
    goods = {k: r for k, *r in ctx.db.execute(select(gf.c.salesperson_id, func.sum(gf.c.amount), func.sum(gf.c.amount / (1 + gf.c.tax_rate)),
                                                    func.sum(gf.c.cost / (1 + gf.c.tax_rate)), func.count(func.distinct(gf.c.customer_id)))
                                             .where(gf.c.biz_date.between(d1, d2)).group_by(gf.c.salesperson_id)).all()}
    booked = dict((k, (a, n)) for k, a, n in ctx.db.execute(
        select(SalesOrder.salesperson_id, func.sum(SalesOrder.total_amount), func.count())
        .where(SalesOrder.tenant_id == ctx.tenant_id, SalesOrder.order_date.between(d1, d2),
               SalesOrder.status.notin_(("draft", "cancelled"))).group_by(SalesOrder.salesperson_id)).all())
    collected = dict(ctx.db.execute(
        select(SalesOrder.salesperson_id, func.sum(Allocation.amount)).join(OpenItem, OpenItem.id == Allocation.item_id)
        .join(Payment, Payment.id == Allocation.payment_id).join(SalesOrder, SalesOrder.id == OpenItem.order_id)
        .where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == "AR", Allocation.reversed_at.is_(None),
               Payment.biz_date.between(d1, d2)).group_by(SalesOrder.salesperson_id)).all())
    overdue = dict(ctx.db.execute(
        select(SalesOrder.salesperson_id, func.sum(OpenItem.amount - OpenItem.settled_amount)).join(SalesOrder, SalesOrder.id == OpenItem.order_id)
        .where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == "AR", OpenItem.amount > 0,
               OpenItem.settled_amount < OpenItem.amount, OpenItem.due_date < biz_today()).group_by(SalesOrder.salesperson_id)).all())
    quotes = dict((k, (n, c)) for k, n, c in ctx.db.execute(
        select(Quotation.salesperson_id, func.count(), func.count().filter(Quotation.status == "converted"))
        .where(Quotation.tenant_id == ctx.tenant_id, Quotation.quote_date.between(d1, d2)).group_by(Quotation.salesperson_id)).all())
    inqs = dict((k, (n, w)) for k, n, w in ctx.db.execute(
        select(Inquiry.salesperson_id, func.count(), func.count().filter(Inquiry.status == "won"))
        .where(Inquiry.tenant_id == ctx.tenant_id, Inquiry.inquiry_date.between(d1, d2)).group_by(Inquiry.salesperson_id)).all())
    ids = set(goods) | set(booked) | set(collected) | set(quotes) | set(inqs) | set(overdue)
    rows = []
    for k in ids:
        if only and k != only:
            continue
        g = goods.get(k, (0, 0, 0, 0))
        b = booked.get(k, (0, 0))
        qn, qc = quotes.get(k, (0, 0))
        inn, iw = inqs.get(k, (0, 0))
        r = {"salesperson_id": k, "name": users[k].display_name if k in users else "（未指定）",
             "revenue": money(g[0]), "revenue_net": money(g[1]), "customers": g[3], "booked": money(b[0]), "orders": b[1],
             "collected": money(collected.get(k, 0)), "overdue": money(overdue.get(k, 0)),
             "quotations": qn, "quotations_converted": qc, "quote_conversion": round(Decimal(qc) / qn, 4) if qn else None,
             "inquiries": inn, "inquiries_won": iw}
        if show_profit:
            gp = D(g[1]) - D(g[2])
            r.update(gross_profit=money(gp), margin=round(gp / D(g[1]), 4) if D(g[1]) > 0 else None)
        rows.append(r)
    rows.sort(key=lambda r: -r["revenue"])
    return ser({"date_from": d1, "date_to": d2, "items": rows})


# ------------------------------------------------------------------ inventory
def _value_at(ctx: Ctx, d: date):
    return {k: (q, a) for k, q, a in ctx.db.execute(
        select(InventoryMovement.product_id, func.sum(InventoryMovement.qty), func.sum(InventoryMovement.amount))
        .join(Warehouse, Warehouse.id == InventoryMovement.warehouse_id)
        .where(InventoryMovement.tenant_id == ctx.tenant_id, InventoryMovement.biz_date <= d, Warehouse.is_virtual.is_(False))
        .group_by(InventoryMovement.product_id)).all()}


@router.get("/inventory-turnover")
def inventory_turnover(date_from: date | None = None, date_to: date | None = None, stagnant_days: int = 90,
                       ctx: Ctx = Depends(require("inventory:read", "cost:view"))):
    d1, d2 = _range(date_from, date_to, 90)
    days = (d2 - d1).days + 1
    open_v, close_v = _value_at(ctx, d1 - timedelta(days=1)), _value_at(ctx, d2)
    cogs = dict(ctx.db.execute(
        select(InventoryMovement.product_id, -func.sum(InventoryMovement.amount))
        .where(InventoryMovement.tenant_id == ctx.tenant_id, InventoryMovement.biz_date.between(d1, d2),
               InventoryMovement.move_type.in_(("sales_out", "sales_return_in")))
        .group_by(InventoryMovement.product_id)).all())
    last_out = dict(ctx.db.execute(select(InventoryMovement.product_id, func.max(InventoryMovement.biz_date))
                                   .where(InventoryMovement.tenant_id == ctx.tenant_id, InventoryMovement.move_type == "sales_out")
                                   .group_by(InventoryMovement.product_id)).all())
    prods = {p.id: p for p in ctx.db.execute(select(Product).where(Product.tenant_id == ctx.tenant_id)).scalars()}
    rows = []
    for pid in set(open_v) | set(close_v) | set(cogs):
        p = prods[pid]
        ov, cv = D(open_v.get(pid, (0, 0))[1]), D(close_v.get(pid, (0, 0))[1])
        cq = D(close_v.get(pid, (0, 0))[0])
        avg = (ov + cv) / 2
        c = D(cogs.get(pid, 0))
        turn = (c / avg) if avg > 0 else None
        lo = last_out.get(pid)
        idle = (d2 - lo).days if lo else None
        rows.append({"product_id": pid, "code": p.code, "name": p.name, "unit": p.base_unit, "closing_qty": cq,
                     "opening_value": money(ov), "closing_value": money(cv), "avg_value": money(avg), "cogs": money(c),
                     "turnover": round(turn, 2) if turn is not None else None,
                     "days_on_hand": round(Decimal(days) / turn, 1) if turn else None, "last_out_date": lo,
                     "idle_days": idle, "stagnant": cq > 0 and (idle is None or idle >= stagnant_days)})
    rows.sort(key=lambda r: -r["closing_value"])
    tot_avg = sum((r["avg_value"] for r in rows), ZERO)
    tot_cogs = sum((r["cogs"] for r in rows), ZERO)
    return ser({"date_from": d1, "date_to": d2, "days": days, "items": rows,
                "totals": {"closing_value": sum((r["closing_value"] for r in rows), ZERO), "cogs": tot_cogs,
                           "turnover": round(tot_cogs / tot_avg, 2) if tot_avg > 0 else None,
                           "stagnant_value": sum((r["closing_value"] for r in rows if r["stagnant"]), ZERO)}})


@router.get("/inventory-valuation")
def inventory_valuation(as_of: date | None = None, group: str = "product", ctx: Ctx = Depends(require("inventory:read", "cost:view"))):
    """Stock value at a date, rebuilt from the movement ledger (physical warehouses only)."""
    d = as_of or biz_today()
    key = {"product": InventoryMovement.product_id, "warehouse": InventoryMovement.warehouse_id,
           "category": Product.category_id}.get(group)
    if key is None:
        raise HTTPException(400, "无效分组")
    rows = ctx.db.execute(
        select(key, func.sum(InventoryMovement.qty), func.sum(InventoryMovement.amount))
        .join(Warehouse, Warehouse.id == InventoryMovement.warehouse_id).join(Product, Product.id == InventoryMovement.product_id)
        .where(InventoryMovement.tenant_id == ctx.tenant_id, InventoryMovement.biz_date <= d, Warehouse.is_virtual.is_(False))
        .group_by(key).having(or_(func.sum(InventoryMovement.qty) != 0, func.sum(InventoryMovement.amount) != 0))).all()
    model = {"product": Product, "warehouse": Warehouse, "category": ProductCategory}[group]
    names = dict(ctx.db.execute(select(model.id, model.name).where(model.tenant_id == ctx.tenant_id)).all())
    units = dict(ctx.db.execute(select(Product.id, Product.base_unit).where(Product.tenant_id == ctx.tenant_id)).all())
    items = [{"key": k, "name": names.get(k, "（未分类）"), "qty": q if group == "product" else None,
              "unit": units.get(k) if group == "product" else None, "amount": money(a),
              "unit_cost": price(D(a) / D(q)) if group == "product" and q else None} for k, q, a in rows]
    items.sort(key=lambda r: -r["amount"])
    total = sum((r["amount"] for r in items), ZERO)
    for r in items:
        r["share"] = round(r["amount"] / total, 4) if total else None
    return ser({"as_of": d, "group": group, "items": items, "total": total})


# ------------------------------------------------------------------ cash collection
@router.get("/collections")
def collections(date_from: date | None = None, date_to: date | None = None, granularity: str = "week",
                ctx: Ctx = Depends(require("finance:read"))):
    d1, d2 = _range(date_from, date_to, 90)
    per = _period(Payment.biz_date, granularity)
    base = (Payment.tenant_id == ctx.tenant_id, Payment.voided_at.is_(None), Payment.biz_date.between(d1, d2))
    rec = {p: a for p, a in ctx.db.execute(select(per, func.sum(Payment.amount)).where(*base, Payment.kind == "receipt").group_by(per)).all()}
    pay = {p: a for p, a in ctx.db.execute(select(per, func.sum(Payment.amount)).where(*base, Payment.kind == "payment").group_by(per)).all()}
    gf = pf.goods_facts(ctx)
    gper = _period(gf.c.biz_date, granularity)
    sales = {p: a for p, a in ctx.db.execute(select(gper, func.sum(gf.c.amount)).where(gf.c.biz_date.between(d1, d2)).group_by(gper)).all()}
    series = [{"period": p, "received": money(rec.get(p, 0)), "paid": money(pay.get(p, 0)), "sales": money(sales.get(p, 0)),
               "net_cash": money(D(rec.get(p, 0)) - D(pay.get(p, 0)))} for p in _periods(d1, d2, granularity)]
    top = [ser({"customer_id": i, "name": n, "amount": a}) for i, n, a in ctx.db.execute(
        select(Customer.id, Customer.name, func.sum(Payment.amount)).join(Customer, Customer.id == Payment.customer_id)
        .where(*base, Payment.kind == "receipt").group_by(Customer.id, Customer.name)
        .order_by(func.sum(Payment.amount).desc()).limit(10)).all()]
    ar_items = ctx.db.execute(select(func.coalesce(func.sum(OpenItem.amount), 0)).where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == "AR")).scalar_one()
    ar_paid = ctx.db.execute(select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.tenant_id == ctx.tenant_id, Payment.kind == "receipt",
                                                                                      Payment.voided_at.is_(None))).scalar_one()
    ar = D(ar_items) - D(ar_paid)
    rev90 = ctx.db.execute(select(func.coalesce(func.sum(gf.c.amount), 0)).where(gf.c.biz_date > biz_today() - timedelta(days=90))).scalar_one()
    dso = round(ar / (D(rev90) / 90), 1) if D(rev90) > 0 else None
    tr, ts = sum((x["received"] for x in series), ZERO), sum((x["sales"] for x in series), ZERO)
    return ser({"date_from": d1, "date_to": d2, "series": series, "top_customers": top,
                "totals": {"received": tr, "paid": sum((x["paid"] for x in series), ZERO), "sales": ts,
                           "collection_ratio": round(tr / ts, 4) if ts > 0 else None, "ar_balance": money(ar), "dso_days": dso}})


# ------------------------------------------------------------------ operational risk alerts
@router.get("/risk-alerts")
def risk_alerts(ctx: Ctx = Depends(get_ctx)):
    return {"items": risk_items(ctx)}


def risk_items(ctx: Ctx) -> list[dict]:
    today = biz_today()
    tid = ctx.tenant_id
    out: list[dict] = []

    def add(cat, level, text, link, value=None):
        out.append({"category": cat, "level": level, "text": text, "link": link, "value": ser(value) if value is not None else None})
    if ctx.can("finance:read"):
        od = func.max(today - OpenItem.due_date)
        for cid, name, amt, days in ctx.db.execute(
                select(Customer.id, Customer.name, func.sum(OpenItem.amount - OpenItem.settled_amount), od)
                .join(Customer, Customer.id == OpenItem.customer_id)
                .where(OpenItem.tenant_id == tid, OpenItem.kind == "AR", OpenItem.amount > 0,
                       OpenItem.settled_amount < OpenItem.amount, OpenItem.due_date < today)
                .group_by(Customer.id, Customer.name).order_by(func.sum(OpenItem.amount - OpenItem.settled_amount).desc()).limit(10)).all():
            add("receivable", "error" if days > 60 else "warning", f"{name} 逾期应收 ¥{money(amt)}，最长逾期 {days} 天",
                f"/finance/receivables?party_id={cid}", amt)
        un = ctx.db.execute(select(func.count(), func.coalesce(func.sum(OpenItem.amount - OpenItem.invoiced_amount), 0))
                            .where(OpenItem.tenant_id == tid, OpenItem.kind == "AR", OpenItem.amount > 0,
                                   OpenItem.invoiced_amount < OpenItem.amount, OpenItem.biz_date < today - timedelta(days=30))).one()
        if un[0]:
            add("invoice", "warning", f"{un[0]} 笔应收超过30天未开票，合计 ¥{money(un[1])}", "/finance/invoices/out", un[1])
        ua = ctx.db.execute(select(func.count(), func.coalesce(func.sum(Payment.amount - Payment.allocated_amount), 0))
                            .where(Payment.tenant_id == tid, Payment.kind == "receipt", Payment.voided_at.is_(None),
                                   Payment.allocated_amount < Payment.amount)).one()
        if ua[0]:
            add("receipt", "info", f"{ua[0]} 笔收款未核销完，未核销 ¥{money(ua[1])}", "/finance/receipts", ua[1])
    if ctx.can("sales:price"):
        from app.services.sales import customer_exposure
        for c in ctx.db.execute(select(Customer).where(Customer.tenant_id == tid, Customer.credit_limit > 0, Customer.is_active)).scalars():
            exp = customer_exposure(ctx, c.id)
            if exp > c.credit_limit:
                add("credit", "error", f"{c.name} 信用占用 ¥{exp} 超过额度 ¥{c.credit_limit}", f"/customers?id={c.id}", exp)
    if ctx.can("profit:view") and ctx.can("sales:price"):
        gf = pf.goods_facts(ctx)
        thr = D(tenant_settings(ctx)["low_margin_threshold"])
        rn = func.sum(gf.c.amount / (1 + gf.c.tax_rate))
        cn = func.sum(gf.c.cost / (1 + gf.c.tax_rate))
        for oid, dn, r, c in ctx.db.execute(select(gf.c.order_id, func.min(gf.c.doc_no), rn, cn)
                                            .where(gf.c.biz_date >= today - timedelta(days=30), gf.c.doc_type == "sales_shipment")
                                            .group_by(gf.c.order_id).having(rn > 0)).all():
            m = (D(r) - D(c)) / D(r)
            if m < thr:
                so = ctx.db.get(SalesOrder, oid)
                add("margin", "error" if m < 0 else "warning", f"订单 {so.doc_no} 近30天出库毛利率 {m * 100:.1f}%"
                    + ("（亏损）" if m < 0 else f"，低于 {thr * 100:.0f}%"), f"/sales/orders/{oid}", round(m, 4))
    if ctx.can("sales:read"):
        from app.services.sales import visible_filter
        for so in ctx.db.execute(visible_filter(ctx, select(SalesOrder).where(
                SalesOrder.tenant_id == tid, SalesOrder.status.in_(("approved", "partial")),
                SalesOrder.delivery_date < today))).scalars():
            add("delivery", "warning", f"销售订单 {so.doc_no} 已过交货日期（{so.delivery_date}）仍未发完", f"/sales/orders/{so.id}")
        for d, sh in ctx.db.execute(select(Delivery, SalesShipment).join(SalesShipment, SalesShipment.id == Delivery.shipment_id)
                                    .where(Delivery.tenant_id == tid, or_(Delivery.status == "exception", Delivery.has_variance))).all():
            add("logistics", "warning", f"运单 {d.doc_no}（出库单 {sh.doc_no}）" + ("运输异常" if d.status == "exception" else "签收数量有差异"),
                f"/logistics/deliveries?id={d.id}")
    if ctx.can("purchase:read"):
        for po in ctx.db.execute(select(PurchaseOrder).where(PurchaseOrder.tenant_id == tid, PurchaseOrder.status.in_(("approved", "partial")),
                                                             PurchaseOrder.expected_date < today)).scalars():
            add("purchase", "warning", f"采购订单 {po.doc_no} 已过预计到货日（{po.expected_date}）未到齐", f"/purchase/orders/{po.id}")
    if ctx.can("inventory:read") and ctx.can("cost:view"):
        t = inventory_turnover(date_from=today - timedelta(days=89), date_to=today, stagnant_days=90, ctx=ctx)
        st = [r for r in t["items"] if r["stagnant"] and D(r["closing_value"]) > 0]
        if st:
            add("stagnant", "warning", f"{len(st)} 个商品90天无销售出库，呆滞库存 ¥{t['totals']['stagnant_value']}",
                "/reports/inventory", t["totals"]["stagnant_value"])
    if ctx.can("inventory:read"):
        from app.routers.stock import stock_alerts
        sa = stock_alerts(ctx=ctx)
        for b in sa["expiring"]:
            add("batch", "error" if b["days_to_expiry"] < 0 else "warning",
                f"批次 {b['product_name']} [{b['batch_no']}] {'已过期' if b['days_to_expiry'] < 0 else f'{b["days_to_expiry"]}天后到期'}，在库 {D(b['stock_qty'])}",
                f"/inventory/trace?product_id={b['product_id']}&batch_no={b['batch_no']}")
        if sa["held"]:
            add("batch", "warning", f"{len(sa['held'])} 个批次冻结中", "/inventory/batches?status=hold")
        bal = select(func.coalesce(func.sum(InventoryMovement.qty), 0)).where(
            InventoryMovement.product_id == Product.id, InventoryMovement.tenant_id == tid).scalar_subquery()
        for pid, name, mn, q in ctx.db.execute(select(Product.id, Product.name, Product.min_stock, bal)
                                               .where(Product.tenant_id == tid, Product.is_active, Product.min_stock.is_not(None),
                                                      bal < Product.min_stock).limit(10)).all():
            add("stock", "warning", f"{name} 库存 {money(q)} 低于安全库存 {money(mn)}", "/inventory?low=1", q)
    if ctx.can("quality:read") or ctx.can("master:read"):
        from app.services.quality import alerts as qa
        cat_map = {"complaint": "quality", "qualification": "compliance", "logistics_cert": "compliance", "sds": "compliance",
                   "sds_missing": "compliance", "coa_missing": "quality"}
        for a in qa(ctx):
            if a["type"] != "coa_missing":
                add(cat_map.get(a["type"], "compliance"), a["level"], a["text"], a["link"])
    order = {"error": 0, "warning": 1, "info": 2}
    out.sort(key=lambda a: order[a["level"]])
    return out


RISK_LABELS = {"receivable": "逾期应收", "invoice": "未开票", "receipt": "未核销收款", "credit": "超信用额度", "margin": "低毛利",
               "delivery": "交货逾期", "logistics": "物流异常", "purchase": "采购逾期", "stagnant": "呆滞库存", "batch": "批次效期/冻结",
               "stock": "低库存", "quality": "质量", "compliance": "资质合规"}
