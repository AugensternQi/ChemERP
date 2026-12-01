"""Delivery tracking (运单) and proof of delivery. See DECISIONS D-22."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.deps import Ctx
from app.models import (Delivery, DeliveryEvent, DeliverySignedLine, Driver, LogisticsProvider, Product, SalesShipment,
                        SalesShipmentLine, Vehicle)
from app.models.logistics import DELIVERY_STATUS
from app.numbers import biz_today, qty as q4
from app.services.common import BizError, audit, get_owned, next_doc_no


def _check_resources(ctx: Ctx, sh: SalesShipment, provider_id, vehicle_id, driver_id):
    """Validate tenant ownership, expired qualifications and hazmat vehicle for hazardous goods (D-22)."""
    today = biz_today()
    prov = get_owned(ctx, LogisticsProvider, provider_id, "物流商") if provider_id else None
    veh = get_owned(ctx, Vehicle, vehicle_id, "车辆") if vehicle_id else None
    drv = get_owned(ctx, Driver, driver_id, "司机") if driver_id else None
    if prov and prov.license_expiry and prov.license_expiry < today:
        raise BizError(f"物流商 {prov.name} 的运输许可证已过期（{prov.license_expiry}）", 409)
    if veh and veh.permit_expiry and veh.permit_expiry < today:
        raise BizError(f"车辆 {veh.plate_no} 道路运输证已过期（{veh.permit_expiry}）", 409)
    if drv and drv.qualification_expiry and drv.qualification_expiry < today:
        raise BizError(f"司机 {drv.name} 从业资格证已过期（{drv.qualification_expiry}）", 409)
    hazardous = ctx.db.execute(select(Product.name).join(SalesShipmentLine, SalesShipmentLine.product_id == Product.id)
                               .where(SalesShipmentLine.shipment_id == sh.id, Product.is_hazardous)).scalars().first()
    if hazardous and veh and not veh.is_hazmat:
        raise BizError(f"{hazardous} 为危险化学品，车辆 {veh.plate_no} 不是危化品运输车辆", 409)
    return prov, veh, drv


def _event(ctx: Ctx, d: Delivery, status: str, location=None, note=None):
    ctx.db.add(DeliveryEvent(tenant_id=ctx.tenant_id, delivery_id=d.id, status=status, location=location, note=note,
                             created_by=ctx.user.id))


def create(ctx: Ctx, shipment_id: int, data) -> Delivery:
    from app.services.sales import get_visible_order
    sh = get_owned(ctx, SalesShipment, shipment_id, "销售出库单")
    get_visible_order(ctx, sh.order_id, lock=True)
    if ctx.db.execute(select(Delivery).where(Delivery.tenant_id == ctx.tenant_id, Delivery.shipment_id == sh.id)).scalar_one_or_none():
        raise BizError("该出库单已有运单", 409)
    prov, veh, drv = _check_resources(ctx, sh, data.provider_id, data.vehicle_id, data.driver_id)
    d = Delivery(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "YD"), shipment_id=sh.id,
                 provider_id=prov.id if prov else None, vehicle_id=veh.id if veh else None, driver_id=drv.id if drv else None,
                 tracking_no=data.tracking_no, planned_date=data.planned_date or sh.biz_date, status="pending",
                 remark=data.remark, created_by=ctx.user.id)
    ctx.db.add(d)
    ctx.db.flush()
    _event(ctx, d, "pending", note="创建运单")
    audit(ctx, "create", "delivery", d.id, f"新建运单（出库单 {sh.doc_no}）", d.doc_no)
    return d


def update(ctx: Ctx, did: int, data) -> Delivery:
    d = get_owned(ctx, Delivery, did, "运单", lock=True)
    if d.status not in ("pending", "exception"):
        raise BizError("运单已发运或已签收，不能修改承运信息", 409)
    sh = ctx.db.get(SalesShipment, d.shipment_id)
    prov, veh, drv = _check_resources(ctx, sh, data.provider_id, data.vehicle_id, data.driver_id)
    d.provider_id, d.vehicle_id, d.driver_id = (prov.id if prov else None), (veh.id if veh else None), (drv.id if drv else None)
    d.tracking_no, d.planned_date, d.remark = data.tracking_no, data.planned_date or d.planned_date, data.remark
    audit(ctx, "update", "delivery", d.id, "修改运单承运信息", d.doc_no)
    return d


def track(ctx: Ctx, did: int, status: str, location: str | None, note: str | None) -> Delivery:
    d = get_owned(ctx, Delivery, did, "运单", lock=True)
    allowed = {"in_transit": {"pending", "in_transit", "exception"}, "exception": {"pending", "in_transit"}}
    if status not in allowed or d.status not in allowed[status]:
        raise BizError(f"当前状态（{DELIVERY_STATUS[d.status]}）不能变更为{DELIVERY_STATUS.get(status, status)}", 409)
    if status == "exception" and not (note or "").strip():
        raise BizError("请填写异常说明")
    if status == "in_transit" and d.dispatched_at is None:
        d.dispatched_at = datetime.now(timezone.utc)
    d.status = status
    _event(ctx, d, status, location, note)
    audit(ctx, "track", "delivery", d.id, f"运单{DELIVERY_STATUS[status]}" + (f"：{location}" if location else "")
          + (f" {note}" if note else ""), d.doc_no)
    return d


def sign(ctx: Ctx, did: int, data) -> Delivery:
    """Proof of delivery. Signed quantities default to the settled quantities; differences flag the delivery."""
    d = get_owned(ctx, Delivery, did, "运单", lock=True)
    if d.status == "delivered":
        raise BizError("运单已签收", 409)
    if not (data.signed_by or "").strip():
        raise BizError("请填写签收人")
    slines = {l.id: l for l in ctx.db.execute(select(SalesShipmentLine).where(SalesShipmentLine.shipment_id == d.shipment_id)).scalars()}
    given = {l.shipment_line_id: l for l in data.lines}
    for lid in given:
        if lid not in slines:
            raise BizError("签收明细不属于该出库单")
    variance = False
    for lid, sl in slines.items():
        g = given.get(lid)
        signed = q4(g.signed_qty) if g else sl.settle_qty
        variance |= signed != sl.settle_qty
        ctx.db.add(DeliverySignedLine(tenant_id=ctx.tenant_id, delivery_id=d.id, shipment_line_id=lid, signed_qty=signed,
                                      remark=g.remark if g else None))
    d.status, d.signed_by, d.pod_remark, d.has_variance = "delivered", data.signed_by.strip(), data.remark, variance
    d.delivered_at = data.delivered_at or datetime.now(timezone.utc)
    if d.dispatched_at is None:
        d.dispatched_at = d.delivered_at
    _event(ctx, d, "delivered", note=f"签收人：{d.signed_by}" + ("；签收数量与结算数量不一致" if variance else ""))
    audit(ctx, "sign", "delivery", d.id, f"运单签收（{d.signed_by}）" + ("，存在数量差异，请核对是否需要退货/调整" if variance else ""),
          d.doc_no)
    return d
