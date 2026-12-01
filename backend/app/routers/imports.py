import io
import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select

from app.deps import Ctx, get_ctx, idempotency_key, require
from app.models import ImportBatch, User
from app.routers.util import paginate
from app.serialize import row, ser
from app.services.common import BizError
from app.services.imports import SPECS, parse_sheet, run_import

router = APIRouter(prefix="/api/imports", tags=["imports"])

TYPE_LABELS = {k: s.label for k, s in SPECS.items()} | {"opening_ar": "期初应收", "opening_ap": "期初应付"}


def _spec(t: str):
    if t not in SPECS:
        raise HTTPException(404, "未知导入类型")
    return SPECS[t]


@router.get("/types")
def types(ctx: Ctx = Depends(get_ctx)):
    return {"items": [{"type": s.type, "label": s.label, "allowed": ctx.can(s.perm), "options": s.options_help,
                       "columns": [{"header": c.header, "required": c.required, "note": c.note} for c in s.columns]}
                      for s in SPECS.values()]}


@router.get("/{import_type}/template")
def template(import_type: str, ctx: Ctx = Depends(get_ctx)):
    from fastapi.responses import StreamingResponse
    from urllib.parse import quote
    spec = _spec(import_type)
    wb = Workbook()
    ws = wb.active
    ws.title = spec.label
    ws.append([c.header for c in spec.columns])
    for i, c in enumerate(spec.columns, start=1):
        cell = ws.cell(1, i)
        cell.font = Font(bold=True, color="B91C1C" if c.required else "1F2933")
        cell.fill = PatternFill("solid", fgColor="E6F4F1")
        if c.note:
            cell.comment = Comment(c.note, "ChemERP")
        ws.column_dimensions[cell.column_letter].width = max(12, len(c.header) * 2 + 4)
    for r in spec.sample:
        ws.append(r)
    notes = wb.create_sheet("填写说明")
    notes.append(["列", "必填", "说明"])
    for c in spec.columns:
        notes.append([c.header.rstrip("*"), "是" if c.required else "", c.note])
    notes.append([])
    notes.append(["说明", "", "带 * 的列必填；第一个工作表的示例行请删除或替换。全部行校验通过才会导入。"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(spec.label + '导入模板.xlsx')}"})


@router.post("/{import_type}")
async def do_import(import_type: str, file: UploadFile = File(...), dry_run: bool = Form(True),
                    options: str = Form("{}"), idem: str | None = Depends(idempotency_key), ctx: Ctx = Depends(get_ctx)):
    from openpyxl import load_workbook
    from sqlalchemy.exc import IntegrityError
    spec = _spec(import_type)
    if not ctx.can(spec.perm):
        raise HTTPException(403, f"无权限：{spec.perm}")
    try:
        opts = json.loads(options or "{}")
        assert isinstance(opts, dict)
    except Exception:
        raise HTTPException(400, "options 参数无效")
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "文件过大（最大 5MB）")
    try:
        all_rows = list(load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0].iter_rows(values_only=True))
    except Exception:
        raise HTTPException(400, "无法读取Excel文件（请使用 .xlsx 格式）")
    rows, row_map = parse_sheet(spec, all_rows)
    source = (file.filename or "")[:200]
    opts["_source"] = source
    try:
        res = run_import(ctx, spec, rows, opts, dry_run, source, idem)
        if dry_run or not res["ok"]:
            ctx.db.rollback()
        else:
            ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "导入时数据发生冲突（可能有人同时导入或修改），未写入任何数据，请重新校验")
    except BizError:
        ctx.db.rollback()
        raise
    out = {"ok": res["ok"], "dry_run": dry_run, "summary": ser(res.get("summary", {})),
           "errors": [{**e, "row": row_map[e["row"] - 1]} for e in res.get("errors", [])]}
    if "preview" in res:
        out["preview"] = ser(res["preview"])
    if res.get("batch") is not None:
        out["batch"] = row(res["batch"], type_label=TYPE_LABELS.get(res["batch"].import_type))
        out["duplicate"] = res.get("duplicate", False)
    return out


@router.get("")
def history(import_type: str | None = None, page: int = 1, page_size: int = 20, ctx: Ctx = Depends(get_ctx)):
    if not (ctx.can("audit:view") or ctx.can("finance:read") or ctx.can("master:read")):
        raise HTTPException(403, "无权限")
    stmt = (select(ImportBatch, User.display_name).outerjoin(User, User.id == ImportBatch.created_by)
            .where(ImportBatch.tenant_id == ctx.tenant_id))
    if import_type:
        stmt = stmt.where(ImportBatch.import_type == import_type)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[ImportBatch.id.desc()])
    return {"items": [row(b, created_by_name=u, type_label=TYPE_LABELS.get(b.import_type, b.import_type))
                      for b, u in rows], "total": total, "types": TYPE_LABELS}
