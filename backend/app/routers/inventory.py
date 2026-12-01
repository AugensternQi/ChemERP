from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, or_, select

from app.deps import Ctx, idempotency_key, require
from app.models import (InventoryAdjustment, InventoryBalance, InventoryMovement, Product, PurchaseOrder,
                        PurchaseOrderLine, SalesOrder, SalesOrderLine, Warehouse)
from app.routers.util import paginate, run_posting, xlsx_response
from app.schemas.trade import AdjustmentIn
from app.serialize import row, ser
from app.services.adjustment import create_adjustment
from app.services.common import find_by_idem

router = APIRouter(prefix="/api/inventory", tags=["inventory"])

MOVE_LABELS = {"purchase_in": "采购入库", "sales_out": "销售出库", "purchase_return_out": "采购退货",
               "sales_return_in": "销售退货", "adjust_in": "调整入库", "adjust_out": "调整出库",
               "cost_adjust": "费用补录（调价）", "transfer_in": "调拨入库", "transfer_out": "调拨出库",
               "count_in": "盘盈", "count_out": "盘亏"}


def _open_qty(ctx: Ctx, line_model, order_model, done_col, product_ids=None):
    stmt = (select(line_model.product_id, func.sum(line_model.qty - done_col))
            .join(order_model, order_model.id == line_model.order_id)
            .where(order_model.tenant_id == ctx.tenant_id, order_model.status.in_(("approved", "partial")),
                   done_col < line_model.qty)
            .group_by(line_model.product_id))
    if product_ids is not None:
        stmt = stmt.where(line_model.product_id.in_(product_ids))
    return {k: Decimal(v) for k, v in ctx.db.execute(stmt).all()}


@router.get("/summary")
def stock_summary(q: str | None = None, warehouse_id: int | None = None, only_in_stock: bool = False,
                  low_stock: bool = False, page: int = 1, page_size: int = 20,
                  ctx: Ctx = Depends(require("inventory:read"))):
    """Per-product physical stock (virtual direct-ship warehouse excluded): on hand, reserved, available, in transit."""
    bal = (select(InventoryBalance.product_id.label("pid"), func.sum(InventoryBalance.qty).label("qty"),
                  func.sum(InventoryBalance.amount).label("amount"))
           .join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
           .where(InventoryBalance.tenant_id == ctx.tenant_id, Warehouse.is_virtual.is_(False)))
    if warehouse_id:
        bal = bal.where(InventoryBalance.warehouse_id == warehouse_id)
    bal = bal.group_by(InventoryBalance.product_id).subquery()
    stmt = (select(Product, func.coalesce(bal.c.qty, 0), func.coalesce(bal.c.amount, 0))
            .outerjoin(bal, bal.c.pid == Product.id).where(Product.tenant_id == ctx.tenant_id))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Product.name.ilike(like), Product.code.ilike(like), Product.cas_no.ilike(like),
                              Product.alias.ilike(like)))
    if only_in_stock:
        stmt = stmt.where(bal.c.qty > 0)
    if low_stock:
        stmt = stmt.where(Product.min_stock.is_not(None), func.coalesce(bal.c.qty, 0) < Product.min_stock)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[Product.code])
    ids = [p.id for p, _, _ in rows]
    reserved = _open_qty(ctx, SalesOrderLine, SalesOrder, SalesOrderLine.shipped_qty, ids)
    transit = _open_qty(ctx, PurchaseOrderLine, PurchaseOrder, PurchaseOrderLine.received_qty, ids)
    from app.models import InventoryBatch, StockReservation
    locked = {k: Decimal(v) for k, v in ctx.db.execute(
        select(StockReservation.product_id, func.sum(StockReservation.qty - StockReservation.consumed_qty))
        .where(StockReservation.tenant_id == ctx.tenant_id, StockReservation.released_at.is_(None),
               StockReservation.product_id.in_(ids) if ids else False)
        .group_by(StockReservation.product_id)).all()}
    held = {k: Decimal(v) for k, v in ctx.db.execute(
        select(InventoryBalance.product_id, func.sum(InventoryBalance.qty))
        .join(InventoryBatch, (InventoryBatch.product_id == InventoryBalance.product_id)
              & (InventoryBatch.batch_no == InventoryBalance.batch_no) & (InventoryBatch.tenant_id == InventoryBalance.tenant_id))
        .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBatch.status == "hold",
               InventoryBalance.product_id.in_(ids) if ids else False)
        .group_by(InventoryBalance.product_id)).all()}
    show_cost = ctx.can("cost:view")
    items = []
    for p, qty, amount in rows:
        qty, amount = Decimal(qty), Decimal(amount)
        res = reserved.get(p.id, Decimal(0))
        it = {"product_id": p.id, "code": p.code, "name": p.name, "cas_no": p.cas_no, "spec": p.spec,
              "grade": p.grade, "brand": p.brand, "unit": p.base_unit, "package_unit": p.package_unit,
              "package_size": p.package_size, "min_stock": p.min_stock, "qty": qty, "reserved": res,
              "available": qty - res - held.get(p.id, Decimal(0)), "in_transit": transit.get(p.id, Decimal(0)),
              "locked": locked.get(p.id, Decimal(0)), "held": held.get(p.id, Decimal(0)),
              "low": p.min_stock is not None and qty < p.min_stock}
        if show_cost:
            it["amount"] = amount
            it["avg_cost"] = (amount / qty).quantize(Decimal("0.0001")) if qty > 0 else None
        items.append(ser(it))
    return {"items": items, "total": total}


@router.get("/balances")
def balances(product_id: int | None = None, warehouse_id: int | None = None, q: str | None = None,
             include_zero: bool = False, page: int = 1, page_size: int = 50,
             ctx: Ctx = Depends(require("inventory:read"))):
    """Batch-level balances per warehouse."""
    stmt = (select(InventoryBalance, Product, Warehouse.name)
            .join(Product, Product.id == InventoryBalance.product_id)
            .join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
            .where(InventoryBalance.tenant_id == ctx.tenant_id, Warehouse.is_virtual.is_(False)))
    if not include_zero:
        stmt = stmt.where(InventoryBalance.qty > 0)
    if product_id:
        stmt = stmt.where(InventoryBalance.product_id == product_id)
    if warehouse_id:
        stmt = stmt.where(InventoryBalance.warehouse_id == warehouse_id)
    if q:
        stmt = stmt.where(or_(Product.name.ilike(f"%{q}%"), Product.code.ilike(f"%{q}%"),
                              InventoryBalance.batch_no.ilike(f"%{q}%")))
    rows, total = paginate(ctx, stmt, page, page_size,
                           default_sort=[Product.code, Warehouse.name, InventoryBalance.first_in_date])
    excl = set() if ctx.can("cost:view") else {"amount"}
    return {"items": [row(b, exclude=excl, product_code=p.code, product_name=p.name, spec=p.spec, unit=p.base_unit,
                          warehouse_name=w) for b, p, w in rows], "total": total}


def _movement_stmt(ctx, product_id, warehouse_id, move_type, q, date_from, date_to, batch_no):
    stmt = (select(InventoryMovement, Product, Warehouse.name)
            .join(Product, Product.id == InventoryMovement.product_id)
            .join(Warehouse, Warehouse.id == InventoryMovement.warehouse_id)
            .where(InventoryMovement.tenant_id == ctx.tenant_id))
    if product_id:
        stmt = stmt.where(InventoryMovement.product_id == product_id)
    if warehouse_id:
        stmt = stmt.where(InventoryMovement.warehouse_id == warehouse_id)
    if move_type:
        stmt = stmt.where(InventoryMovement.move_type.in_(move_type.split(",")))
    if batch_no:
        stmt = stmt.where(InventoryMovement.batch_no == batch_no)
    if q:
        stmt = stmt.where(or_(InventoryMovement.doc_no.ilike(f"%{q}%"), Product.name.ilike(f"%{q}%"),
                              InventoryMovement.partner_name.ilike(f"%{q}%")))
    if date_from:
        stmt = stmt.where(InventoryMovement.biz_date >= date_from)
    if date_to:
        stmt = stmt.where(InventoryMovement.biz_date <= date_to)
    return stmt


@router.get("/movements")
def movements(product_id: int | None = None, warehouse_id: int | None = None, move_type: str | None = None,
              q: str | None = None, date_from: date | None = None, date_to: date | None = None,
              batch_no: str | None = None, page: int = 1, page_size: int = 50,
              ctx: Ctx = Depends(require("inventory:read"))):
    stmt = _movement_stmt(ctx, product_id, warehouse_id, move_type, q, date_from, date_to, batch_no)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[InventoryMovement.id.desc()])
    excl = set() if ctx.can("cost:view") else {"unit_cost", "amount", "balance_amount"}
    return {"items": [row(m, exclude=excl, product_code=p.code, product_name=p.name, unit=p.base_unit,
                          warehouse_name=w, move_label=MOVE_LABELS.get(m.move_type, m.move_type))
                      for m, p, w in rows], "total": total}


@router.get("/movements/export")
def export_movements(product_id: int | None = None, warehouse_id: int | None = None, move_type: str | None = None,
                     q: str | None = None, date_from: date | None = None, date_to: date | None = None,
                     ctx: Ctx = Depends(require("inventory:read"))):
    stmt = _movement_stmt(ctx, product_id, warehouse_id, move_type, q, date_from, date_to, None)
    rows = ctx.db.execute(stmt.order_by(InventoryMovement.id).limit(20000)).all()
    cost = ctx.can("cost:view")
    headers = ["日期", "单号", "类型", "仓库", "商品编码", "商品名称", "批号", "数量", "结存数量", "往来单位"]
    if cost:
        headers += ["单位成本", "金额"]
    data = []
    for m, p, w in rows:
        r = [m.biz_date.isoformat(), m.doc_no, MOVE_LABELS.get(m.move_type), w, p.code, p.name, m.batch_no,
             str(m.qty), str(m.balance_qty), m.partner_name]
        if cost:
            r += [str(m.unit_cost), str(m.amount)]
        data.append(r)
    return xlsx_response("库存流水.xlsx", headers, data)


@router.post("/adjustments")
def post_adjustment(data: AdjustmentIn, resp: Response, idem: str | None = Depends(idempotency_key),
                    ctx: Ctx = Depends(require("inventory:adjust"))):
    adj, created = run_posting(ctx, lambda: create_adjustment(ctx, data, idem),
                               lambda: find_by_idem(ctx, InventoryAdjustment, idem))
    resp.status_code = 201 if created else 200
    return row(adj, lines=[row(l) for l in adj.lines])


@router.get("/adjustments")
def list_adjustments(page: int = 1, page_size: int = 20, ctx: Ctx = Depends(require("inventory:read"))):
    stmt = (select(InventoryAdjustment, Warehouse.name).join(Warehouse, Warehouse.id == InventoryAdjustment.warehouse_id)
            .where(InventoryAdjustment.tenant_id == ctx.tenant_id))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[InventoryAdjustment.id.desc()])
    return {"items": [row(a, warehouse_name=w) for a, w in rows], "total": total}
