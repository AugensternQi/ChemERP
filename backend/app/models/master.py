from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Date, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, Money, Price, Qty, TenantMixin, TimestampMixin


class ProductCategory(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "product_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("product_categories.id"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Product(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    alias: Mapped[str | None] = mapped_column(String(300))  # 别名/俗称, comma separated
    cas_no: Mapped[str | None] = mapped_column(String(30), index=True)
    category_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("product_categories.id"))
    brand: Mapped[str | None] = mapped_column(String(100))  # 品牌/厂家
    grade: Mapped[str | None] = mapped_column(String(50))  # 等级: 工业级/试剂级/电子级...
    spec: Mapped[str | None] = mapped_column(String(100))  # 规格型号
    purity: Mapped[str | None] = mapped_column(String(50))  # 含量/纯度, e.g. ≥99.5%
    base_unit: Mapped[str] = mapped_column(String(20), nullable=False, default="kg")
    package_unit: Mapped[str | None] = mapped_column(String(20))  # 桶/袋/吨包
    package_size: Mapped[Decimal | None] = mapped_column(Qty)  # base units per package
    purchase_price: Mapped[Decimal | None] = mapped_column(Price)  # reference, tax-inclusive
    sale_price: Mapped[Decimal | None] = mapped_column(Price)  # reference, tax-inclusive
    tax_rate: Mapped[Decimal] = mapped_column(Price, nullable=False, default=Decimal("0.13"))
    min_stock: Mapped[Decimal | None] = mapped_column(Qty)
    is_hazardous: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    shelf_life_days: Mapped[int | None] = mapped_column(Integer)
    remark: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Customer(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    short_name: Mapped[str | None] = mapped_column(String(100))
    contact_name: Mapped[str | None] = mapped_column(String(50))
    phone: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(String(300))
    delivery_address: Mapped[str | None] = mapped_column(String(300))
    tax_no: Mapped[str | None] = mapped_column(String(50))
    invoice_title: Mapped[str | None] = mapped_column(String(200))
    bank_name: Mapped[str | None] = mapped_column(String(100))
    bank_account: Mapped[str | None] = mapped_column(String(50))
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    credit_limit: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), nullable=False)
    salesperson_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    remark: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Supplier(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    short_name: Mapped[str | None] = mapped_column(String(100))
    contact_name: Mapped[str | None] = mapped_column(String(50))
    phone: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(String(300))
    tax_no: Mapped[str | None] = mapped_column(String(50))
    bank_name: Mapped[str | None] = mapped_column(String(100))
    bank_account: Mapped[str | None] = mapped_column(String(50))
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    license_no: Mapped[str | None] = mapped_column(String(100))  # 危化品经营许可证等
    license_expiry: Mapped[date | None] = mapped_column(Date)
    remark: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Warehouse(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "warehouses"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    address: Mapped[str | None] = mapped_column(String(300))
    keeper: Mapped[str | None] = mapped_column(String(50))
    # System warehouse for supplier direct shipments (goods pass through without physical storage)
    is_virtual: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class FinanceAccount(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "finance_accounts"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    account_type: Mapped[str] = mapped_column(String(20), nullable=False, default="bank")  # bank/cash
    bank_name: Mapped[str | None] = mapped_column(String(100))
    account_no: Mapped[str | None] = mapped_column(String(50))
    opening_balance: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ProductUnit(IdMixin, TenantMixin, Base):
    """Additional unit of measure for a product: 1 <unit> = factor × base unit (e.g. 1 吨 = 1000 kg)."""
    __tablename__ = "product_units"
    __table_args__ = (
        UniqueConstraint("product_id", "unit", name="uq_product_unit"),
        CheckConstraint("factor > 0", name="ck_product_unit_factor_pos"),
    )
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False, index=True)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    factor: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
