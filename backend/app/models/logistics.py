"""Logistics: carriers (物流商), vehicles, drivers, deliveries (运单) with tracking events and proof of delivery."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IdMixin, Qty, TenantMixin, TimestampMixin


class LogisticsProvider(IdMixin, TenantMixin, TimestampMixin, Base):
    """物流承运商. supplier_id links the payee used for freight payables."""
    __tablename__ = "logistics_providers"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_lp_name"),)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"))
    contact_name: Mapped[str | None] = mapped_column(String(50))
    phone: Mapped[str | None] = mapped_column(String(50))
    hazmat_license_no: Mapped[str | None] = mapped_column(String(100))  # 道路危险货物运输许可证
    license_expiry: Mapped[date | None] = mapped_column(Date)
    remark: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Vehicle(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "vehicles"
    __table_args__ = (UniqueConstraint("tenant_id", "plate_no", name="uq_vehicle_plate"),)
    provider_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("logistics_providers.id"), index=True)
    plate_no: Mapped[str] = mapped_column(String(20), nullable=False)
    vehicle_type: Mapped[str | None] = mapped_column(String(50))  # 槽罐车/厢式货车/危化品专用车
    is_hazmat: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    capacity_kg: Mapped[Decimal | None] = mapped_column(Qty)
    permit_expiry: Mapped[date | None] = mapped_column(Date)  # 道路运输证有效期
    remark: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Driver(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "drivers"
    provider_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("logistics_providers.id"), index=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(50))
    qualification_no: Mapped[str | None] = mapped_column(String(60))  # 危货从业资格证号
    qualification_expiry: Mapped[date | None] = mapped_column(Date)
    remark: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


DELIVERY_STATUS = {"pending": "待发运", "in_transit": "运输中", "delivered": "已签收", "exception": "异常"}


class Delivery(IdMixin, TenantMixin, TimestampMixin, Base):
    """运单 for one posted sales shipment. Tracking never changes the posted shipment; POD signed quantities that
    differ from the settled quantity are flagged for follow-up (return / adjustment documents)."""
    __tablename__ = "deliveries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_no", name="uq_dlv_doc_no"),
        UniqueConstraint("tenant_id", "shipment_id", name="uq_dlv_shipment"),
        CheckConstraint("status IN ('pending','in_transit','delivered','exception')", name="ck_dlv_status"),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    shipment_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_shipments.id"), nullable=False)
    provider_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("logistics_providers.id"), index=True)
    vehicle_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("vehicles.id"))
    driver_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("drivers.id"))
    tracking_no: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    planned_date: Mapped[date | None] = mapped_column(Date)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    signed_by: Mapped[str | None] = mapped_column(String(50))
    pod_remark: Mapped[str | None] = mapped_column(String(500))
    has_variance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    events: Mapped[list["DeliveryEvent"]] = relationship(order_by="DeliveryEvent.id")
    signed_lines: Mapped[list["DeliverySignedLine"]] = relationship(order_by="DeliverySignedLine.id")


class DeliveryEvent(IdMixin, TenantMixin, Base):
    """Append-only tracking log."""
    __tablename__ = "delivery_events"
    delivery_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("deliveries.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    location: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DeliverySignedLine(IdMixin, TenantMixin, Base):
    """Quantity the consignee signed for, per shipment line (base unit)."""
    __tablename__ = "delivery_signed_lines"
    __table_args__ = (UniqueConstraint("delivery_id", "shipment_line_id", name="uq_dsl_line"),
                      CheckConstraint("signed_qty >= 0", name="ck_dsl_nonneg"))
    delivery_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("deliveries.id"), nullable=False, index=True)
    shipment_line_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_shipment_lines.id"), nullable=False)
    signed_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    remark: Mapped[str | None] = mapped_column(String(300))
