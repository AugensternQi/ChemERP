"""Attachment store: files on local disk under settings.attachment_dir/<tenant>/<yyyy>/<uuid>, metadata in the DB.
Access is checked against the owning record (tenant + read/write permission of that record type). See D-21."""
import hashlib
import mimetypes
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

from app.config import settings
from app.deps import Ctx
from app.models import (Attachment, Contract, Customer, Delivery, Inquiry, Product, PurchaseOrder, PurchaseReceipt,
                        QualityComplaint, QualityDocument, Qualification, Quotation, SalesOrder, SalesShipment, Supplier,
                        SupplierQuote)
from app.services.common import BizError, audit, get_owned

ALLOWED_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".xlsx", ".xls", ".docx", ".doc", ".txt", ".csv"}

# entity_type -> (model, read permission, write permission). Quality/logistics types register themselves later.
ENTITIES: dict[str, tuple] = {
    "customer": (Customer, "master:read", "customer:write"),
    "supplier": (Supplier, "master:read", "supplier:write"),
    "product": (Product, "master:read", "product:write"),
    "sales_order": (SalesOrder, "sales:read", "sales:write"),
    "purchase_order": (PurchaseOrder, "purchase:read", "purchase:write"),
    "sales_shipment": (SalesShipment, "sales:read", "sales:ship"),
    "purchase_receipt": (PurchaseReceipt, "purchase:read", "purchase:receive"),
    "inquiry": (Inquiry, "sales:read", "sales:write"),
    "quotation": (Quotation, "sales:read", "sales:write"),
    "supplier_quote": (SupplierQuote, "purchase:read", "purchase:write"),
    "contract": (Contract, None, None),  # depends on contract kind
    "delivery": (Delivery, "sales:read", "sales:ship"),
    "quality_document": (QualityDocument, "quality:read", "quality:write"),
    "qualification": (Qualification, "quality:read", "quality:write"),
    "complaint": (QualityComplaint, "quality:read", "quality:write"),
}


def register(entity_type: str, model, read_perm: str, write_perm: str):
    ENTITIES[entity_type] = (model, read_perm, write_perm)


def root() -> Path:
    """Relative paths are resolved against the backend directory (independent of the server's working dir)."""
    p = Path(settings.attachment_dir)
    if not p.is_absolute():
        p = Path(__file__).resolve().parents[2] / p
    return p.resolve()


def check_entity(ctx: Ctx, entity_type: str, entity_id: int, write: bool):
    if entity_type not in ENTITIES:
        raise BizError("不支持的附件对象")
    model, rp, wp = ENTITIES[entity_type]
    obj = get_owned(ctx, model, entity_id, "记录")
    if model is Contract:
        rp, wp = ("sales:read", "sales:write") if obj.kind == "sales" else ("purchase:read", "purchase:write")
        if obj.kind == "sales" and not ctx.can("sales:price"):
            raise HTTPException(403, "无权限：sales:price")
    perm = wp if write else rp
    if not ctx.can(perm):
        raise HTTPException(403, f"无权限：{perm}")
    # record-level visibility for sales-side documents
    if model in (SalesOrder,):
        from app.services.sales import get_visible_order
        get_visible_order(ctx, obj.id)
    if model is Delivery:
        from app.services.sales import get_visible_order
        get_visible_order(ctx, ctx.db.get(SalesShipment, obj.shipment_id).order_id)
    if model in (SalesShipment,):
        from app.services.sales import get_visible_order
        get_visible_order(ctx, obj.order_id)
    if model in (Inquiry, Quotation):
        from app.services.commercial import get_visible
        get_visible(ctx, model, obj.id, "记录")
    return obj


def save(ctx: Ctx, entity_type: str, entity_id: int, file_name: str, data: bytes, category: str | None,
         remark: str | None) -> Attachment:
    check_entity(ctx, entity_type, entity_id, write=True)
    name = os.path.basename((file_name or "").replace("\\", "/")).strip() or "file"
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXT:
        raise BizError(f"不支持的文件类型 {ext or '(无扩展名)'}，允许：{', '.join(sorted(ALLOWED_EXT))}")
    if not data:
        raise BizError("文件为空")
    if len(data) > settings.attachment_max_mb * 1024 * 1024:
        raise BizError(f"文件超过 {settings.attachment_max_mb}MB")
    key = f"{ctx.tenant_id}/{datetime.now(timezone.utc):%Y%m}/{uuid.uuid4().hex}{ext}"
    path = root() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    a = Attachment(tenant_id=ctx.tenant_id, entity_type=entity_type, entity_id=entity_id, category=category,
                   file_name=name[:255], content_type=mimetypes.guess_type(name)[0] or "application/octet-stream",
                   size=len(data), sha256=hashlib.sha256(data).hexdigest(), storage_key=key, remark=remark,
                   uploaded_by=ctx.user.id)
    ctx.db.add(a)
    ctx.db.flush()
    audit(ctx, "upload", entity_type, entity_id, f"上传附件 {a.file_name}（{a.size // 1024 + 1} KB）",
          detail={"attachment_id": a.id, "sha256": a.sha256})
    return a


def open_file(ctx: Ctx, att_id: int) -> tuple[Attachment, Path]:
    a = get_owned(ctx, Attachment, att_id, "附件")
    if a.deleted_at is not None:
        raise BizError("附件已删除", 404)
    check_entity(ctx, a.entity_type, a.entity_id, write=False)
    path = (root() / a.storage_key).resolve()
    if root() not in path.parents or not path.is_file():
        raise BizError("附件文件不存在", 404)
    return a, path


def delete(ctx: Ctx, att_id: int) -> Attachment:
    """Soft delete: the file is kept for audit; it no longer lists or downloads."""
    a = get_owned(ctx, Attachment, att_id, "附件", lock=True)
    if a.deleted_at is not None:
        raise BizError("附件已删除", 409)
    check_entity(ctx, a.entity_type, a.entity_id, write=True)
    if a.uploaded_by != ctx.user.id and not ctx.can("audit:view"):
        raise HTTPException(403, "只能删除自己上传的附件")
    a.deleted_at, a.deleted_by = datetime.now(timezone.utc), ctx.user.id
    audit(ctx, "delete", a.entity_type, a.entity_id, f"删除附件 {a.file_name}", detail={"attachment_id": a.id})
    return a
