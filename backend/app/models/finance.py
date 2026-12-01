"""Operational AR/AP using open items + allocations (not a general ledger)."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, String, Text,
                        UniqueConstraint, func, text)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, Money, Price, TenantMixin


class OpenItem(IdMixin, TenantMixin, Base):
    """A receivable (kind=AR) or payable (kind=AP) created by a posted document.

    amount is signed: positive = party owes / we owe; negative = credit (returns).
    settled_amount moves from 0 toward amount as allocations are applied.
    """
    __tablename__ = "open_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source_type", "source_id", name="uq_open_item_source"),
        CheckConstraint("kind IN ('AR','AP')", name="ck_open_item_kind"),
        CheckConstraint(
            "(kind = 'AR' AND customer_id IS NOT NULL AND supplier_id IS NULL) OR "
            "(kind = 'AP' AND supplier_id IS NOT NULL AND customer_id IS NULL)",
            name="ck_open_item_party",
        ),
        CheckConstraint(
            "(amount >= 0 AND settled_amount >= 0 AND settled_amount <= amount) OR "
            "(amount < 0 AND settled_amount <= 0 AND settled_amount >= amount)",
            name="ck_open_item_settled_range",
        ),
        CheckConstraint(
            "(amount >= 0 AND invoiced_amount >= 0 AND invoiced_amount <= amount) OR "
            "(amount < 0 AND invoiced_amount <= 0 AND invoiced_amount >= amount)",
            name="ck_open_item_invoiced_range",
        ),
    )
    kind: Mapped[str] = mapped_column(String(2), nullable=False)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("customers.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"), index=True)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    source_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    order_id: Mapped[int | None] = mapped_column(BigInteger)
    order_doc_no: Mapped[str | None] = mapped_column(String(40))
    biz_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    settled_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    # Invoiced so far (same sign as amount). Red-letter invoices link to negative (return) items.
    invoiced_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"),
                                                     server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Payment(IdMixin, TenantMixin, Base):
    """Customer receipt (kind=receipt, AR) or supplier payment (kind=payment, AP)."""
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_no", name="uq_payment_doc_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_payment_idem"),
        CheckConstraint("amount > 0", name="ck_payment_amount_pos"),
        CheckConstraint("allocated_amount >= 0 AND allocated_amount <= amount", name="ck_payment_alloc_range"),
        CheckConstraint("kind IN ('receipt','payment')", name="ck_payment_kind"),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("customers.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"), index=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("finance_accounts.id"), nullable=False)
    biz_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    allocated_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    method: Mapped[str | None] = mapped_column(String(30))  # 银行转账/承兑汇票/现金/微信...
    reference: Mapped[str | None] = mapped_column(String(100))
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Void (作废): the record is kept; it stops counting toward balances from void_date on.
    void_date: Mapped[date | None] = mapped_column(Date)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    void_reason: Mapped[str | None] = mapped_column(String(300))

    @property
    def is_voided(self) -> bool:
        return self.voided_at is not None


class Allocation(IdMixin, TenantMixin, Base):
    """Applies a payment, or a credit open item (return), against a positive open item."""
    __tablename__ = "allocations"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_alloc_amount_pos"),
        CheckConstraint(
            "(payment_id IS NOT NULL AND credit_item_id IS NULL) OR (payment_id IS NULL AND credit_item_id IS NOT NULL)",
            name="ck_alloc_one_source",
        ),
    )
    item_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("open_items.id"), nullable=False, index=True)
    payment_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("payments.id"), index=True)
    credit_item_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("open_items.id"))
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Set when the source payment is voided; reversed allocations no longer settle the item.
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Invoice(IdMixin, TenantMixin, Base):
    """VAT invoice record for operational tracking (not a tax filing system).

    direction=out: issued to a customer (销项, against AR items); direction=in: received from a supplier (进项, AP items).
    total_amount is tax-inclusive (价税合计) and signed: negative = red-letter invoice (红字发票) against return credits.
    """
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_no", name="uq_invoice_doc_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_invoice_idem"),
        CheckConstraint("direction IN ('out','in')", name="ck_invoice_direction"),
        CheckConstraint(
            "(direction = 'out' AND customer_id IS NOT NULL AND supplier_id IS NULL) OR "
            "(direction = 'in' AND supplier_id IS NOT NULL AND customer_id IS NULL)",
            name="ck_invoice_party",
        ),
        CheckConstraint("total_amount <> 0", name="ck_invoice_total_nonzero"),
        CheckConstraint("total_amount = amount + tax_amount", name="ck_invoice_tax_split"),
        Index("uq_invoice_number_valid", "tenant_id", "direction", "supplier_id", "invoice_no", unique=True,
              postgresql_where=text("voided_at IS NULL"), postgresql_nulls_not_distinct=True),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("customers.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"), index=True)
    invoice_type: Mapped[str] = mapped_column(String(20), nullable=False)
    invoice_no: Mapped[str] = mapped_column(String(40), nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Price, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # 价税合计
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # 不含税金额
    tax_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # 税额
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    void_reason: Mapped[str | None] = mapped_column(String(300))


class InvoiceLine(IdMixin, TenantMixin, Base):
    """Links an invoice to the AR/AP open item (shipment, receipt or return) it covers."""
    __tablename__ = "invoice_lines"
    __table_args__ = (CheckConstraint("amount <> 0", name="ck_invoice_line_nonzero"),)
    invoice_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("invoices.id"), nullable=False, index=True)
    item_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("open_items.id"), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # signed like the item


class OpeningBatch(IdMixin, TenantMixin, Base):
    """One import/entry of opening AR/AP balances (期初应收应付), e.g. migrated from the previous ERP."""
    __tablename__ = "opening_batches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_no", name="uq_opening_batch_doc_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_opening_batch_idem"),
        CheckConstraint("kind IN ('AR','AP')", name="ck_opening_batch_kind"),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(2), nullable=False)
    source: Mapped[str | None] = mapped_column(String(200))  # file name or "手工录入"
    line_count: Mapped[int] = mapped_column(nullable=False, default=0)
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class OpeningBalance(IdMixin, TenantMixin, Base):
    """A single opening document (original doc no. from the old system). Posts one open item (source_type='opening').

    amount > 0: party owes us (AR) / we owe party (AP). amount < 0: carried-over advance (预收/预付) as a credit.
    invoiced_amount: portion already invoiced before go-live (same sign as amount).
    Void = a reversing open item fully offset against the original (only while nothing else touched it).
    """
    __tablename__ = "opening_balances"
    __table_args__ = (
        CheckConstraint("kind IN ('AR','AP')", name="ck_opening_kind"),
        CheckConstraint(
            "(kind = 'AR' AND customer_id IS NOT NULL AND supplier_id IS NULL) OR "
            "(kind = 'AP' AND supplier_id IS NOT NULL AND customer_id IS NULL)", name="ck_opening_party"),
        CheckConstraint("amount <> 0", name="ck_opening_amount_nonzero"),
        CheckConstraint(
            "(amount > 0 AND invoiced_amount >= 0 AND invoiced_amount <= amount) OR "
            "(amount < 0 AND invoiced_amount <= 0 AND invoiced_amount >= amount)", name="ck_opening_invoiced_range"),
        Index("uq_opening_ref_valid", "tenant_id", "kind", "customer_id", "supplier_id", "ref_no", unique=True,
              postgresql_where=text("voided_at IS NULL"), postgresql_nulls_not_distinct=True),
    )
    batch_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("opening_batches.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(2), nullable=False)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("customers.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"), index=True)
    ref_no: Mapped[str] = mapped_column(String(40), nullable=False)
    biz_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    invoiced_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    remark: Mapped[str | None] = mapped_column(String(300))
    item_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("open_items.id"))
    reversal_item_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("open_items.id"))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    void_reason: Mapped[str | None] = mapped_column(String(300))
