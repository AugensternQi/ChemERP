"""Batches, reservations, transfers, stock counts and batch traceability."""
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, or_, select

from app.deps import Ctx, idempotency_key, require
from app.models import (Customer, InventoryBalance, InventoryBatch, InventoryMovement, Product, PurchaseOrder,
                        PurchaseReceipt, PurchaseReceiptLine, SalesOrder, SalesOrderLine, SalesReturn, SalesReturnLine,
                        SalesShipment, SalesShipmentLine, StockCount, StockReservation, StockTransfer, Supplier, User,
                        Warehouse)
from app.numbers import biz_today
from app.routers.util import paginate, run_posting
from app.schemas.inventory import (BatchUpdateIn, CountIn, CountUpdateIn, HoldIn, ReleaseIn, ReservationIn, TransferIn)
from app.serialize import row, ser
from app.services import stock
from app.services.common import BizError, audit, find_by_idem, get_owned
from app.services.trade_common import tenant_settings

router = APIRouter(prefix="/api/inventory", tags=["stock"])


def _names(ctx, model, ids):
    ids = {i for i in ids if i}
    if not ids:
        return {}
    col = model.display_name if model is User else model.name
    return dict(ctx.db.execute(select(model.id, col).where(model.id.in_(ids), model.tenant_id == ctx.tenant_id)).all())


# ------------------------------------------------------------------ batches
@router.get("/batches")
def list_batches(q: str | None = None, product_id: int | None = None, status: str | None = None,
                 expiring_days: int | None = None, in_stock: bool = True, page: int = 1, page_size: int = 50,
                 ctx: Ctx = Depends(require("inventory:read"))):
    stock_q = (select(InventoryBalance.product_id.label("pid"), InventoryBalance.batch_no.label("bn"),
                      func.sum(InventoryBalance.qty).label("qty"))
               .join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
               .where(InventoryBalance.tenant_id == ctx.tenant_id, Warehouse.is_virtual.is_(False))
               .group_by(InventoryBalance.product_id, InventoryBalance.batch_no).subquery())
    stmt = (select(InventoryBatch, Product, func.coalesce(stock_q.c.qty, 0))
            .join(Product, Product.id == InventoryBatch.product_id)
            .outerjoin(stock_q, (stock_q.c.pid == InventoryBatch.product_id) & (stock_q.c.bn == InventoryBatch.batch_no))
            .where(InventoryBatch.tenant_id == ctx.tenant_id))
    if q:
        stmt = stmt.where(or_(InventoryBatch.batch_no.ilike(f"%{q}%"), Product.name.ilike(f"%{q}%"),
                              Product.code.ilike(f"%{q}%")))
    if product_id:
        stmt = stmt.where(InventoryBatch.product_id == product_id)
    if status:
        stmt = stmt.where(InventoryBatch.status == status)
    if expiring_days is not None:
        stmt = stmt.where(InventoryBatch.expiry_date.is_not(None),
                          InventoryBatch.expiry_date <= biz_today() + timedelta(days=expiring_days))
    if in_stock:
        stmt = stmt.where(stock_q.c.qty > 0)
    rows, total = paginate(ctx, stmt, page, page_size,
                           default_sort=[InventoryBatch.expiry_date.asc().nulls_last(), InventoryBatch.id.desc()])
    sups = _names(ctx, Supplier, [b.supplier_id for b, _, _ in rows])
    today = biz_today()
    return {"items": [row(b, product_code=p.code, product_name=p.name, spec=p.spec, unit=p.base_unit,
                          supplier_name=sups.get(b.supplier_id), stock_qty=ser(Decimal(q)),
                          days_to_expiry=(b.expiry_date - today).days if b.expiry_date else None)
                      for b, p, q in rows], "total": total}


@router.put("/batches/{batch_id}")
def update_batch(batch_id: int, data: BatchUpdateIn, ctx: Ctx = Depends(require("quality:write"))):
    b = get_owned(ctx, InventoryBatch, batch_id, "批次", lock=True)
    before = {"mfg_date": ser(b.mfg_date), "expiry_date": ser(b.expiry_date)}
    b.mfg_date, b.expiry_date, b.remark = data.mfg_date, data.expiry_date, data.remark
    audit(ctx, "update", "inventory_batch", b.id, f"修改批次 [{b.batch_no}] 日期",
          detail={"before": before, "after": {"mfg_date": ser(b.mfg_date), "expiry_date": ser(b.expiry_date)}})
    ctx.db.commit()
    return row(b)


@router.post("/batches/{batch_id}/hold")
def hold_batch(batch_id: int, data: HoldIn, ctx: Ctx = Depends(require("quality:write"))):
    """Anyone with quality:write may freeze (precaution); releasing a hold needs quality:release (D-23)."""
    if not data.hold and not ctx.can("quality:release"):
        from fastapi import HTTPException
        raise HTTPException(403, "无权限：quality:release（解冻批次）")
    b = stock.set_hold(ctx, batch_id, data.hold, data.reason)
    ctx.db.commit()
    return row(b)


# ------------------------------------------------------------------ reservations
def _resv_rows(ctx: Ctx, rs) -> list[dict]:
    so_ids = {r.sales_order_id for r in rs}
    sos = {s.id: s for s in ctx.db.execute(select(SalesOrder).where(SalesOrder.id.in_(so_ids))).scalars()} if so_ids else {}
    custs = _names(ctx, Customer, [s.customer_id for s in sos.values()])
    prods = {p.id: p for p in ctx.db.execute(select(Product).where(Product.id.in_({r.product_id for r in rs} or {0}))).scalars()}
    whs = _names(ctx, Warehouse, [r.warehouse_id for r in rs])
    out = []
    for r in rs:
        so, p = sos[r.sales_order_id], prods[r.product_id]
        out.append(row(r, doc_no=so.doc_no, customer_name=custs.get(so.customer_id), product_code=p.code,
                       product_name=p.name, unit=p.base_unit, warehouse_name=whs.get(r.warehouse_id),
                       open_qty=ser(r.qty - r.consumed_qty), active=r.released_at is None))
    return out


@router.get("/reservations")
def list_reservations(sales_order_id: int | None = None, product_id: int | None = None, active: bool = True,
                      page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("inventory:read"))):
    stmt = select(StockReservation).where(StockReservation.tenant_id == ctx.tenant_id)
    if sales_order_id:
        stmt = stmt.where(StockReservation.sales_order_id == sales_order_id)
    if product_id:
        stmt = stmt.where(StockReservation.product_id == product_id)
    if active:
        stmt = stmt.where(stock.RESV_ACTIVE)
    if not ctx.can("sales:read_all"):  # own orders only
        stmt = stmt.join(SalesOrder, SalesOrder.id == StockReservation.sales_order_id).where(
            (SalesOrder.salesperson_id == ctx.user.id) | (SalesOrder.created_by == ctx.user.id)) \
            if ctx.can("sales:read") else stmt
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[StockReservation.id.desc()])
    return {"items": _resv_rows(ctx, [r for (r,) in rows]), "total": total}


@router.post("/reservations")
def create_reservation(data: ReservationIn, resp: Response, ctx: Ctx = Depends(require("inventory:reserve"))):
    from app.services.sales import get_visible_order
    line = get_owned(ctx, SalesOrderLine, data.sales_order_line_id, "销售订单行")

    def go():
        so = get_visible_order(ctx, line.order_id, lock=True)
        r = stock.reserve(ctx, so, line, data.warehouse_id, (data.batch_no or "").strip(), data.qty, remark=data.remark)
        return r, True
    r, _ = run_posting(ctx, go, None)
    resp.status_code = 201
    return _resv_rows(ctx, [r])[0]


@router.post("/reservations/{rid}/release")
def release_reservation(rid: int, data: ReleaseIn, ctx: Ctx = Depends(require("inventory:reserve"))):
    from app.services.sales import get_visible_order
    r = get_owned(ctx, StockReservation, rid, "锁库记录")

    def go():
        so = get_visible_order(ctx, r.sales_order_id, lock=True)
        rr = get_owned(ctx, StockReservation, rid, "锁库记录", lock=True)
        if rr.released_at is not None:
            raise BizError("该锁库已释放", 409)
        stock.release(ctx, rr, data.reason)
        audit(ctx, "release", "sales_order", so.id, f"释放锁库 {rr.qty - rr.consumed_qty}：{data.reason}", so.doc_no)
        return rr, True
    r, _ = run_posting(ctx, go, None)
    return _resv_rows(ctx, [r])[0]


# ------------------------------------------------------------------ transfers
def _transfer_out(ctx: Ctx, t: StockTransfer) -> dict:
    whs = _names(ctx, Warehouse, [t.from_warehouse_id, t.to_warehouse_id])
    prods = {p.id: p for p in ctx.db.execute(select(Product).where(Product.id.in_({l.product_id for l in t.lines} or {0}))).scalars()}
    excl = set() if ctx.can("cost:view") else {"amount", "total_amount"}
    return row(t, exclude=excl, from_warehouse_name=whs.get(t.from_warehouse_id), to_warehouse_name=whs.get(t.to_warehouse_id),
               lines=[row(l, exclude=excl, product_code=prods[l.product_id].code, product_name=prods[l.product_id].name,
                          unit=prods[l.product_id].base_unit) for l in t.lines])


@router.post("/transfers")
def post_transfer(data: TransferIn, resp: Response, idem: str | None = Depends(idempotency_key),
                  ctx: Ctx = Depends(require("inventory:adjust"))):
    t, created = run_posting(ctx, lambda: stock.create_transfer(ctx, data, idem),
                             lambda: find_by_idem(ctx, StockTransfer, idem))
    resp.status_code = 201 if created else 200
    return _transfer_out(ctx, t)


@router.get("/transfers")
def list_transfers(q: str | None = None, page: int = 1, page_size: int = 20, ctx: Ctx = Depends(require("inventory:read"))):
    stmt = select(StockTransfer).where(StockTransfer.tenant_id == ctx.tenant_id)
    if q:
        stmt = stmt.where(StockTransfer.doc_no.ilike(f"%{q}%"))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[StockTransfer.id.desc()])
    return {"items": [_transfer_out(ctx, t) for (t,) in rows], "total": total}


# ------------------------------------------------------------------ counts
def _count_out(ctx: Ctx, c: StockCount, with_lines: bool = True) -> dict:
    wh = ctx.db.get(Warehouse, c.warehouse_id)
    excl = set() if ctx.can("cost:view") else {"amount", "gain_amount", "loss_amount"}
    users = _names(ctx, User, [c.created_by, c.posted_by])
    extra = dict(warehouse_name=wh.name, created_by_name=users.get(c.created_by), posted_by_name=users.get(c.posted_by),
                 line_count=len(c.lines), counted_count=sum(1 for l in c.lines if l.counted_qty is not None))
    if with_lines:
        prods = {p.id: p for p in ctx.db.execute(select(Product).where(Product.id.in_({l.product_id for l in c.lines} or {0}))).scalars()}
        extra["lines"] = [row(l, exclude=excl, product_code=prods[l.product_id].code, product_name=prods[l.product_id].name,
                              spec=prods[l.product_id].spec, unit=prods[l.product_id].base_unit)
                          for l in sorted(c.lines, key=lambda x: (prods[x.product_id].code, x.batch_no))]
    return row(c, exclude=excl, **extra)


@router.post("/counts")
def create_count(data: CountIn, resp: Response, idem: str | None = Depends(idempotency_key),
                 ctx: Ctx = Depends(require("inventory:adjust"))):
    c, created = run_posting(ctx, lambda: stock.create_count(ctx, data, idem), lambda: find_by_idem(ctx, StockCount, idem))
    resp.status_code = 201 if created else 200
    return _count_out(ctx, c)


@router.get("/counts")
def list_counts(status: str | None = None, page: int = 1, page_size: int = 20, ctx: Ctx = Depends(require("inventory:read"))):
    stmt = select(StockCount).where(StockCount.tenant_id == ctx.tenant_id)
    if status:
        stmt = stmt.where(StockCount.status == status)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[StockCount.id.desc()])
    return {"items": [_count_out(ctx, c, with_lines=False) for (c,) in rows], "total": total}


@router.get("/counts/{cid}")
def get_count(cid: int, ctx: Ctx = Depends(require("inventory:read"))):
    return _count_out(ctx, get_owned(ctx, StockCount, cid, "盘点单"))


@router.put("/counts/{cid}")
def update_count(cid: int, data: CountUpdateIn, ctx: Ctx = Depends(require("inventory:adjust"))):
    c, _ = run_posting(ctx, lambda: (stock.update_count(ctx, cid, data), True), None)
    return _count_out(ctx, c)


@router.post("/counts/{cid}/post")
def post_count(cid: int, ctx: Ctx = Depends(require("inventory:adjust"))):
    c, _ = run_posting(ctx, lambda: (stock.post_count(ctx, cid), True), None)
    return _count_out(ctx, c)


@router.post("/counts/{cid}/cancel")
def cancel_count(cid: int, ctx: Ctx = Depends(require("inventory:adjust"))):
    c, _ = run_posting(ctx, lambda: (stock.cancel_count(ctx, cid), True), None)
    return _count_out(ctx, c, with_lines=False)


# ------------------------------------------------------------------ traceability
@router.get("/trace")
def batch_trace(product_id: int, batch_no: str, ctx: Ctx = Depends(require("inventory:read"))):
    """Backward (supplier, receipts) and forward (customers, shipments) trace of one batch."""
    p = get_owned(ctx, Product, product_id, "商品")
    b = ctx.db.execute(select(InventoryBatch).where(InventoryBatch.tenant_id == ctx.tenant_id,
                                                    InventoryBatch.product_id == p.id,
                                                    InventoryBatch.batch_no == batch_no)).scalar_one_or_none()
    cost = ctx.can("cost:view")
    price_ok = ctx.can("sales:price")
    inbound = []
    if ctx.can("purchase:read"):
        for rl, rc, po, sname in ctx.db.execute(
                select(PurchaseReceiptLine, PurchaseReceipt, PurchaseOrder, Supplier.name)
                .join(PurchaseReceipt, PurchaseReceipt.id == PurchaseReceiptLine.receipt_id)
                .join(PurchaseOrder, PurchaseOrder.id == PurchaseReceipt.order_id)
                .join(Supplier, Supplier.id == PurchaseReceipt.supplier_id)
                .where(PurchaseReceiptLine.tenant_id == ctx.tenant_id, PurchaseReceiptLine.product_id == p.id,
                       PurchaseReceiptLine.batch_no == batch_no).order_by(PurchaseReceipt.biz_date)).all():
            inbound.append(ser({"doc_no": rc.doc_no, "receipt_id": rc.id, "biz_date": rc.biz_date, "supplier_id": rc.supplier_id,
                                "supplier_name": sname, "order_id": po.id, "order_doc_no": po.doc_no, "qty": rl.qty,
                                "returned_qty": rl.returned_qty, **({"amount": rl.amount + rl.charge_amount} if cost else {})}))
    outbound = []
    if ctx.can("sales:read"):
        from app.services.sales import visible_filter
        stmt = (select(SalesShipmentLine, SalesShipment, SalesOrder, Customer.name)
                .join(SalesShipment, SalesShipment.id == SalesShipmentLine.shipment_id)
                .join(SalesOrder, SalesOrder.id == SalesShipment.order_id)
                .join(Customer, Customer.id == SalesShipment.customer_id)
                .where(SalesShipmentLine.tenant_id == ctx.tenant_id, SalesShipmentLine.product_id == p.id,
                       SalesShipmentLine.batch_no == batch_no).order_by(SalesShipment.biz_date))
        for sl, sh, so, cname in ctx.db.execute(visible_filter(ctx, stmt)).all():
            outbound.append(ser({"doc_no": sh.doc_no, "shipment_id": sh.id, "biz_date": sh.biz_date,
                                 "customer_id": sh.customer_id, "customer_name": cname, "order_id": so.id,
                                 "order_doc_no": so.doc_no, "qty": sl.qty, "returned_qty": sl.returned_qty,
                                 "direct": sh.direct_receipt_id is not None,
                                 **({"amount": sl.amount} if price_ok else {})}))
    movs = ctx.db.execute(select(InventoryMovement, Warehouse.name).join(Warehouse, Warehouse.id == InventoryMovement.warehouse_id)
                          .where(InventoryMovement.tenant_id == ctx.tenant_id, InventoryMovement.product_id == p.id,
                                 InventoryMovement.batch_no == batch_no).order_by(InventoryMovement.id)).all()
    from app.routers.inventory import MOVE_LABELS
    mexcl = set() if cost else {"unit_cost", "amount", "balance_amount"}
    balances = [row(bal, exclude={"amount"} if not cost else set(), warehouse_name=w) for bal, w in ctx.db.execute(
        select(InventoryBalance, Warehouse.name).join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
        .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBalance.product_id == p.id,
               InventoryBalance.batch_no == batch_no, InventoryBalance.qty > 0, Warehouse.is_virtual.is_(False))).all()]
    resv = ctx.db.execute(select(StockReservation).where(StockReservation.tenant_id == ctx.tenant_id,
                                                         StockReservation.product_id == p.id,
                                                         StockReservation.batch_no == batch_no, stock.RESV_ACTIVE)).scalars().all()
    from app.services import quality
    return {
        "product": row(p, exclude={"purchase_price", "sale_price"}),
        "batch": row(b, supplier_name=(ctx.db.get(Supplier, b.supplier_id).name if b and b.supplier_id else None)) if b else None,
        "inbound": inbound, "outbound": outbound,
        "customers": sorted({o["customer_name"] for o in outbound}),
        "balances": balances, "reservations": _resv_rows(ctx, resv) if resv else [],
        "movements": [row(m, exclude=mexcl, warehouse_name=w, move_label=MOVE_LABELS.get(m.move_type, m.move_type))
                      for m, w in movs],
        **quality.batch_links(ctx, p.id, batch_no),
    }


@router.get("/alerts")
def stock_alerts(ctx: Ctx = Depends(require("inventory:read"))) -> dict:
    """Held and expiring / expired batches with stock."""
    days = int(tenant_settings(ctx)["batch_expiry_alert_days"])
    res = list_batches(expiring_days=days, page_size=200, ctx=ctx)["items"]
    held = list_batches(status="hold", page_size=200, ctx=ctx)["items"]
    return {"expiring": res, "held": held, "days": days}
