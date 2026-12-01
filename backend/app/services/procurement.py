"""Sales-linked purchasing (以销定采) and supplier direct shipment (供应商直发). See DECISIONS D-16."""
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.deps import Ctx
from app.models import (InventoryBalance, Product, PurchaseOrder, PurchaseOrderLine, SalesOrder, SalesOrderLine,
                        SalesShipment, Supplier, Warehouse)
from app.numbers import ZERO, biz_today, qty as q4
from app.schemas.trade import (DirectShipIn, FulfilLineIn, LinkedPOIn, OrderLineIn, PurchaseOrderIn, ReceiptIn,
                               ShipmentIn)
from app.services import purchase, sales
from app.services.common import BizError, audit, get_owned
from app.services.trade_common import over_delivery_tolerance

ACTIVE_PO = ("draft", "approved", "partial", "completed")
VIRTUAL_CODE = "DIRECT"


def virtual_warehouse(ctx: Ctx) -> Warehouse:
    ctx.db.execute(pg_insert(Warehouse).values(tenant_id=ctx.tenant_id, code=VIRTUAL_CODE, name="直发在途（虚拟仓）",
                                               is_virtual=True, is_active=True)
                   .on_conflict_do_nothing(constraint="warehouses_tenant_id_code_key"))
    wh = ctx.db.execute(select(Warehouse).where(Warehouse.tenant_id == ctx.tenant_id,
                                                Warehouse.code == VIRTUAL_CODE)).scalar_one()
    if not wh.is_virtual:
        raise BizError(f"仓库编码 {VIRTUAL_CODE} 已被普通仓库占用，请修改该仓库编码后再使用直发", 409)
    return wh


def linked_qty(ctx: Ctx, so_line_ids: list[int]) -> dict[int, Decimal]:
    """Base quantity already on active purchase orders linked to each sales order line."""
    if not so_line_ids:
        return {}
    rows = ctx.db.execute(
        select(PurchaseOrderLine.sales_order_line_id, func.sum(PurchaseOrderLine.qty))
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
        .where(PurchaseOrder.tenant_id == ctx.tenant_id, PurchaseOrder.status.in_(ACTIVE_PO),
               PurchaseOrderLine.sales_order_line_id.in_(so_line_ids))
        .group_by(PurchaseOrderLine.sales_order_line_id)).all()
    return {k: Decimal(v) for k, v in rows}


def suggestions(ctx: Ctx, so: SalesOrder) -> list[dict]:
    """Per sales line: open qty, already linked purchase qty, free stock, suggested purchase qty, last supplier/price."""
    ids = [l.id for l in so.lines]
    linked = linked_qty(ctx, ids)
    pids = list({l.product_id for l in so.lines})
    on_hand = dict(ctx.db.execute(
        select(InventoryBalance.product_id, func.sum(InventoryBalance.qty))
        .join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
        .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBalance.product_id.in_(pids),
               Warehouse.is_virtual.is_(False)).group_by(InventoryBalance.product_id)).all())
    reserved = dict(ctx.db.execute(
        select(SalesOrderLine.product_id, func.sum(SalesOrderLine.qty - SalesOrderLine.shipped_qty))
        .join(SalesOrder, SalesOrder.id == SalesOrderLine.order_id)
        .where(SalesOrder.tenant_id == ctx.tenant_id, SalesOrder.status.in_(("approved", "partial")),
               SalesOrderLine.shipped_qty < SalesOrderLine.qty, SalesOrderLine.product_id.in_(pids),
               SalesOrderLine.order_id != so.id).group_by(SalesOrderLine.product_id)).all())
    out = []
    used_free: dict[int, Decimal] = {}
    for l in so.lines:
        p = ctx.db.get(Product, l.product_id)
        open_qty = max(l.qty - l.shipped_qty, ZERO)
        free_total = Decimal(on_hand.get(l.product_id, 0)) - Decimal(reserved.get(l.product_id, 0))
        free = max(free_total - used_free.get(l.product_id, ZERO), ZERO)
        uncovered = max(open_qty - linked.get(l.id, ZERO), ZERO)
        from_stock = min(free, uncovered)
        used_free[l.product_id] = used_free.get(l.product_id, ZERO) + from_stock
        last = ctx.db.execute(
            select(PurchaseOrder.supplier_id, Supplier.name, PurchaseOrderLine.entry_price, PurchaseOrderLine.unit,
                   PurchaseOrder.order_date)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
            .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
            .where(PurchaseOrder.tenant_id == ctx.tenant_id, PurchaseOrderLine.product_id == l.product_id,
                   PurchaseOrder.status.notin_(("draft", "cancelled")))
            .order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()).limit(1)).first()
        out.append({
            "sales_order_line_id": l.id, "line_no": l.line_no, "product_id": p.id, "product_code": p.code,
            "product_name": p.name, "spec": p.spec, "base_unit": p.base_unit, "unit": l.unit, "unit_factor": l.unit_factor,
            "ordered_qty": l.qty, "shipped_qty": l.shipped_qty, "open_qty": open_qty,
            "linked_po_qty": linked.get(l.id, ZERO), "free_stock": free, "suggested_qty": uncovered - from_stock,
            "last_supplier_id": last[0] if last else None, "last_supplier_name": last[1] if last else None,
            "last_price": last[2] if last else p.purchase_price, "last_price_unit": last[3] if last else p.base_unit,
        })
    return out


def create_linked_po(ctx: Ctx, so_id: int, data: LinkedPOIn, idem: str | None):
    so = get_owned(ctx, SalesOrder, so_id, "销售订单", lock=True)
    if so.status not in ("approved", "partial"):
        raise BizError("销售订单需已审核且未完成，才能生成采购订单", 409)
    lines_by_id = {l.id: l for l in so.lines}
    tol = over_delivery_tolerance(ctx)
    already = linked_qty(ctx, list(lines_by_id))
    po_lines, links = [], []
    for li in data.lines:
        sl = lines_by_id.get(li.sales_order_line_id)
        if sl is None:
            raise BizError("采购明细不属于该销售订单")
        po_lines.append(OrderLineIn(product_id=sl.product_id, unit=li.unit, qty=li.qty, unit_price=li.unit_price,
                                    remark=f"销售订单 {so.doc_no} 第{sl.line_no}行"))
        links.append(sl)
    po, created = purchase.create_order(ctx, PurchaseOrderIn(
        supplier_id=data.supplier_id, expected_date=data.expected_date,
        remark=(data.remark or "") + (f"（直发客户，销售订单 {so.doc_no}）" if data.direct_ship else f"（以销定采 {so.doc_no}）"),
        lines=po_lines), idem)
    if not created:
        return po, False
    for pl, sl in zip(po.lines, links):
        pl.sales_order_line_id = sl.id
        if data.direct_ship:  # a direct shipment can never deliver more than the customer ordered (+ tolerance)
            open_qty = sl.qty * (1 + tol) - sl.shipped_qty - already.get(sl.id, ZERO)
            if pl.qty > open_qty:
                raise BizError(f"第{sl.line_no}行直发采购数量 {pl.qty} 超过该销售行未发数量 {max(open_qty, ZERO)}")
            already[sl.id] = already.get(sl.id, ZERO) + pl.qty
    po.sales_order_id = so.id
    po.direct_ship = data.direct_ship
    po.ship_to_address = so.delivery_address if data.direct_ship else None
    audit(ctx, "create", "purchase_order", po.id,
          f"{'直发' if data.direct_ship else '以销定采'}：由销售订单 {so.doc_no} 生成采购订单", po.doc_no)
    return po, True


def direct_ship(ctx: Ctx, po_id: int, data: DirectShipIn, idem: str | None):
    """Post the purchase receipt and the sales shipment for a supplier direct delivery in one transaction."""
    po = get_owned(ctx, PurchaseOrder, po_id, "采购订单", lock=True)
    if not po.direct_ship or not po.sales_order_id:
        raise BizError("该采购订单不是直发订单", 409)
    so = get_owned(ctx, SalesOrder, po.sales_order_id, "销售订单", lock=True)
    if so.status not in ("approved", "partial"):
        raise BizError(f"关联销售订单 {so.doc_no} 未审核或已完成/关闭，不能直发出库", 409)
    wh = virtual_warehouse(ctx)
    pol = {l.id: l for l in po.lines}
    d = data.biz_date or biz_today()
    rc_lines, ship_lines = [], []
    for i, li in enumerate(data.lines):
        pl = pol.get(li.order_line_id)
        if pl is None or pl.sales_order_line_id is None:
            raise BizError("直发明细不属于该采购订单或未关联销售行")
        batch = (li.batch_no or "").strip() or f"{po.doc_no}-{pl.line_no}"  # traceable per direct delivery
        rc_lines.append(FulfilLineIn(order_line_id=pl.id, qty=li.qty, settle_qty=li.settle_qty, batch_no=batch))
        ship_lines.append(FulfilLineIn(order_line_id=pl.sales_order_line_id, qty=li.qty, settle_qty=li.sales_settle_qty,
                                       batch_no=batch))
    rkey = idem[:74] if idem else None
    rc, created = purchase.receive(ctx, po.id, ReceiptIn(warehouse_id=wh.id, biz_date=d, remark="供应商直发客户",
                                                         lines=rc_lines, charges=data.charges), rkey,
                                  allow_virtual=True)
    sh, _ = sales.ship(ctx, so.id, ShipmentIn(warehouse_id=wh.id, biz_date=d, remark=data.remark or "供应商直发",
                                             delivery_address=po.ship_to_address or so.delivery_address,
                                             carrier=data.carrier, vehicle_no=data.vehicle_no, driver=data.driver,
                                             lines=ship_lines, customer_charges=data.customer_charges),
                       (rkey + ":ship") if rkey else None, allow_virtual=True)
    if created:
        sh.direct_receipt_id = rc.id
        audit(ctx, "post", "direct_shipment", sh.id, f"供应商直发：入库 {rc.doc_no} → 出库 {sh.doc_no}", sh.doc_no)
    return rc, sh, created
