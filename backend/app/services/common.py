from typing import TypeVar

from fastapi import HTTPException
from sqlalchemy import select, text

from app.deps import Ctx
from app.models import AuditLog
from app.numbers import biz_today

T = TypeVar("T")


class BizError(HTTPException):
    """Business rule violation -> HTTP 400/409 with a Chinese message."""

    def __init__(self, msg: str, code: int = 400):
        super().__init__(status_code=code, detail=msg)


def get_owned(ctx: Ctx, model: type[T], obj_id: int | None, label: str = "记录", lock: bool = False) -> T:
    """Fetch an entity by id, enforcing tenant isolation. Cross-tenant ids behave as not found."""
    if obj_id is None:
        raise BizError(f"{label}不能为空")
    stmt = select(model).where(model.id == obj_id, model.tenant_id == ctx.tenant_id)
    if lock:
        stmt = stmt.with_for_update()
    obj = ctx.db.execute(stmt).scalar_one_or_none()
    if obj is None:
        raise BizError(f"{label}不存在", 404)
    return obj


def next_doc_no(ctx: Ctx, prefix: str, on_date=None) -> str:
    """Atomic per-tenant, per-day sequence: e.g. SO20261130-0001."""
    period = (on_date or biz_today()).strftime("%Y%m%d")
    val = ctx.db.execute(
        text(
            "INSERT INTO doc_sequences (tenant_id, prefix, period, last_value) VALUES (:t, :p, :d, 1) "
            "ON CONFLICT (tenant_id, prefix, period) DO UPDATE SET last_value = doc_sequences.last_value + 1 "
            "RETURNING last_value"
        ),
        {"t": ctx.tenant_id, "p": prefix, "d": period},
    ).scalar_one()
    return f"{prefix}{period}-{val:04d}"


def audit(ctx: Ctx, action: str, entity_type: str, entity_id: int | None, summary: str,
          doc_no: str | None = None, detail: dict | None = None) -> None:
    ctx.db.add(AuditLog(
        tenant_id=ctx.tenant_id, user_id=ctx.user.id, user_name=ctx.user.display_name, action=action,
        entity_type=entity_type, entity_id=entity_id, doc_no=doc_no, summary=summary, detail=detail,
    ))


def find_by_idem(ctx: Ctx, model, key: str | None):
    if not key:
        return None
    return ctx.db.execute(
        select(model).where(model.tenant_id == ctx.tenant_id, model.idempotency_key == key)
    ).scalar_one_or_none()
