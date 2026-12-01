from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class DocLineIn(BaseModel):
    """qty and unit_price in `unit` (default: product base unit), tax-inclusive."""
    product_id: int
    unit: str | None = Field(default=None, max_length=20)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit_price: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    remark: str | None = Field(default=None, max_length=300)


class SupplierQuoteLineIn(DocLineIn):
    lead_days: int | None = Field(default=None, ge=0, le=3650)
    min_qty: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)


class InquiryIn(BaseModel):
    customer_id: int | None = None
    prospect_name: str | None = Field(default=None, max_length=200)
    contact: str | None = Field(default=None, max_length=100)
    inquiry_date: date | None = None
    required_date: date | None = None
    salesperson_id: int | None = None
    source: str | None = Field(default=None, max_length=50)
    remark: str | None = None
    lines: list[DocLineIn] = Field(min_length=1, max_length=200)


class QuotationIn(BaseModel):
    customer_id: int
    inquiry_id: int | None = None
    salesperson_id: int | None = None
    quote_date: date | None = None
    valid_until: date | None = None
    delivery_terms: str | None = Field(default=None, max_length=300)
    payment_terms: str | None = Field(default=None, max_length=300)
    remark: str | None = None
    lines: list[DocLineIn] = Field(min_length=1, max_length=200)


class SupplierQuoteIn(BaseModel):
    supplier_id: int
    quote_date: date | None = None
    valid_until: date | None = None
    supplier_ref: str | None = Field(default=None, max_length=60)
    remark: str | None = None
    lines: list[SupplierQuoteLineIn] = Field(min_length=1, max_length=200)


class ContractIn(BaseModel):
    kind: str = Field(pattern="^(sales|purchase)$")
    party_id: int
    title: str = Field(min_length=1, max_length=200)
    contract_no: str | None = Field(default=None, max_length=60)
    sign_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    total_amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    payment_terms: str | None = Field(default=None, max_length=300)
    delivery_terms: str | None = Field(default=None, max_length=300)
    quality_terms: str | None = Field(default=None, max_length=300)
    remark: str | None = None
    quotation_id: int | None = None
    lines: list[DocLineIn] = Field(default_factory=list, max_length=200)


class StatusIn(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


class ConvertIn(BaseModel):
    """Optional overrides when converting to an order; default = all lines at full quantity."""
    order_date: date | None = None
    delivery_date: date | None = None
    lines: list[int] | None = None  # source line ids to include
