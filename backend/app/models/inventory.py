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


BATCH_STATUSES = {"normal": "正常", "hold": "冻结"}


class InventoryBatch(IdMixin, TenantMixin, Base):
    """Batch master (per product + batch number): dates, origin, quality hold. Created on first receipt of the batch."""
    __tablename__ = "inventory_batches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "product_id", "batch_no", name="uq_inv_batch"),
        CheckConstraint("status IN ('normal','hold')", name="ck_inv_batch_status"),
    )
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False, index=True)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"))
    mfg_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="normal", server_default="normal")
    hold_reason: Mapped[str | None] = mapped_column(String(300))
    held_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    held_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    remark: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class StockReservation(IdMixin, TenantMixin, Base):
    """Hard reservation of stock for a sales order line (锁库). batch_no '' = any batch in the warehouse.
    Active remaining = qty - consumed_qty while released_at is null. Shipments of the line consume it."""
    __tablename__ = "stock_reservations"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_resv_qty_pos"),
        CheckConstraint("consumed_qty >= 0 AND consumed_qty <= qty", name="ck_resv_consumed"),
        CheckConstraint("source IN ('manual','po_receipt')", name="ck_resv_source"),
    )
    sales_order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_orders.id"), nullable=False, index=True)
    sales_order_line_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_order_lines.id"), nullable=False, index=True)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False, index=True)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    consumed_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    receipt_line_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("purchase_receipt_lines.id"))
    remark: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    release_reason: Mapped[str | None] = mapped_column(String(300))


class StockTransfer(IdMixin, TenantMixin, Base):
    """调拨单: posted on creation; moves batches between warehouses at their current cost."""
    __tablename__ = "stock_transfers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_no", name="uq_trf_doc_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_trf_idem"),
        CheckConstraint("from_warehouse_id <> to_warehouse_id", name="ck_trf_wh_differ"),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    biz_date: Mapped[date] = mapped_column(Date, nullable=False)
    from_warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    to_warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    lines: Mapped[list["StockTransferLine"]] = relationship(order_by="StockTransferLine.id")


class StockTransferLine(IdMixin, TenantMixin, Base):
    __tablename__ = "stock_transfer_lines"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_trfl_qty_pos"),)
    transfer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("stock_transfers.id"), nullable=False, index=True)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))


class StockCount(IdMixin, TenantMixin, Base):
    """盘点单: draft (book snapshot + counted quantities) -> posted (differences posted as count_in/count_out)."""
    __tablename__ = "stock_counts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_no", name="uq_cnt_doc_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_cnt_idem"),
        CheckConstraint("status IN ('draft','posted','cancelled')", name="ck_cnt_status"),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    count_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    remark: Mapped[str | None] = mapped_column(Text)
    gain_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    loss_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    posted_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    lines: Mapped[list["StockCountLine"]] = relationship(order_by="StockCountLine.id", cascade="all, delete-orphan")


class StockCountLine(IdMixin, TenantMixin, Base):
    __tablename__ = "stock_count_lines"
    __table_args__ = (
        UniqueConstraint("count_id", "product_id", "batch_no", name="uq_cntl_key"),
        CheckConstraint("counted_qty IS NULL OR counted_qty >= 0", name="ck_cntl_counted_nonneg"),
    )
    count_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("stock_counts.id"), nullable=False, index=True)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    book_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))  # snapshot at creation
    counted_qty: Mapped[Decimal | None] = mapped_column(Qty)
    posted_book_qty: Mapped[Decimal | None] = mapped_column(Qty)  # book qty at posting time
    diff_qty: Mapped[Decimal | None] = mapped_column(Qty)
    amount: Mapped[Decimal | None] = mapped_column(Money)  # signed value of the difference
    remark: Mapped[str | None] = mapped_column(String(300))
