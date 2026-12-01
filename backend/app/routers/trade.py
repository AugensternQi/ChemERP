"""Purchase & sales document APIs."""
from datetime import date

from fastapi import APIRouter, Depends, Response
from sqlalchemy import or_, select

from app.deps import Ctx, idempotency_key, require
from app.models import (Customer, DocCharge, Product, PurchaseOrder, PurchaseReceipt, PurchaseReceiptLine, PurchaseReturn,
                        PurchaseReturnLine, SalesOrder, SalesReturn, SalesReturnLine, SalesShipment,
                        SalesShipmentLine, Supplier, User, Warehouse)
from app.routers.util import paginate, run_posting
from app.schemas.trade import PurchaseOrderIn, ReceiptIn, ReturnIn, SalesOrderIn, ShipmentIn
from app.serialize import row, ser
from app.services import purchase as ps
from app.services import sales as ss
from app.services.common import find_by_idem, get_owned

router = APIRouter(prefix="/api", tags=["trade"])

SALES_COST_FIELDS = {"ref_unit_cost", "cost_amount", "expected_cost", "charge_amount"}
SALES_PRICE_FIELDS = {"unit_price", "amount", "total_amount", "entry_price", "customer_charge_amount"}
PROFIT_PUBLIC = ("order_amount", "shipped_amount", "returned_amount", "invoiced_amount", "uninvoiced_amount",
                 "revenue", "freight_income", "billed_amount", "received_amount", "outstanding_amount", "collection_rate")


def sales_excl(ctx: Ctx) -> frozenset:
    """Fields hidden on sales documents: cost without cost:view, selling prices without sales:price (D-19)."""
    ex = set()
    if not ctx.can("cost:view"):
        ex |= SALES_COST_FIELDS
    if not ctx.can("sales:price"):
        ex |= SALES_PRICE_FIELDS
    return frozenset(ex)


def visible_profit(ctx: Ctx, p: dict) -> dict:
    if ctx.can("profit:view") and ctx.can("sales:price"):
        return p
    if ctx.can("sales:price"):
        return {k: v for k, v in p.items() if k in PROFIT_PUBLIC}
    return {}


def _names(ctx: Ctx, model, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    col = model.display_name if model is User else model.name
    return dict(ctx.db.execute(select(model.id, col).where(model.tenant_id == ctx.tenant_id, model.id.in_(ids))).all())


def _products(ctx: Ctx, ids) -> dict:
    ids = set(ids)
    if not ids:
        return {}
    return {p.id: p for p in ctx.db.execute(select(Product).where(Product.tenant_id == ctx.tenant_id,
                                                                    Product.id.in_(ids))).scalars()}


def _line_rows(ctx: Ctx, lines, exclude=frozenset()):
    prods = _products(ctx, [l.product_id for l in lines])
    out = []
    for l in lines:
        p = prods[l.product_id]
        extra = dict(product_code=p.code, product_name=p.name, spec=p.spec, grade=p.grade, brand=p.brand,
                     base_unit=p.base_unit, package_unit=p.package_unit,
                     package_size=str(p.package_size) if p.package_size else None)
        if not hasattr(l, "unit_factor"):  # document lines (receipts, shipments, returns) are in base units
            extra["unit"] = p.base_unit
        out.append(row(l, exclude=exclude, **extra))
    return out


def _charges(ctx: Ctx, doc_type: str, doc_ids: list[int], payable: bool = True, customer: bool = True) -> dict[int, list]:
    """Charges per document. payable = paid by us (carrier/supplier); customer = billed to the customer."""
    from app.services.charges import charge_label
    if not doc_ids or not (payable or customer):
        return {}
    out: dict[int, list] = {}
    stmt = (select(DocCharge, Supplier.name, Customer.name)
            .outerjoin(Supplier, Supplier.id == DocCharge.supplier_id)
            .outerjoin(Customer, Customer.id == DocCharge.customer_id)
            .where(DocCharge.tenant_id == ctx.tenant_id, DocCharge.doc_type == doc_type, DocCharge.doc_id.in_(doc_ids))
            .order_by(DocCharge.id))
    if not payable:
        stmt = stmt.where(DocCharge.customer_id.is_not(None))
    if not customer:
        stmt = stmt.where(DocCharge.supplier_id.is_not(None))
    for c, sname, cname in ctx.db.execute(stmt).all():
        out.setdefault(c.doc_id, []).append(row(c, supplier_name=sname, customer_name=cname,
                                                bill_to="customer" if c.customer_id else "payable",
                                                type_label=charge_label(c.charge_type)))
    return out


def _cost_adjustments(ctx: Ctx, doc_type: str, doc_ids: list[int], payable: bool = True, customer: bool = True) -> dict[int, list]:
    from app.models import CostAdjustment
    if not doc_ids:
        return {}
    adjs = ctx.db.execute(select(CostAdjustment).where(CostAdjustment.tenant_id == ctx.tenant_id,
                                                       CostAdjustment.doc_type == doc_type,
                                                       CostAdjustment.doc_id.in_(doc_ids)).order_by(CostAdjustment.id)).scalars().all()
    chg = _charges(ctx, "cost_adjustment", [a.id for a in adjs], payable, customer)
    out: dict[int, list] = {}
    for a in adjs:
        ex = set() if payable else {"total_amount", "inventory_amount", "cogs_amount"}
        if not customer:
            ex.add("customer_amount")
        out.setdefault(a.doc_id, []).append(row(a, exclude=ex, charges=chg.get(a.id, [])))
    return out


def _created(resp: Response, created: bool):
    resp.status_code = 201 if created else 200


# ====================================================================== purchase
def _po_list_stmt(ctx: Ctx, q, status, supplier_id, date_from, date_to):
    stmt = (select(PurchaseOrder, Supplier.name).join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
            .where(PurchaseOrder.tenant_id == ctx.tenant_id))
    if q:
        stmt = stmt.where(or_(PurchaseOrder.doc_no.ilike(f"%{q}%"), Supplier.name.ilike(f"%{q}%")))
    if status:
        stmt = stmt.where(PurchaseOrder.status.in_(status.split(",")))
    if supplier_id:
        stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)
    if date_from:
        stmt = stmt.where(PurchaseOrder.order_date >= date_from)
    if date_to:
        stmt = stmt.where(PurchaseOrder.order_date <= date_to)
    return stmt


@router.get("/purchase-orders")
def list_purchase_orders(q: str | None = None, status: str | None = None, supplier_id: int | None = None,
                         date_from: date | None = None, date_to: date | None = None, page: int = 1,
                         page_size: int = 20, sort: str | None = None, order: str = "desc",
                         ctx: Ctx = Depends(require("purchase:read"))):
    rows, total = paginate(ctx, _po_list_stmt(ctx, q, status, supplier_id, date_from, date_to), page, page_size,
                           PurchaseOrder, sort, order, [PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()])
    return {"items": [row(po, supplier_name=n) for po, n in rows], "total": total}


def _po_detail(ctx: Ctx, po: PurchaseOrder) -> dict:
    receipts = ctx.db.execute(select(PurchaseReceipt).where(PurchaseReceipt.order_id == po.id,
                                                            PurchaseReceipt.tenant_id == ctx.tenant_id)
                              .order_by(PurchaseReceipt.id)).scalars().all()
    returns = ctx.db.execute(select(PurchaseReturn).where(PurchaseReturn.order_id == po.id,
                                                          PurchaseReturn.tenant_id == ctx.tenant_id)
                             .order_by(PurchaseReturn.id)).scalars().all()
    whs = _names(ctx, Warehouse, [r.warehouse_id for r in receipts])
    chg = _charges(ctx, "purchase_receipt", [r.id for r in receipts])
    adjs = _cost_adjustments(ctx, "purchase_receipt", [r.id for r in receipts], customer=False)
    users = _names(ctx, User, [po.created_by, po.approved_by])
    sup = ctx.db.get(Supplier, po.supplier_id)
    so = ctx.db.get(SalesOrder, po.sales_order_id) if po.sales_order_id else None
    so_lines = {l.id: l for l in so.lines} if so else {}
    return row(po, supplier_name=sup.name, sales_order_doc_no=so.doc_no if so else None,
               customer_name=ctx.db.get(Customer, so.customer_id).name if so else None,
               sales_order_status=so.status if so else None,
               sales_line_open={pl.id: ser(so_lines[pl.sales_order_line_id].qty - so_lines[pl.sales_order_line_id].shipped_qty)
                                for pl in po.lines if pl.sales_order_line_id in so_lines}, created_by_name=users.get(po.created_by),
               approved_by_name=users.get(po.approved_by), lines=_line_rows(ctx, po.lines),
               receipts=[row(r, warehouse_name=whs.get(r.warehouse_id), lines=_line_rows(ctx, r.lines),
                             charges=chg.get(r.id, []), adjustments=adjs.get(r.id, [])) for r in receipts],
               returns=[row(r, lines=_line_rows(ctx, r.lines)) for r in returns])


@router.get("/purchase-orders/{po_id}")
def get_purchase_order(po_id: int, ctx: Ctx = Depends(require("purchase:read"))):
    return _po_detail(ctx, get_owned(ctx, PurchaseOrder, po_id, "采购订单"))


@router.post("/purchase-orders")
def create_purchase_order(data: PurchaseOrderIn, resp: Response, idem: str | None = Depends(idempotency_key),
                          ctx: Ctx = Depends(require("purchase:write"))):
    po, created = run_posting(ctx, lambda: ps.create_order(ctx, data, idem),
                              lambda: find_by_idem(ctx, PurchaseOrder, idem))
    _created(resp, created)
    return _po_detail(ctx, po)


@router.put("/purchase-orders/{po_id}")
def update_purchase_order(po_id: int, data: PurchaseOrderIn, ctx: Ctx = Depends(require("purchase:write"))):
    po, _ = run_posting(ctx, lambda: (ps.update_order(ctx, po_id, data), True), None)
    return _po_detail(ctx, po)


_PO_ACTION_PERMS = {"approve": "purchase:approve", "unapprove": "purchase:approve", "cancel": "purchase:write",
                    "close": "purchase:write"}


def _po_action(action: str):
    def handler(po_id: int, ctx: Ctx = Depends(require(_PO_ACTION_PERMS[action]))):
        po, _ = run_posting(ctx, lambda: (ps.transition(ctx, po_id, action), True), None)
        return _po_detail(ctx, po)
    return handler


for _a in _PO_ACTION_PERMS:
    router.add_api_route(f"/purchase-orders/{{po_id}}/{_a}", _po_action(_a), methods=["POST"],
                         name=f"po_{_a}")


@router.post("/purchase-orders/{po_id}/receipts")
def receive_purchase_order(po_id: int, data: ReceiptIn, resp: Response, idem: str | None = Depends(idempotency_key),
                           ctx: Ctx = Depends(require("purchase:receive"))):
    rc, created = run_posting(ctx, lambda: ps.receive(ctx, po_id, data, idem),
                              lambda: find_by_idem(ctx, PurchaseReceipt, idem))
    _created(resp, created)
    return row(rc, lines=_line_rows(ctx, rc.lines))


@router.get("/purchase-receipts")
def list_purchase_receipts(q: str | None = None, page: int = 1, page_size: int = 20,
                           ctx: Ctx = Depends(require("purchase:read"))):
    stmt = (select(PurchaseReceipt, Supplier.name, Warehouse.name, PurchaseOrder.doc_no)
            .join(Supplier, Supplier.id == PurchaseReceipt.supplier_id)
            .join(Warehouse, Warehouse.id == PurchaseReceipt.warehouse_id)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseReceipt.order_id)
            .where(PurchaseReceipt.tenant_id == ctx.tenant_id))
    if q:
        stmt = stmt.where(or_(PurchaseReceipt.doc_no.ilike(f"%{q}%"), Supplier.name.ilike(f"%{q}%")))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[PurchaseReceipt.id.desc()])
    return {"items": [row(r, supplier_name=s, warehouse_name=w, order_doc_no=o) for r, s, w, o in rows],
            "total": total}


@router.get("/purchase-receipts/{rc_id}")
def get_purchase_receipt(rc_id: int, ctx: Ctx = Depends(require("purchase:read"))):
    rc = get_owned(ctx, PurchaseReceipt, rc_id, "采购入库单")
    po = ctx.db.get(PurchaseOrder, rc.order_id)
    return row(rc, order_doc_no=po.doc_no, supplier_name=ctx.db.get(Supplier, rc.supplier_id).name,
               warehouse_name=ctx.db.get(Warehouse, rc.warehouse_id).name, lines=_line_rows(ctx, rc.lines))


@router.post("/purchase-receipts/{rc_id}/returns")
def return_purchase(rc_id: int, data: ReturnIn, resp: Response, idem: str | None = Depends(idempotency_key),
                    ctx: Ctx = Depends(require("purchase:return"))):
    rt, created = run_posting(ctx, lambda: ps.return_goods(ctx, rc_id, data, idem),
                              lambda: find_by_idem(ctx, PurchaseReturn, idem))
    _created(resp, created)
    return row(rt, lines=_line_rows(ctx, rt.lines))


@router.get("/purchase-returns")
def list_purchase_returns(page: int = 1, page_size: int = 20, ctx: Ctx = Depends(require("purchase:read"))):
    stmt = (select(PurchaseReturn, Supplier.name).join(Supplier, Supplier.id == PurchaseReturn.supplier_id)
            .where(PurchaseReturn.tenant_id == ctx.tenant_id))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[PurchaseReturn.id.desc()])
    return {"items": [row(r, supplier_name=s) for r, s in rows], "total": total}


# ====================================================================== sales
@router.get("/sales-orders")
def list_sales_orders(q: str | None = None, status: str | None = None, customer_id: int | None = None,
                      date_from: date | None = None, date_to: date | None = None, page: int = 1,
                      page_size: int = 20, sort: str | None = None, order: str = "desc",
                      ctx: Ctx = Depends(require("sales:read"))):
    stmt = (select(SalesOrder, Customer.name).join(Customer, Customer.id == SalesOrder.customer_id)
            .where(SalesOrder.tenant_id == ctx.tenant_id))
    stmt = ss.visible_filter(ctx, stmt)
    if q:
        stmt = stmt.where(or_(SalesOrder.doc_no.ilike(f"%{q}%"), Customer.name.ilike(f"%{q}%")))
    if status:
        stmt = stmt.where(SalesOrder.status.in_(status.split(",")))
    if customer_id:
        stmt = stmt.where(SalesOrder.customer_id == customer_id)
    if date_from:
        stmt = stmt.where(SalesOrder.order_date >= date_from)
    if date_to:
        stmt = stmt.where(SalesOrder.order_date <= date_to)
    rows, total = paginate(ctx, stmt, page, page_size, SalesOrder, sort, order,
                           [SalesOrder.order_date.desc(), SalesOrder.id.desc()])
    excl = sales_excl(ctx)
    users = _names(ctx, User, [so.salesperson_id for so, _ in rows])
    return {"items": [row(so, exclude=excl, customer_name=n, salesperson_name=users.get(so.salesperson_id))
                      for so, n in rows], "total": total}


def _so_detail(ctx: Ctx, so: SalesOrder) -> dict:
    excl = sales_excl(ctx)
    shipments = ctx.db.execute(select(SalesShipment).where(SalesShipment.order_id == so.id,
                                                           SalesShipment.tenant_id == ctx.tenant_id)
                               .order_by(SalesShipment.id)).scalars().all()
    returns = ctx.db.execute(select(SalesReturn).where(SalesReturn.order_id == so.id,
                                                       SalesReturn.tenant_id == ctx.tenant_id)
                             .order_by(SalesReturn.id)).scalars().all()
    whs = _names(ctx, Warehouse, [s.warehouse_id for s in shipments])
    chg = _charges(ctx, "sales_shipment", [s.id for s in shipments], payable=ctx.can("cost:view"),
                   customer=ctx.can("sales:price"))
    adjs = _cost_adjustments(ctx, "sales_shipment", [s.id for s in shipments], payable=ctx.can("cost:view"),
                             customer=ctx.can("sales:price"))
    users = _names(ctx, User, [so.created_by, so.approved_by, so.salesperson_id])
    cust = ctx.db.get(Customer, so.customer_id)
    profit = ss.order_profit(ctx, so)
    linked_pos = []
    if ctx.can("purchase:read"):
        linked_pos = [row(p, supplier_name=n, exclude={"remark"}) for p, n in ctx.db.execute(
            select(PurchaseOrder, Supplier.name).join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
            .where(PurchaseOrder.tenant_id == ctx.tenant_id, PurchaseOrder.sales_order_id == so.id)
            .order_by(PurchaseOrder.id)).all()]
    profit = visible_profit(ctx, profit)
    return row(so, exclude=excl, customer_name=cust.name, created_by_name=users.get(so.created_by),
               approved_by_name=users.get(so.approved_by), salesperson_name=users.get(so.salesperson_id),
               lines=_line_rows(ctx, so.lines, excl),
               shipments=[row(s, exclude=excl, warehouse_name=whs.get(s.warehouse_id), charges=chg.get(s.id, []),
                              adjustments=adjs.get(s.id, []), lines=_line_rows(ctx, s.lines, excl)) for s in shipments],
               returns=[row(r, exclude=excl, lines=_line_rows(ctx, r.lines, excl)) for r in returns],
               profit=row_profit(profit), linked_purchase_orders=linked_pos)


def row_profit(p: dict) -> dict:
    from app.serialize import ser
    return ser(p)


@router.get("/sales-orders/{so_id}")
def get_sales_order(so_id: int, ctx: Ctx = Depends(require("sales:read"))):
    return _so_detail(ctx, ss.get_visible_order(ctx, so_id))


@router.post("/sales-orders")
def create_sales_order(data: SalesOrderIn, resp: Response, idem: str | None = Depends(idempotency_key),
                       ctx: Ctx = Depends(require("sales:write"))):
    so, created = run_posting(ctx, lambda: ss.create_order(ctx, data, idem),
                              lambda: find_by_idem(ctx, SalesOrder, idem))
    _created(resp, created)
    return _so_detail(ctx, so)


@router.put("/sales-orders/{so_id}")
def update_sales_order(so_id: int, data: SalesOrderIn, ctx: Ctx = Depends(require("sales:write"))):
    so, _ = run_posting(ctx, lambda: (ss.update_order(ctx, so_id, data), True), None)
    return _so_detail(ctx, so)


_SO_ACTION_PERMS = {"approve": "sales:approve", "unapprove": "sales:approve", "cancel": "sales:write",
                    "close": "sales:write"}


def _so_action(action: str):
    def handler(so_id: int, ctx: Ctx = Depends(require(_SO_ACTION_PERMS[action]))):
        so, _ = run_posting(ctx, lambda: (ss.transition(ctx, so_id, action), True), None)
        return _so_detail(ctx, so)
    return handler


for _a in _SO_ACTION_PERMS:
    router.add_api_route(f"/sales-orders/{{so_id}}/{_a}", _so_action(_a), methods=["POST"], name=f"so_{_a}")


@router.post("/sales-orders/{so_id}/shipments")
def ship_sales_order(so_id: int, data: ShipmentIn, resp: Response, idem: str | None = Depends(idempotency_key),
                     ctx: Ctx = Depends(require("sales:ship"))):
    sh, created = run_posting(ctx, lambda: ss.ship(ctx, so_id, data, idem),
                              lambda: find_by_idem(ctx, SalesShipment, idem))
    _created(resp, created)
    excl = sales_excl(ctx)
    return row(sh, exclude=excl, lines=_line_rows(ctx, sh.lines, excl))


@router.get("/sales-shipments")
def list_sales_shipments(q: str | None = None, page: int = 1, page_size: int = 20,
                         ctx: Ctx = Depends(require("sales:read"))):
    stmt = (select(SalesShipment, Customer.name, Warehouse.name, SalesOrder.doc_no)
            .join(Customer, Customer.id == SalesShipment.customer_id)
            .join(Warehouse, Warehouse.id == SalesShipment.warehouse_id)
            .join(SalesOrder, SalesOrder.id == SalesShipment.order_id)
            .where(SalesShipment.tenant_id == ctx.tenant_id))
    stmt = ss.visible_filter(ctx, stmt)
    if q:
        stmt = stmt.where(or_(SalesShipment.doc_no.ilike(f"%{q}%"), Customer.name.ilike(f"%{q}%")))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[SalesShipment.id.desc()])
    excl = sales_excl(ctx)
    return {"items": [row(r, exclude=excl, customer_name=c, warehouse_name=w, order_doc_no=o)
                      for r, c, w, o in rows], "total": total}


@router.get("/sales-shipments/{sh_id}")
def get_sales_shipment(sh_id: int, ctx: Ctx = Depends(require("sales:read"))):
    sh = get_owned(ctx, SalesShipment, sh_id, "销售出库单")
    so = ss.get_visible_order(ctx, sh.order_id)
    excl = sales_excl(ctx)
    return row(sh, exclude=excl, order_doc_no=so.doc_no, customer_name=ctx.db.get(Customer, sh.customer_id).name,
               warehouse_name=ctx.db.get(Warehouse, sh.warehouse_id).name, lines=_line_rows(ctx, sh.lines, excl))


@router.post("/sales-shipments/{sh_id}/returns")
def return_sales(sh_id: int, data: ReturnIn, resp: Response, idem: str | None = Depends(idempotency_key),
                 ctx: Ctx = Depends(require("sales:return"))):
    rt, created = run_posting(ctx, lambda: ss.return_goods(ctx, sh_id, data, idem),
                              lambda: find_by_idem(ctx, SalesReturn, idem))
    _created(resp, created)
    excl = sales_excl(ctx)
    return row(rt, exclude=excl, lines=_line_rows(ctx, rt.lines, excl))


@router.get("/sales-returns")
def list_sales_returns(page: int = 1, page_size: int = 20, ctx: Ctx = Depends(require("sales:read"))):
    stmt = (select(SalesReturn, Customer.name).join(Customer, Customer.id == SalesReturn.customer_id)
            .join(SalesOrder, SalesOrder.id == SalesReturn.order_id)
            .where(SalesReturn.tenant_id == ctx.tenant_id))
    stmt = ss.visible_filter(ctx, stmt)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[SalesReturn.id.desc()])
    excl = sales_excl(ctx)
    return {"items": [row(r, exclude=excl, customer_name=c) for r, c in rows], "total": total}


# ====================================================================== sales-linked purchasing & direct shipment
from app.schemas.trade import DirectShipIn, LinkedPOIn  # noqa: E402
from app.services import procurement as proc  # noqa: E402


@router.get("/sales-orders/{so_id}/procurement")
def procurement_suggestions(so_id: int, ctx: Ctx = Depends(require("purchase:read"))):
    so = get_owned(ctx, SalesOrder, so_id, "销售订单")
    return {"order": {"id": so.id, "doc_no": so.doc_no, "status": so.status,
                      "customer_name": ctx.db.get(Customer, so.customer_id).name, "delivery_address": so.delivery_address},
            "lines": ser(proc.suggestions(ctx, so))}


@router.post("/sales-orders/{so_id}/purchase-orders")
def create_linked_purchase_order(so_id: int, data: LinkedPOIn, resp: Response, idem: str | None = Depends(idempotency_key),
                                 ctx: Ctx = Depends(require("purchase:write"))):
    po, created = run_posting(ctx, lambda: proc.create_linked_po(ctx, so_id, data, idem),
                              lambda: find_by_idem(ctx, PurchaseOrder, idem))
    _created(resp, created)
    return _po_detail(ctx, po)


@router.post("/purchase-orders/{po_id}/direct-ship")
def direct_ship(po_id: int, data: DirectShipIn, resp: Response, idem: str | None = Depends(idempotency_key),
                ctx: Ctx = Depends(require("purchase:receive", "sales:ship"))):
    out = {}

    def go():
        rc, sh, created = proc.direct_ship(ctx, po_id, data, idem)
        out.update(rc=rc, sh=sh)
        return rc, created
    rkey = idem[:74] if idem else None
    _, created = run_posting(ctx, go, lambda: find_by_idem(ctx, PurchaseReceipt, rkey))
    if "sh" not in out:  # concurrent duplicate resolved to the existing receipt
        rc = find_by_idem(ctx, PurchaseReceipt, rkey)
        out["rc"], out["sh"] = rc, ctx.db.execute(select(SalesShipment).where(SalesShipment.direct_receipt_id == rc.id)).scalar_one()
    _created(resp, created)
    excl = sales_excl(ctx)
    return {"receipt": row(out["rc"], lines=_line_rows(ctx, out["rc"].lines)),
            "shipment": row(out["sh"], exclude=excl, lines=_line_rows(ctx, out["sh"].lines, excl))}


# ====================================================================== late costs (费用补录)
from app.schemas.trade import CostAdjustIn  # noqa: E402
from app.services import cost_adjust  # noqa: E402


@router.post("/cost-adjustments")
def post_cost_adjustment(data: CostAdjustIn, resp: Response, idem: str | None = Depends(idempotency_key),
                         ctx: Ctx = Depends(require("charge:write"))):
    from app.models import CostAdjustment
    if data.customer_charges and not ctx.can("sales:price"):
        from fastapi import HTTPException
        raise HTTPException(403, "无权限：向客户收取费用需要 sales:price")
    adj, created = run_posting(ctx, lambda: cost_adjust.create(ctx, data, idem),
                               lambda: find_by_idem(ctx, CostAdjustment, idem))
    _created(resp, created)
    return row(adj, lines=[row(l) for l in adj.lines],
               charges=_charges(ctx, "cost_adjustment", [adj.id]).get(adj.id, []))


@router.get("/cost-adjustments")
def list_cost_adjustments(doc_type: str | None = None, q: str | None = None, page: int = 1, page_size: int = 20,
                          ctx: Ctx = Depends(require("charge:write"))):
    from app.models import CostAdjustment
    stmt = select(CostAdjustment).where(CostAdjustment.tenant_id == ctx.tenant_id)
    if doc_type:
        stmt = stmt.where(CostAdjustment.doc_type == doc_type)
    if not ctx.can("sales:price"):
        stmt = stmt.where(CostAdjustment.doc_type == "purchase_receipt")
    if q:
        stmt = stmt.where(or_(CostAdjustment.doc_no.ilike(f"%{q}%"), CostAdjustment.source_doc_no.ilike(f"%{q}%")))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[CostAdjustment.id.desc()])
    chg = _charges(ctx, "cost_adjustment", [r[0].id for r in rows])
    return {"items": [row(a, charges=chg.get(a.id, [])) for (a,) in rows], "total": total}


# ====================================================================== purchasing demand (no selling prices)
@router.get("/procurement/demand")
def procurement_demand(q: str | None = None, only_uncovered: bool = True, ctx: Ctx = Depends(require("purchase:read"))):
    """Open sales demand for buyers: approved sales order lines not yet shipped, with quantities already on linked
    purchase orders. Deliberately contains no selling prices or profit (D-19)."""
    from app.models import SalesOrderLine
    stmt = (select(SalesOrder, Customer.name, SalesOrderLine)
            .join(Customer, Customer.id == SalesOrder.customer_id)
            .join(SalesOrderLine, SalesOrderLine.order_id == SalesOrder.id)
            .where(SalesOrder.tenant_id == ctx.tenant_id, SalesOrder.status.in_(("approved", "partial")),
                   SalesOrderLine.shipped_qty < SalesOrderLine.qty)
            .order_by(SalesOrder.delivery_date.asc().nulls_last(), SalesOrder.id, SalesOrderLine.line_no))
    if q:
        stmt = stmt.where(or_(SalesOrder.doc_no.ilike(f"%{q}%"), Customer.name.ilike(f"%{q}%")))
    rows = ctx.db.execute(stmt.limit(1000)).all()
    linked = proc.linked_qty(ctx, [l.id for _, _, l in rows])
    prods = _products(ctx, [l.product_id for _, _, l in rows])
    items = []
    for so, cname, l in rows:
        open_qty = l.qty - l.shipped_qty
        uncovered = open_qty - linked.get(l.id, 0)
        if only_uncovered and uncovered <= 0:
            continue
        p = prods[l.product_id]
        items.append(ser({"sales_order_id": so.id, "doc_no": so.doc_no, "customer_name": cname,
                          "order_date": so.order_date, "delivery_date": so.delivery_date, "status": so.status,
                          "line_id": l.id, "line_no": l.line_no, "product_id": p.id, "product_code": p.code,
                          "product_name": p.name, "spec": p.spec, "base_unit": p.base_unit, "unit": l.unit,
                          "unit_factor": l.unit_factor, "ordered_qty": l.qty, "shipped_qty": l.shipped_qty,
                          "open_qty": open_qty, "linked_po_qty": linked.get(l.id, 0),
                          "uncovered_qty": max(uncovered, 0)}))
    return {"items": items, "total": len(items)}
