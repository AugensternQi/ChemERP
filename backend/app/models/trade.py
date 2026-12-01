"""Purchase and sales documents.

Orders are commitments (no stock/finance effect). Receipts, shipments and
returns are *posted* documents: immutable once created, they generate
inventory movements and AR/AP open items in the same DB transaction.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IdMixin, Money, Price, Qty, TenantMixin, TimestampMixin

ORDER_STATUSES = ("draft", "approved", "partial", "completed", "closed", "cancelled")


class _OrderMixin(IdMixin, TenantMixin, TimestampMixin):
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))


class _PostedDocMixin(IdMixin, TenantMixin):
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    biz_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _doc_constraints(name: str):
    return (
        UniqueConstraint("tenant_id", "doc_no", name=f"uq_{name}_doc_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name=f"uq_{name}_idem"),
    )


# ---------------------------------------------------------------- purchase
class PurchaseOrder(_OrderMixin, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = _doc_constraints("po")
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("suppliers.id"), nullable=False, index=True)
    expected_date: Mapped[date | None] = mapped_column(Date)
    # 以销定采: source sales order; direct_ship = supplier delivers straight to the customer (供应商直发)
    sales_order_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("sales_orders.id"), index=True)
    direct_ship: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    ship_to_address: Mapped[str | None] = mapped_column(String(300))
    contract_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("contracts.id"), index=True)
    supplier_quote_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("supplier_quotes.id"))
    lines: Mapped[list["PurchaseOrderLine"]] = relationship(
        back_populates="order", order_by="PurchaseOrderLine.line_no", cascade="all, delete-orphan"
    )


class PurchaseOrderLine(IdMixin, TenantMixin, Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_pol_qty_pos"),
        CheckConstraint("received_qty >= 0 AND returned_qty >= 0", name="ck_pol_nonneg"),
        CheckConstraint("returned_qty <= received_qty", name="ck_pol_ret_le_recv"),
    )
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    sales_order_line_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("sales_order_lines.id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Price, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))
    returned_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))
    remark: Mapped[str | None] = mapped_column(String(300))
    # Entry unit snapshot: qty/unit_price/received(shipped)_qty are in the product's BASE unit; unit_qty and
    # entry_price are what the user entered (e.g. 20 吨 @ ¥4200/吨). Amounts are valued as base_qty × entry_price / factor.
    unit: Mapped[str] = mapped_column(String(20), nullable=False, server_default="")
    unit_factor: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, server_default="1")
    unit_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, server_default="0")
    entry_price: Mapped[Decimal] = mapped_column(Price, nullable=False, server_default="0")
    settled_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"), server_default="0")
    order: Mapped[PurchaseOrder] = relationship(back_populates="lines")


class PurchaseReceipt(_PostedDocMixin, Base):
    __tablename__ = "purchase_receipts"
    __table_args__ = _doc_constraints("prc")
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("suppliers.id"), nullable=False, index=True)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    charge_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"), server_default="0")
    lines: Mapped[list["PurchaseReceiptLine"]] = relationship(order_by="PurchaseReceiptLine.id")


class PurchaseReceiptLine(IdMixin, TenantMixin, Base):
    __tablename__ = "purchase_receipt_lines"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_prl_qty_pos"),
        CheckConstraint("returned_qty >= 0 AND returned_qty <= qty", name="ck_prl_returned"),
        CheckConstraint("settle_qty > 0", name="ck_prl_settle_pos"),
    )
    receipt_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_receipts.id"), nullable=False, index=True)
    order_line_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_order_lines.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    # Actual quantity moved in/out of stock is `qty`; `settle_qty` is the quantity billed (e.g. customer-signed weight).
    settle_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, server_default="0")
    unit_price: Mapped[Decimal] = mapped_column(Price, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    # Allocated freight/handling (landed cost). Inventory value of the line = amount + charge_amount.
    charge_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"), server_default="0")
    returned_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))


class PurchaseReturn(_PostedDocMixin, Base):
    __tablename__ = "purchase_returns"
    __table_args__ = _doc_constraints("prt")
    receipt_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_receipts.id"), nullable=False, index=True)
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("suppliers.id"), nullable=False)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(300))
    lines: Mapped[list["PurchaseReturnLine"]] = relationship(order_by="PurchaseReturnLine.id")


class PurchaseReturnLine(IdMixin, TenantMixin, Base):
    __tablename__ = "purchase_return_lines"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_prtl_qty_pos"),)
    return_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_returns.id"), nullable=False, index=True)
    receipt_line_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_receipt_lines.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Price, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    cost_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)


# ---------------------------------------------------------------- sales
class SalesOrder(_OrderMixin, Base):
    __tablename__ = "sales_orders"
    __table_args__ = _doc_constraints("so")
    customer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("customers.id"), nullable=False, index=True)
    salesperson_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), index=True)
    delivery_date: Mapped[date | None] = mapped_column(Date)
    delivery_address: Mapped[str | None] = mapped_column(String(300))
    expected_cost: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    contract_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("contracts.id"), index=True)
    quotation_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("quotations.id"))
    lines: Mapped[list["SalesOrderLine"]] = relationship(
        back_populates="order", order_by="SalesOrderLine.line_no", cascade="all, delete-orphan"
    )


class SalesOrderLine(IdMixin, TenantMixin, Base):
    __tablename__ = "sales_order_lines"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_sol_qty_pos"),
        CheckConstraint("shipped_qty >= 0 AND returned_qty >= 0", name="ck_sol_nonneg"),
        CheckConstraint("returned_qty <= shipped_qty", name="ck_sol_ret_le_ship"),
    )
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_orders.id"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Price, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    ref_unit_cost: Mapped[Decimal] = mapped_column(Price, nullable=False, default=Decimal("0"))
    shipped_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))
    returned_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))
    remark: Mapped[str | None] = mapped_column(String(300))
    # Entry unit snapshot: qty/unit_price/received(shipped)_qty are in the product's BASE unit; unit_qty and
    # entry_price are what the user entered (e.g. 20 吨 @ ¥4200/吨). Amounts are valued as base_qty × entry_price / factor.
    unit: Mapped[str] = mapped_column(String(20), nullable=False, server_default="")
    unit_factor: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, server_default="1")
    unit_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, server_default="0")
    entry_price: Mapped[Decimal] = mapped_column(Price, nullable=False, server_default="0")
    settled_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"), server_default="0")
    order: Mapped[SalesOrder] = relationship(back_populates="lines")


class SalesShipment(_PostedDocMixin, Base):
    __tablename__ = "sales_shipments"
    __table_args__ = _doc_constraints("ssh")
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_orders.id"), nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("customers.id"), nullable=False, index=True)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    cost_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    # Outbound freight etc. paid by us: reduces order gross profit, does not touch inventory.
    charge_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"), server_default="0")
    # Freight etc. billed to the customer (separate AR items): freight income, not goods revenue.
    customer_charge_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"),
                                                            server_default="0")
    delivery_address: Mapped[str | None] = mapped_column(String(300))
    carrier: Mapped[str | None] = mapped_column(String(100))
    # set when posted by a supplier direct shipment (paired purchase receipt in the virtual warehouse)
    direct_receipt_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("purchase_receipts.id"))
    vehicle_no: Mapped[str | None] = mapped_column(String(30))
    driver: Mapped[str | None] = mapped_column(String(50))
    lines: Mapped[list["SalesShipmentLine"]] = relationship(order_by="SalesShipmentLine.id")


class SalesShipmentLine(IdMixin, TenantMixin, Base):
    __tablename__ = "sales_shipment_lines"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_sshl_qty_pos"),
        CheckConstraint("returned_qty >= 0 AND returned_qty <= qty", name="ck_sshl_returned"),
        CheckConstraint("settle_qty > 0", name="ck_sshl_settle_pos"),
    )
    shipment_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_shipments.id"), nullable=False, index=True)
    order_line_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_order_lines.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    # Actual quantity moved in/out of stock is `qty`; `settle_qty` is the quantity billed (e.g. customer-signed weight).
    settle_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, server_default="0")
    unit_price: Mapped[Decimal] = mapped_column(Price, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    cost_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    returned_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))


class SalesReturn(_PostedDocMixin, Base):
    __tablename__ = "sales_returns"
    __table_args__ = _doc_constraints("srt")
    shipment_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_shipments.id"), nullable=False, index=True)
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_orders.id"), nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("customers.id"), nullable=False)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    cost_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    reason: Mapped[str | None] = mapped_column(String(300))
    lines: Mapped[list["SalesReturnLine"]] = relationship(order_by="SalesReturnLine.id")


class SalesReturnLine(IdMixin, TenantMixin, Base):
    __tablename__ = "sales_return_lines"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_srtl_qty_pos"),)
    return_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_returns.id"), nullable=False, index=True)
    shipment_line_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sales_shipment_lines.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Price, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    cost_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)


CHARGE_TYPES = {"freight": "运费", "handling": "装卸费", "other": "其他费用"}


class DocCharge(IdMixin, TenantMixin, Base):
    """Additional cost on a posted receipt/shipment/cost adjustment (freight, handling).

    supplier_id set  -> payable to that supplier/carrier (AP open item).
    customer_id set  -> billed to the customer (AR open item, freight income); shipments / shipment adjustments only.
    """
    __tablename__ = "doc_charges"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_doc_charge_amount_pos"),
        CheckConstraint("doc_type IN ('purchase_receipt','sales_shipment','cost_adjustment')",
                        name="ck_doc_charge_doc_type"),
        CheckConstraint("allocate_by IN ('amount','qty','none')", name="ck_doc_charge_alloc"),
        CheckConstraint("(supplier_id IS NOT NULL AND customer_id IS NULL) OR "
                        "(supplier_id IS NULL AND customer_id IS NOT NULL)", name="ck_doc_charge_party"),
    )
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)
    doc_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    charge_type: Mapped[str] = mapped_column(String(20), nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"))
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("customers.id"))
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    allocate_by: Mapped[str] = mapped_column(String(10), nullable=False, default="amount")
    remark: Mapped[str | None] = mapped_column(String(300))
    item_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("open_items.id"))


class CostAdjustment(_PostedDocMixin, Base):
    """费用补录: freight/handling recorded after a receipt or shipment was posted (posted, immutable).

    On a receipt the payable charges are allocated to its lines; the share of goods still in stock revalues the
    batch (value-only inventory movement), the rest is recognised immediately as cost of goods sold (cogs_amount),
    attributed to a sales order when it can be traced (direct shipments). On a shipment, payable charges are
    outbound freight of the order and customer charges are freight income. See DECISIONS D-17.
    """
    __tablename__ = "cost_adjustments"
    __table_args__ = _doc_constraints("cadj") + (
        CheckConstraint("doc_type IN ('purchase_receipt','sales_shipment')", name="ck_cadj_doc_type"),
    )
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)
    doc_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    source_doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    purchase_order_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("purchase_orders.id"), index=True)
    sales_order_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("sales_orders.id"), index=True)
    # total_amount = payable charges; customer_amount = charges billed to the customer
    customer_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    inventory_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    cogs_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    lines: Mapped[list["CostAdjustmentLine"]] = relationship(order_by="CostAdjustmentLine.id")


class CostAdjustmentLine(IdMixin, TenantMixin, Base):
    """Allocation of a receipt cost adjustment to one receipt line: inventory_amount + cogs_amount = amount."""
    __tablename__ = "cost_adjustment_lines"
    __table_args__ = (
        CheckConstraint("amount = inventory_amount + cogs_amount", name="ck_cadjl_split"),
        CheckConstraint("inventory_amount >= 0 AND cogs_amount >= 0", name="ck_cadjl_nonneg"),
    )
    adjustment_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("cost_adjustments.id"), nullable=False, index=True)
    receipt_line_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("purchase_receipt_lines.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("warehouses.id"), nullable=False)
    batch_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    stock_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False, default=Decimal("0"))  # qty still in stock
    inventory_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    cogs_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    sales_order_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("sales_orders.id"))
