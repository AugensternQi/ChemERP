"""Deliveries (运单), tracking, proof of delivery, printable documents and PDF export."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from sqlalchemy import or_, select

from app.deps import Ctx, get_ctx, require
from app.models import (Customer, Delivery, DeliveryEvent, Driver, LogisticsProvider, Product, SalesOrder, SalesShipment,
                        SalesShipmentLine, User, Vehicle)
from app.models.logistics import DELIVERY_STATUS
from app.routers.util import paginate, run_posting
from app.schemas.logistics import DeliveryIn, SignIn, TrackIn
from app.serialize import row
from app.services import logistics as lg
from app.services import pdf, printing
from app.services.attachments import register
from app.services.common import get_owned

router = APIRouter(prefix="/api", tags=["logistics"])
register("delivery", Delivery, "sales:read", "sales:ship")


def _out(ctx: Ctx, d: Delivery, full=True) -> dict:
    sh = ctx.db.get(SalesShipment, d.shipment_id)
    so = ctx.db.get(SalesOrder, sh.order_id)
    extra = dict(shipment_doc_no=sh.doc_no, shipment_date=sh.biz_date.isoformat(), order_id=so.id, order_doc_no=so.doc_no,
                 customer_name=ctx.db.get(Customer, sh.customer_id).name, address=sh.delivery_address,
                 status_label=DELIVERY_STATUS[d.status],
                 provider_name=ctx.db.get(LogisticsProvider, d.provider_id).name if d.provider_id else sh.carrier,
                 plate_no=ctx.db.get(Vehicle, d.vehicle_id).plate_no if d.vehicle_id else sh.vehicle_no,
                 driver_name=ctx.db.get(Driver, d.driver_id).name if d.driver_id else sh.driver)
    if full:
        users = dict(ctx.db.execute(select(User.id, User.display_name).where(User.tenant_id == ctx.tenant_id)).all())
        signed = {s.shipment_line_id: s for s in d.signed_lines}
        prods = {p.id: p for p in ctx.db.execute(select(Product).where(Product.id.in_({l.product_id for l in sh.lines} or {0}))).scalars()}
        extra["events"] = [row(e, created_by_name=users.get(e.created_by), status_label=DELIVERY_STATUS.get(e.status)) for e in d.events]
        extra["lines"] = [{"shipment_line_id": l.id, "product_name": prods[l.product_id].name, "batch_no": l.batch_no,
                           "unit": prods[l.product_id].base_unit, "qty": str(l.qty), "settle_qty": str(l.settle_qty),
                           "signed_qty": str(signed[l.id].signed_qty) if l.id in signed else None,
                           "variance": l.id in signed and signed[l.id].signed_qty != l.settle_qty} for l in sh.lines]
    return row(d, **extra)


@router.get("/deliveries")
def list_deliveries(q: str | None = None, status: str | None = None, page: int = 1, page_size: int = 20,
                    ctx: Ctx = Depends(require("sales:read"))):
    from app.services.sales import visible_filter
    stmt = (select(Delivery).join(SalesShipment, SalesShipment.id == Delivery.shipment_id)
            .join(SalesOrder, SalesOrder.id == SalesShipment.order_id)
            .join(Customer, Customer.id == SalesShipment.customer_id).where(Delivery.tenant_id == ctx.tenant_id))
    stmt = visible_filter(ctx, stmt)
    if q:
        stmt = stmt.where(or_(Delivery.doc_no.ilike(f"%{q}%"), SalesShipment.doc_no.ilike(f"%{q}%"),
                              Customer.name.ilike(f"%{q}%"), Delivery.tracking_no.ilike(f"%{q}%")))
    if status == "variance":
        stmt = stmt.where(Delivery.has_variance)
    elif status:
        stmt = stmt.where(Delivery.status.in_(status.split(",")))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[Delivery.id.desc()])
    return {"items": [_out(ctx, d, full=False) for (d,) in rows], "total": total}


@router.get("/deliveries/{did}")
def get_delivery(did: int, ctx: Ctx = Depends(require("sales:read"))):
    from app.services.sales import get_visible_order
    d = get_owned(ctx, Delivery, did, "运单")
    get_visible_order(ctx, ctx.db.get(SalesShipment, d.shipment_id).order_id)
    return _out(ctx, d)


@router.get("/sales-shipments/{sid}/delivery")
def shipment_delivery(sid: int, ctx: Ctx = Depends(require("sales:read"))):
    d = ctx.db.execute(select(Delivery).where(Delivery.tenant_id == ctx.tenant_id, Delivery.shipment_id == sid)).scalar_one_or_none()
    return _out(ctx, d) if d else None


@router.post("/sales-shipments/{sid}/delivery", status_code=201)
def create_delivery(sid: int, data: DeliveryIn, ctx: Ctx = Depends(require("sales:ship"))):
    d, _ = run_posting(ctx, lambda: (lg.create(ctx, sid, data), True),
                       lambda: ctx.db.execute(select(Delivery).where(Delivery.tenant_id == ctx.tenant_id,
                                                                     Delivery.shipment_id == sid)).scalar_one_or_none())
    return _out(ctx, d)


@router.put("/deliveries/{did}")
def update_delivery(did: int, data: DeliveryIn, ctx: Ctx = Depends(require("sales:ship"))):
    d, _ = run_posting(ctx, lambda: (lg.update(ctx, did, data), True), None)
    return _out(ctx, d)


@router.post("/deliveries/{did}/track")
def track_delivery(did: int, data: TrackIn, ctx: Ctx = Depends(require("sales:ship"))):
    d, _ = run_posting(ctx, lambda: (lg.track(ctx, did, data.status, data.location, data.note), True), None)
    return _out(ctx, d)


@router.post("/deliveries/{did}/sign")
def sign_delivery(did: int, data: SignIn, ctx: Ctx = Depends(require("sales:ship"))):
    d, _ = run_posting(ctx, lambda: (lg.sign(ctx, did, data), True), None)
    return _out(ctx, d)


# ------------------------------------------------------------------ printing
@router.get("/print/{doc_type}/{doc_id}")
def print_data(doc_type: str, doc_id: int, with_price: bool = False, ctx: Ctx = Depends(get_ctx)):
    return printing.build(ctx, doc_type, doc_id, with_price)


@router.get("/print/{doc_type}/{doc_id}/pdf")
def print_pdf(doc_type: str, doc_id: int, with_price: bool = False, ctx: Ctx = Depends(get_ctx)):
    doc = printing.build(ctx, doc_type, doc_id, with_price)
    data = pdf.render(doc)
    name = f"{printing.TYPES[doc_type]}_{doc['doc_no']}.pdf"
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(name)}"})


