from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class OrderLineIn(BaseModel):
    """qty and unit_price are in `unit` (default: the product's base unit), e.g. 20 吨 @ 4200 元/吨."""
    product_id: int
    unit: str | None = Field(default=None, max_length=20)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    remark: str | None = None


class PurchaseOrderIn(BaseModel):
    supplier_id: int
    contract_id: int | None = None
    order_date: date | None = None
    expected_date: date | None = None
    remark: str | None = None
    lines: list[OrderLineIn] = Field(min_length=1)


class SalesOrderIn(BaseModel):
    customer_id: int
    contract_id: int | None = None
    salesperson_id: int | None = None
    order_date: date | None = None
    delivery_date: date | None = None
    delivery_address: str | None = None
    remark: str | None = None
    lines: list[OrderLineIn] = Field(min_length=1)


class FulfilLineIn(BaseModel):
    """Quantities in the product BASE unit. qty = physically received/shipped (stock);
    settle_qty = quantity billed (defaults to qty), e.g. customer-signed or supplier-invoiced weight."""
    order_line_id: int
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    settle_qty: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    batch_no: str | None = Field(default=None, max_length=60)
    mfg_date: date | None = None      # receipts: production date of the batch
    expiry_date: date | None = None   # receipts: expiry (default: mfg_date + product shelf life)


class ChargeIn(BaseModel):
    """Freight/handling on a receipt (allocated into inventory cost) or a shipment (reduces order profit).
    supplier_id = who bills it (carrier). Receipts default to the goods supplier."""
    charge_type: str = Field(default="freight", pattern="^(freight|handling|other)$")
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    supplier_id: int | None = None
    allocate_by: str = Field(default="amount", pattern="^(amount|qty)$")
    remark: str | None = Field(default=None, max_length=300)


class CustomerChargeIn(BaseModel):
    """Freight etc. billed to the customer on a shipment (AR item, freight income)."""
    charge_type: str = Field(default="freight", pattern="^(freight|handling|other)$")
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    remark: str | None = Field(default=None, max_length=300)


class ReceiptIn(BaseModel):
    warehouse_id: int
    biz_date: date | None = None
    remark: str | None = None
    lines: list[FulfilLineIn] = Field(min_length=1)
    charges: list[ChargeIn] = Field(default_factory=list, max_length=20)


class ShipmentIn(ReceiptIn):
    customer_charges: list[CustomerChargeIn] = Field(default_factory=list, max_length=20)
    delivery_address: str | None = None
    carrier: str | None = None
    vehicle_no: str | None = None
    driver: str | None = None


class ReturnLineIn(BaseModel):
    source_line_id: int  # receipt line id (purchase) / shipment line id (sales)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class ReturnIn(BaseModel):
    biz_date: date | None = None
    reason: str | None = None
    lines: list[ReturnLineIn] = Field(min_length=1)


class PaymentIn(BaseModel):
    party_id: int
    account_id: int
    biz_date: date | None = None
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    method: str | None = None
    reference: str | None = None
    remark: str | None = None
    auto_allocate: bool = True
    allocations: list["AllocationIn"] | None = None


class AllocationIn(BaseModel):
    item_id: int
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)


class AllocateIn(BaseModel):
    allocations: list[AllocationIn] | None = None  # None -> automatic


class AdjustmentLineIn(BaseModel):
    product_id: int
    batch_no: str = Field(default="", max_length=60)
    qty: Decimal = Field(max_digits=18, decimal_places=4)  # signed
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)  # total value (inbound only)


class AdjustmentIn(BaseModel):
    warehouse_id: int
    biz_date: date | None = None
    reason: str = Field(default="other", pattern="^(opening|count|damage|other)$")
    remark: str | None = None
    lines: list[AdjustmentLineIn] = Field(min_length=1)


class LinkedPOLineIn(BaseModel):
    sales_order_line_id: int
    unit: str | None = Field(default=None, max_length=20)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)


class LinkedPOIn(BaseModel):
    supplier_id: int
    direct_ship: bool = False
    expected_date: date | None = None
    remark: str | None = None
    lines: list[LinkedPOLineIn] = Field(min_length=1)


class DirectShipLineIn(BaseModel):
    """Base-unit quantities. qty = quantity delivered to the customer; settle_qty = supplier-billed quantity;
    sales_settle_qty = customer-billed quantity (both default to qty)."""
    order_line_id: int  # purchase order line
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    settle_qty: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    sales_settle_qty: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    batch_no: str | None = Field(default=None, max_length=60)


class DirectShipIn(BaseModel):
    biz_date: date | None = None
    remark: str | None = None
    carrier: str | None = None
    vehicle_no: str | None = None
    driver: str | None = None
    lines: list[DirectShipLineIn] = Field(min_length=1)
    charges: list[ChargeIn] = Field(default_factory=list, max_length=20)
    customer_charges: list[CustomerChargeIn] = Field(default_factory=list, max_length=20)


class CostAdjustIn(BaseModel):
    """费用补录 on a posted purchase receipt or sales shipment."""
    doc_type: str = Field(pattern="^(purchase_receipt|sales_shipment)$")
    doc_id: int
    biz_date: date | None = None
    remark: str | None = Field(default=None, max_length=500)
    charges: list[ChargeIn] = Field(default_factory=list, max_length=20)
    customer_charges: list[CustomerChargeIn] = Field(default_factory=list, max_length=20)
