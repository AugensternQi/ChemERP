"""Operational AR/AP using open items + allocations (not a general ledger)."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, Money, TenantMixin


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
