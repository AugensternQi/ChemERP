from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class DeliveryIn(BaseModel):
    provider_id: int | None = None
    vehicle_id: int | None = None
    driver_id: int | None = None
    tracking_no: str | None = Field(default=None, max_length=60)
    planned_date: date | None = None
    remark: str | None = None


class TrackIn(BaseModel):
    status: str = Field(pattern="^(in_transit|exception)$")
    location: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)


class SignedLineIn(BaseModel):
    shipment_line_id: int
    signed_qty: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    remark: str | None = Field(default=None, max_length=300)


class SignIn(BaseModel):
    signed_by: str = Field(min_length=1, max_length=50)
    delivered_at: datetime | None = None
    remark: str | None = Field(default=None, max_length=500)
    lines: list[SignedLineIn] = Field(default_factory=list)
