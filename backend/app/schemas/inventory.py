from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class TransferLineIn(BaseModel):
    product_id: int
    batch_no: str | None = Field(default=None, max_length=60)  # None = FIFO across batches
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class TransferIn(BaseModel):
    from_warehouse_id: int
    to_warehouse_id: int
    biz_date: date | None = None
    remark: str | None = None
    lines: list[TransferLineIn] = Field(min_length=1, max_length=500)


class CountIn(BaseModel):
    warehouse_id: int
    count_date: date | None = None
    product_ids: list[int] | None = None
    category_id: int | None = None
    remark: str | None = None


class CountLineIn(BaseModel):
    product_id: int
    batch_no: str | None = Field(default="", max_length=60)
    counted_qty: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    remark: str | None = Field(default=None, max_length=300)


class CountUpdateIn(BaseModel):
    remark: str | None = None
    lines: list[CountLineIn] = Field(default_factory=list, max_length=5000)


class ReservationIn(BaseModel):
    sales_order_line_id: int
    warehouse_id: int
    batch_no: str = Field(default="", max_length=60)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    remark: str | None = Field(default=None, max_length=300)


class ReleaseIn(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


class HoldIn(BaseModel):
    hold: bool
    reason: str | None = Field(default=None, max_length=300)


class BatchUpdateIn(BaseModel):
    mfg_date: date | None = None
    expiry_date: date | None = None
    remark: str | None = None
