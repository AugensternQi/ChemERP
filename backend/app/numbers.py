"""Deterministic decimal helpers. Never use float for money or quantity."""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from app.config import settings

MONEY_Q = Decimal("0.01")
QTY_Q = Decimal("0.0001")
PRICE_Q = Decimal("0.0001")
ZERO = Decimal("0")


def D(v) -> Decimal:
    if v is None:
        return ZERO
    if isinstance(v, Decimal):
        return v
    if isinstance(v, float):
        raise TypeError("float is not allowed for business amounts")
    return Decimal(str(v))


def money(v) -> Decimal:
    return D(v).quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def qty(v) -> Decimal:
    return D(v).quantize(QTY_Q, rounding=ROUND_HALF_UP)


def price(v) -> Decimal:
    return D(v).quantize(PRICE_Q, rounding=ROUND_HALF_UP)


def line_amount(q, p) -> Decimal:
    return money(D(q) * D(p))


def biz_today() -> date:
    return datetime.now(ZoneInfo(settings.business_tz)).date()
