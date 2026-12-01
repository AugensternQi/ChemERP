"""Serialization helpers. Decimals are emitted as strings to avoid float rounding in JSON."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import inspect


def ser(v):
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: ser(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [ser(x) for x in v]
    return v


def row(obj, exclude: set[str] | frozenset = frozenset(), **extra) -> dict:
    d = {c.key: getattr(obj, c.key) for c in inspect(obj).mapper.column_attrs if c.key not in exclude}
    d.pop("password_hash", None)
    d.pop("idempotency_key", None)
    d.update(extra)
    return ser(d)
