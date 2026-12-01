from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

Code = Field(min_length=1, max_length=50)
Name = Field(min_length=1, max_length=200)
OptDec = Decimal | None


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    parent_id: int | None = None
    sort_order: int = 0


class ProductIn(BaseModel):
    code: str = Code
    name: str = Name
    alias: str | None = None
    cas_no: str | None = Field(default=None, max_length=30, pattern=r"^$|^\d{2,7}-\d{2}-\d$")
    category_id: int | None = None
    brand: str | None = None
    grade: str | None = None
    spec: str | None = None
    purity: str | None = None
    base_unit: str = Field(default="kg", min_length=1, max_length=20)
    package_unit: str | None = None
    package_size: OptDec = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    purchase_price: OptDec = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    sale_price: OptDec = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    tax_rate: Decimal = Field(default=Decimal("0.13"), ge=0, le=1)
    min_stock: OptDec = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    is_hazardous: bool = False
    shelf_life_days: int | None = Field(default=None, ge=0)
    remark: str | None = None
    is_active: bool = True


class CustomerIn(BaseModel):
    code: str = Code
    name: str = Name
    short_name: str | None = None
    contact_name: str | None = None
    phone: str | None = None
    address: str | None = None
    delivery_address: str | None = None
    tax_no: str | None = None
    invoice_title: str | None = None
    bank_name: str | None = None
    bank_account: str | None = None
    payment_terms_days: int = Field(default=30, ge=0, le=720)
    credit_limit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=2)
    salesperson_id: int | None = None
    remark: str | None = None
    is_active: bool = True


class SupplierIn(BaseModel):
    code: str = Code
    name: str = Name
    short_name: str | None = None
    contact_name: str | None = None
    phone: str | None = None
    address: str | None = None
    tax_no: str | None = None
    bank_name: str | None = None
    bank_account: str | None = None
    payment_terms_days: int = Field(default=30, ge=0, le=720)
    license_no: str | None = None
    license_expiry: date | None = None
    remark: str | None = None
    is_active: bool = True


class WarehouseIn(BaseModel):
    code: str = Code
    name: str = Field(min_length=1, max_length=100)
    address: str | None = None
    keeper: str | None = None
    is_active: bool = True


class FinanceAccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    account_type: str = Field(default="bank", pattern="^(bank|cash|other)$")
    bank_name: str | None = None
    account_no: str | None = None
    opening_balance: Decimal = Field(default=Decimal("0"), max_digits=18, decimal_places=2)
    is_active: bool = True


class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=100)
    role: str
    phone: str | None = None
    password: str | None = Field(default=None, min_length=6, max_length=100)
    is_active: bool = True


class LogisticsProviderIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    supplier_id: int | None = None
    contact_name: str | None = None
    phone: str | None = None
    hazmat_license_no: str | None = None
    license_expiry: date | None = None
    remark: str | None = None
    is_active: bool = True


class VehicleIn(BaseModel):
    provider_id: int | None = None
    plate_no: str = Field(min_length=1, max_length=20)
    vehicle_type: str | None = None
    is_hazmat: bool = False
    capacity_kg: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    permit_expiry: date | None = None
    remark: str | None = None
    is_active: bool = True


class DriverIn(BaseModel):
    provider_id: int | None = None
    name: str = Field(min_length=1, max_length=50)
    phone: str | None = None
    qualification_no: str | None = None
    qualification_expiry: date | None = None
    remark: str | None = None
    is_active: bool = True
