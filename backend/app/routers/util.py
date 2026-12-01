import io
from collections.abc import Callable

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from sqlalchemy import asc, desc, func, select
from sqlalchemy.exc import IntegrityError

from app.deps import Ctx


def paginate(ctx: Ctx, stmt, page: int, page_size: int, model=None, sort: str | None = None,
             order: str = "desc", default_sort=None):
    page, page_size = max(page, 1), min(max(page_size, 1), 500)
    total = ctx.db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one()
    if sort and model is not None and sort in model.__table__.columns:
        col = model.__table__.columns[sort]
        stmt = stmt.order_by(desc(col) if order == "desc" else asc(col), model.id)
    elif default_sort is not None:
        stmt = stmt.order_by(*default_sort)
    rows = ctx.db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return rows, total


def commit_or_conflict(ctx: Ctx, msg: str = "数据冲突：编码或名称已存在"):
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, msg)


def run_posting(ctx: Ctx, fn: Callable, find_existing: Callable | None):
    """Run a posting service in one transaction. On a concurrent duplicate (same idempotency key),
    the unique constraint fails; we roll back and return the already-posted document."""
    try:
        obj, created = fn()
        ctx.db.commit()
        return obj, created
    except IntegrityError:
        ctx.db.rollback()
        if find_existing and (existing := find_existing()):
            return existing, False
        raise HTTPException(409, "重复提交或数据冲突，请刷新后重试")


def xlsx_response(filename: str, headers: list[str], rows: list[list]) -> StreamingResponse:
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    for i, h in enumerate(headers, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(10, len(h) * 2 + 4)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    from urllib.parse import quote
    return StreamingResponse(
        buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
