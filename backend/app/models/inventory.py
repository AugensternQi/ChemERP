from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, Date, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IdMixin, Money, Price, Qty, TenantMixin


class InventoryBalance(IdMixin, TenantMixin, Base):
    """Current stock per (warehouse, product, batch). Value is tracked per batch row."""
    __tablename__ = "inventory_balances"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "product_id", "batch_no", name="uq_inv_bal_key"),
        CheckConstraint("qty >= 0", name="ck_inv_bal_qty_nonneg"),
        CheckConstraint("amount >= 0", name="ck_inv_bal_amount_nonneg"),
    )
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False, index=True)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    first_in_date: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class InventoryMovement(IdMixin, TenantMixin, Base):
    """Append-only stock ledger. One row per posted source line."""
    __tablename__ = "inventory_movements"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source_type", "source_line_id", name="uq_inv_mov_source"),
        CheckConstraint("qty <> 0 OR move_type = 'cost_adjust'", name="ck_inv_mov_qty_nonzero"),
    )
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False, index=True)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False, index=True)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    move_type: Mapped[str] = mapped_column(String(30), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)  # signed: + in, - out
    unit_cost: Mapped[Decimal] = mapped_column(Price, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # signed
    balance_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)  # batch balance after
    balance_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    source_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_line_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    biz_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    partner_name: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class InventoryAdjustment(IdMixin, TenantMixin, Base):
    """Stock adjustment / opening stock / count result. Posted on creation."""
    __tablename__ = "inventory_adjustments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_no", name="uq_adj_doc_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_adj_idem"),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    biz_date: Mapped[date] = mapped_column(Date, nullable=False)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(30), nullable=False)  # opening / count / damage / other
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    lines: Mapped[list["InventoryAdjustmentLine"]] = relationship(order_by="InventoryAdjustmentLine.id")


class InventoryAdjustmentLine(IdMixin, TenantMixin, Base):
    __tablename__ = "inventory_adjustment_lines"
    __table_args__ = (CheckConstraint("qty <> 0", name="ck_adjl_qty_nonzero"),)
    adjustment_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("inventory_adjustments.id"), nullable=False, index=True)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)  # signed
    unit_cost: Mapped[Decimal] = mapped_column(Price, nullable=False, default=Decimal("0"))
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
