"""Pre-sales and agreements: customer inquiries, sales quotations, supplier quotations, contracts; file attachments."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (BigInteger, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IdMixin, Money, Price, Qty, TenantMixin, TimestampMixin


def _doc(name: str):
    return (UniqueConstraint("tenant_id", "doc_no", name=f"uq_{name}_doc_no"),
            UniqueConstraint("tenant_id", "idempotency_key", name=f"uq_{name}_idem"))


class _LineMixin(IdMixin, TenantMixin):
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    unit_factor: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("1"))
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)  # in `unit`
    unit_price: Mapped[Decimal] = mapped_column(Price, nullable=False, default=Decimal("0"))  # per `unit`, tax-incl.
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    remark: Mapped[str | None] = mapped_column(String(300))


class Inquiry(IdMixin, TenantMixin, TimestampMixin, Base):
    """客户询价: a customer (or prospect) asks for products; leads to a sales quotation."""
    __tablename__ = "inquiries"
    __table_args__ = _doc("inq") + (
        CheckConstraint("status IN ('open','quoted','won','lost','closed')", name="ck_inq_status"),)
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("customers.id"), index=True)
    prospect_name: Mapped[str | None] = mapped_column(String(200))  # not yet a customer
    contact: Mapped[str | None] = mapped_column(String(100))
    inquiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    required_date: Mapped[date | None] = mapped_column(Date)
    salesperson_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    source: Mapped[str | None] = mapped_column(String(50))  # 电话/微信/邮件/展会...
    lost_reason: Mapped[str | None] = mapped_column(String(300))
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    lines: Mapped[list["InquiryLine"]] = relationship(order_by="InquiryLine.line_no", cascade="all, delete-orphan")


class InquiryLine(_LineMixin, Base):
    """unit_price = customer's target price (optional)."""
    __tablename__ = "inquiry_lines"
    inquiry_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("inquiries.id"), nullable=False, index=True)


class Quotation(IdMixin, TenantMixin, TimestampMixin, Base):
    """销售报价单. Effective status 'expired' is derived when valid_until has passed (draft/sent only)."""
    __tablename__ = "quotations"
    __table_args__ = _doc("quo") + (
        CheckConstraint("status IN ('draft','sent','accepted','rejected','cancelled','converted')", name="ck_quo_status"),)
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    customer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("customers.id"), nullable=False, index=True)
    inquiry_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("inquiries.id"), index=True)
    salesperson_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), index=True)
    quote_date: Mapped[date] = mapped_column(Date, nullable=False)
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    delivery_terms: Mapped[str | None] = mapped_column(String(300))
    payment_terms: Mapped[str | None] = mapped_column(String(300))
    remark: Mapped[str | None] = mapped_column(Text)
    sales_order_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("sales_orders.id"))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    lines: Mapped[list["QuotationLine"]] = relationship(order_by="QuotationLine.line_no", cascade="all, delete-orphan")


class QuotationLine(_LineMixin, Base):
    __tablename__ = "quotation_lines"
    quotation_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("quotations.id"), nullable=False, index=True)
    ref_unit_cost: Mapped[Decimal] = mapped_column(Price, nullable=False, default=Decimal("0"))  # base unit


class SupplierQuote(IdMixin, TenantMixin, TimestampMixin, Base):
    """供应商报价: prices received from suppliers; used for price comparison and converted to purchase orders."""
    __tablename__ = "supplier_quotes"
    __table_args__ = _doc("squ") + (
        CheckConstraint("status IN ('valid','void','converted')", name="ck_squ_status"),)
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("suppliers.id"), nullable=False, index=True)
    quote_date: Mapped[date] = mapped_column(Date, nullable=False)
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    supplier_ref: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="valid")
    remark: Mapped[str | None] = mapped_column(Text)
    purchase_order_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("purchase_orders.id"))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    lines: Mapped[list["SupplierQuoteLine"]] = relationship(order_by="SupplierQuoteLine.line_no",
                                                           cascade="all, delete-orphan")


class SupplierQuoteLine(_LineMixin, Base):
    __tablename__ = "supplier_quote_lines"
    quote_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("supplier_quotes.id"), nullable=False, index=True)
    base_price: Mapped[Decimal] = mapped_column(Price, nullable=False, default=Decimal("0"))  # per base unit
    lead_days: Mapped[int | None] = mapped_column(Integer)
    min_qty: Mapped[Decimal | None] = mapped_column(Qty)


class Contract(IdMixin, TenantMixin, TimestampMixin, Base):
    """购销合同 (kind=sales: with a customer; kind=purchase: with a supplier). Orders may reference a contract."""
    __tablename__ = "contracts"
    __table_args__ = _doc("ctr") + (
        CheckConstraint("kind IN ('sales','purchase')", name="ck_ctr_kind"),
        CheckConstraint("status IN ('draft','active','completed','terminated')", name="ck_ctr_status"),
        CheckConstraint("(kind = 'sales' AND customer_id IS NOT NULL AND supplier_id IS NULL) OR "
                        "(kind = 'purchase' AND supplier_id IS NOT NULL AND customer_id IS NULL)", name="ck_ctr_party"),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    contract_no: Mapped[str | None] = mapped_column(String(60))  # number printed on the signed contract
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("customers.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"), index=True)
    sign_date: Mapped[date | None] = mapped_column(Date)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))  # 0 = framework
    payment_terms: Mapped[str | None] = mapped_column(String(300))
    delivery_terms: Mapped[str | None] = mapped_column(String(300))
    quality_terms: Mapped[str | None] = mapped_column(String(300))
    remark: Mapped[str | None] = mapped_column(Text)
    quotation_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("quotations.id"))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    lines: Mapped[list["ContractLine"]] = relationship(order_by="ContractLine.line_no", cascade="all, delete-orphan")


class ContractLine(_LineMixin, Base):
    __tablename__ = "contract_lines"
    contract_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("contracts.id"), nullable=False, index=True)


class Attachment(IdMixin, TenantMixin, Base):
    """File attached to a business record. Bytes live in the attachment store (local dir), never in the DB or git."""
    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attach_entity", "tenant_id", "entity_type", "entity_id"),)
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    category: Mapped[str | None] = mapped_column(String(30))  # e.g. contract_scan, pod, coa
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    remark: Mapped[str | None] = mapped_column(String(300))
    uploaded_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
