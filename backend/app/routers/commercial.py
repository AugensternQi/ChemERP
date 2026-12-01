"""Inquiries, quotations, supplier quotations, contracts and attachments."""
from datetime import date
from urllib.parse import quote as urlquote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select

from app.deps import Ctx, get_ctx, idempotency_key, require
from app.models import (Attachment, Contract, Customer, Inquiry, Product, PurchaseOrder, Quotation, SalesOrder,
                        Supplier, SupplierQuote, User)
from app.numbers import biz_today
from app.routers.util import paginate, run_posting
from app.schemas.commercial import (ContractIn, ConvertIn, InquiryIn, QuotationIn, StatusIn, SupplierQuoteIn)
from app.serialize import row, ser
from app.services import attachments as att
from app.services import commercial as cm
from app.services.common import find_by_idem, get_owned

router = APIRouter(prefix="/api", tags=["commercial"])
PRICE = {"unit_price", "amount", "total_amount", "ref_unit_cost"}


def _names(ctx, model, ids):
    ids = {i for i in ids if i}
    if not ids:
        return {}
    col = model.display_name if model is User else model.name
    return dict(ctx.db.execute(select(model.id, col).where(model.id.in_(ids), model.tenant_id == ctx.tenant_id)).all())


def _lines(ctx: Ctx, lines, excl=frozenset()):
    prods = {p.id: p for p in ctx.db.execute(select(Product).where(Product.id.in_({l.product_id for l in lines} or {0}))).scalars()}
    return [row(l, exclude=excl, product_code=prods[l.product_id].code, product_name=prods[l.product_id].name,
                spec=prods[l.product_id].spec, grade=prods[l.product_id].grade, cas_no=prods[l.product_id].cas_no,
                base_unit=prods[l.product_id].base_unit) for l in lines]


def _created(resp: Response, created: bool):
    resp.status_code = 201 if created else 200


def _sales_excl(ctx):
    ex = set() if ctx.can("sales:price") else set(PRICE)
    if not ctx.can("cost:view"):
        ex.add("ref_unit_cost")
    return frozenset(ex)


# ================================================================== inquiries
def _inq_out(ctx: Ctx, inq: Inquiry, lines=True) -> dict:
    cust = ctx.db.get(Customer, inq.customer_id) if inq.customer_id else None
    sp = _names(ctx, User, [inq.salesperson_id])
    quotes = [row(q, exclude=_sales_excl(ctx), effective_status=cm.effective_status(q)) for q in ctx.db.execute(
        select(Quotation).where(Quotation.inquiry_id == inq.id).order_by(Quotation.id)).scalars()] if lines else None
    return row(inq, customer_name=cust.name if cust else inq.prospect_name, salesperson_name=sp.get(inq.salesperson_id),
               **({"lines": _lines(ctx, inq.lines, _sales_excl(ctx)), "quotations": quotes} if lines else {}))


@router.get("/inquiries")
def list_inquiries(q: str | None = None, status: str | None = None, page: int = 1, page_size: int = 20,
                   ctx: Ctx = Depends(require("sales:read"))):
    stmt = cm.visible_stmt(ctx, Inquiry, select(Inquiry).outerjoin(Customer, Customer.id == Inquiry.customer_id)
                           .where(Inquiry.tenant_id == ctx.tenant_id))
    if q:
        stmt = stmt.where(or_(Inquiry.doc_no.ilike(f"%{q}%"), Customer.name.ilike(f"%{q}%"),
                              Inquiry.prospect_name.ilike(f"%{q}%")))
    if status:
        stmt = stmt.where(Inquiry.status.in_(status.split(",")))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[Inquiry.id.desc()])
    return {"items": [_inq_out(ctx, i, lines=False) for (i,) in rows], "total": total}


@router.get("/inquiries/{iid}")
def get_inquiry(iid: int, ctx: Ctx = Depends(require("sales:read"))):
    return _inq_out(ctx, cm.get_visible(ctx, Inquiry, iid, "询价单"))


@router.post("/inquiries")
def create_inquiry(data: InquiryIn, resp: Response, idem: str | None = Depends(idempotency_key),
                   ctx: Ctx = Depends(require("sales:write"))):
    inq, created = run_posting(ctx, lambda: cm.create_inquiry(ctx, data, idem), lambda: find_by_idem(ctx, Inquiry, idem))
    _created(resp, created)
    return _inq_out(ctx, inq)


@router.put("/inquiries/{iid}")
def update_inquiry(iid: int, data: InquiryIn, ctx: Ctx = Depends(require("sales:write"))):
    inq, _ = run_posting(ctx, lambda: (cm.update_inquiry(ctx, iid, data), True), None)
    return _inq_out(ctx, inq)


@router.post("/inquiries/{iid}/{action}")
def inquiry_action(iid: int, action: str, data: StatusIn | None = None, ctx: Ctx = Depends(require("sales:write"))):
    if action not in ("lost", "close", "reopen"):
        raise HTTPException(404, "未知操作")
    inq, _ = run_posting(ctx, lambda: (cm.inquiry_status(ctx, iid, action, data.reason if data else None), True), None)
    return _inq_out(ctx, inq)


# ================================================================== sales quotations
def _quo_out(ctx: Ctx, qt: Quotation, lines=True) -> dict:
    ex = _sales_excl(ctx)
    cust = ctx.db.get(Customer, qt.customer_id)
    users = _names(ctx, User, [qt.salesperson_id, qt.created_by])
    extra = dict(customer_name=cust.name, salesperson_name=users.get(qt.salesperson_id),
                 created_by_name=users.get(qt.created_by), effective_status=cm.effective_status(qt),
                 days_left=(qt.valid_until - biz_today()).days)
    if lines:
        so = ctx.db.get(SalesOrder, qt.sales_order_id) if qt.sales_order_id else None
        inq = ctx.db.get(Inquiry, qt.inquiry_id) if qt.inquiry_id else None
        extra.update(lines=_lines(ctx, qt.lines, ex), sales_order_doc_no=so.doc_no if so else None,
                     inquiry_doc_no=inq.doc_no if inq else None, customer=row(cust, exclude={"credit_limit", "bank_account"}))
    return row(qt, exclude=ex, **extra)


@router.get("/quotations")
def list_quotations(q: str | None = None, status: str | None = None, customer_id: int | None = None, page: int = 1,
                    page_size: int = 20, ctx: Ctx = Depends(require("sales:read", "sales:price"))):
    stmt = cm.visible_stmt(ctx, Quotation, select(Quotation).join(Customer, Customer.id == Quotation.customer_id)
                           .where(Quotation.tenant_id == ctx.tenant_id))
    if q:
        stmt = stmt.where(or_(Quotation.doc_no.ilike(f"%{q}%"), Customer.name.ilike(f"%{q}%")))
    if customer_id:
        stmt = stmt.where(Quotation.customer_id == customer_id)
    if status == "expired":
        stmt = stmt.where(Quotation.status.in_(("draft", "sent")), Quotation.valid_until < biz_today())
    elif status:
        stmt = stmt.where(Quotation.status.in_(status.split(",")))
        if set(status.split(",")) & {"draft", "sent"}:
            stmt = stmt.where(Quotation.valid_until >= biz_today())
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[Quotation.id.desc()])
    return {"items": [_quo_out(ctx, x, lines=False) for (x,) in rows], "total": total}


@router.get("/quotations/{qid}")
def get_quotation(qid: int, ctx: Ctx = Depends(require("sales:read", "sales:price"))):
    return _quo_out(ctx, cm.get_visible(ctx, Quotation, qid, "报价单"))


@router.post("/quotations")
def create_quotation(data: QuotationIn, resp: Response, idem: str | None = Depends(idempotency_key),
                     ctx: Ctx = Depends(require("sales:write", "sales:price"))):
    qt, created = run_posting(ctx, lambda: cm.create_quotation(ctx, data, idem), lambda: find_by_idem(ctx, Quotation, idem))
    _created(resp, created)
    return _quo_out(ctx, qt)


@router.put("/quotations/{qid}")
def update_quotation(qid: int, data: QuotationIn, ctx: Ctx = Depends(require("sales:write", "sales:price"))):
    qt, _ = run_posting(ctx, lambda: (cm.update_quotation(ctx, qid, data), True), None)
    return _quo_out(ctx, qt)


@router.post("/quotations/{qid}/convert")
def convert_quotation(qid: int, resp: Response, data: ConvertIn | None = None,
                      idem: str | None = Depends(idempotency_key), ctx: Ctx = Depends(require("sales:write", "sales:price"))):
    so, created = run_posting(ctx, lambda: cm.convert_quotation(ctx, qid, data or ConvertIn(), idem),
                              lambda: find_by_idem(ctx, SalesOrder, idem))
    _created(resp, created)
    return {"id": so.id, "doc_no": so.doc_no}


@router.post("/quotations/{qid}/{action}")
def quotation_action(qid: int, action: str, data: StatusIn | None = None,
                     ctx: Ctx = Depends(require("sales:write", "sales:price"))):
    if action not in ("send", "accept", "reject", "cancel"):
        raise HTTPException(404, "未知操作")
    qt, _ = run_posting(ctx, lambda: (cm.quotation_action(ctx, qid, action, data.reason if data else None), True), None)
    return _quo_out(ctx, qt)


# ================================================================== supplier quotations
def _sq_out(ctx: Ctx, sq: SupplierQuote, lines=True) -> dict:
    sup = ctx.db.get(Supplier, sq.supplier_id)
    extra = dict(supplier_name=sup.name, effective_status=cm.supplier_quote_status(sq),
                 days_left=(sq.valid_until - biz_today()).days)
    if lines:
        po = ctx.db.get(PurchaseOrder, sq.purchase_order_id) if sq.purchase_order_id else None
        extra.update(lines=_lines(ctx, sq.lines), purchase_order_doc_no=po.doc_no if po else None)
    return row(sq, **extra)


@router.get("/supplier-quotes")
def list_supplier_quotes(q: str | None = None, product_id: int | None = None, status: str | None = None,
                         page: int = 1, page_size: int = 20, ctx: Ctx = Depends(require("purchase:read", "cost:view"))):
    from app.models import SupplierQuoteLine
    stmt = (select(SupplierQuote).join(Supplier, Supplier.id == SupplierQuote.supplier_id)
            .where(SupplierQuote.tenant_id == ctx.tenant_id))
    if q:
        stmt = stmt.where(or_(SupplierQuote.doc_no.ilike(f"%{q}%"), Supplier.name.ilike(f"%{q}%")))
    if product_id:
        stmt = stmt.where(SupplierQuote.id.in_(select(SupplierQuoteLine.quote_id).where(SupplierQuoteLine.product_id == product_id)))
    if status == "valid":
        stmt = stmt.where(SupplierQuote.status == "valid", SupplierQuote.valid_until >= biz_today())
    elif status == "expired":
        stmt = stmt.where(SupplierQuote.status == "valid", SupplierQuote.valid_until < biz_today())
    elif status:
        stmt = stmt.where(SupplierQuote.status == status)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[SupplierQuote.id.desc()])
    return {"items": [_sq_out(ctx, x) for (x,) in rows], "total": total}


@router.get("/supplier-quotes/{sid}")
def get_supplier_quote(sid: int, ctx: Ctx = Depends(require("purchase:read", "cost:view"))):
    return _sq_out(ctx, get_owned(ctx, SupplierQuote, sid, "供应商报价"))


@router.post("/supplier-quotes")
def create_supplier_quote(data: SupplierQuoteIn, resp: Response, idem: str | None = Depends(idempotency_key),
                          ctx: Ctx = Depends(require("purchase:write", "cost:view"))):
    sq, created = run_posting(ctx, lambda: cm.create_supplier_quote(ctx, data, idem),
                              lambda: find_by_idem(ctx, SupplierQuote, idem))
    _created(resp, created)
    return _sq_out(ctx, sq)


@router.put("/supplier-quotes/{sid}")
def update_supplier_quote(sid: int, data: SupplierQuoteIn, ctx: Ctx = Depends(require("purchase:write", "cost:view"))):
    sq, _ = run_posting(ctx, lambda: (cm.update_supplier_quote(ctx, sid, data), True), None)
    return _sq_out(ctx, sq)


@router.post("/supplier-quotes/{sid}/void")
def void_supplier_quote(sid: int, data: StatusIn | None = None, ctx: Ctx = Depends(require("purchase:write"))):
    sq, _ = run_posting(ctx, lambda: (cm.void_supplier_quote(ctx, sid, data.reason if data else None), True), None)
    return _sq_out(ctx, sq)


@router.post("/supplier-quotes/{sid}/convert")
def convert_supplier_quote(sid: int, resp: Response, data: ConvertIn | None = None,
                           idem: str | None = Depends(idempotency_key), ctx: Ctx = Depends(require("purchase:write"))):
    po, created = run_posting(ctx, lambda: cm.convert_supplier_quote(ctx, sid, data or ConvertIn(), idem),
                              lambda: find_by_idem(ctx, PurchaseOrder, idem))
    _created(resp, created)
    return {"id": po.id, "doc_no": po.doc_no}


# ================================================================== contracts
def _contract_perm(ctx: Ctx, kind: str, write: bool):
    need = ("sales:write" if write else "sales:read", "sales:price") if kind == "sales" else \
        ("purchase:write" if write else "purchase:read",)
    missing = [p for p in need if not ctx.can(p)]
    if missing:
        raise HTTPException(403, f"无权限：{', '.join(missing)}")


def _ctr_out(ctx: Ctx, c: Contract, lines=True) -> dict:
    party = ctx.db.get(Customer, c.customer_id) if c.kind == "sales" else ctx.db.get(Supplier, c.supplier_id)
    extra = dict(party_id=party.id, party_name=party.name, **ser(cm.contract_execution(ctx, c)))
    if lines:
        model = SalesOrder if c.kind == "sales" else PurchaseOrder
        extra["lines"] = _lines(ctx, c.lines)
        extra["orders"] = [row(o, exclude={"expected_cost", "remark"}) for o in ctx.db.execute(
            select(model).where(model.contract_id == c.id, model.tenant_id == ctx.tenant_id).order_by(model.id)).scalars()]
    return row(c, **extra)


@router.get("/contracts")
def list_contracts(kind: str | None = None, q: str | None = None, status: str | None = None,
                   expiring_days: int | None = None, page: int = 1, page_size: int = 20, ctx: Ctx = Depends(get_ctx)):
    kinds = [k for k in ("sales", "purchase") if (kind in (None, k)) and
             (ctx.can("sales:read") and ctx.can("sales:price") if k == "sales" else ctx.can("purchase:read"))]
    if not kinds:
        raise HTTPException(403, "无权限")
    stmt = (select(Contract).outerjoin(Customer, Customer.id == Contract.customer_id)
            .outerjoin(Supplier, Supplier.id == Contract.supplier_id)
            .where(Contract.tenant_id == ctx.tenant_id, Contract.kind.in_(kinds)))
    if q:
        stmt = stmt.where(or_(Contract.doc_no.ilike(f"%{q}%"), Contract.contract_no.ilike(f"%{q}%"),
                              Contract.title.ilike(f"%{q}%"), Customer.name.ilike(f"%{q}%"), Supplier.name.ilike(f"%{q}%")))
    if status:
        stmt = stmt.where(Contract.status.in_(status.split(",")))
    if expiring_days is not None:
        from datetime import timedelta
        stmt = stmt.where(Contract.status == "active", Contract.end_date.is_not(None),
                          Contract.end_date <= biz_today() + timedelta(days=expiring_days))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[Contract.id.desc()])
    return {"items": [_ctr_out(ctx, c, lines=False) for (c,) in rows], "total": total}


@router.get("/contracts/{cid}")
def get_contract(cid: int, ctx: Ctx = Depends(get_ctx)):
    c = get_owned(ctx, Contract, cid, "合同")
    _contract_perm(ctx, c.kind, False)
    return _ctr_out(ctx, c)


@router.post("/contracts")
def create_contract(data: ContractIn, resp: Response, idem: str | None = Depends(idempotency_key),
                    ctx: Ctx = Depends(get_ctx)):
    _contract_perm(ctx, data.kind, True)
    c, created = run_posting(ctx, lambda: cm.create_contract(ctx, data, idem), lambda: find_by_idem(ctx, Contract, idem))
    _created(resp, created)
    return _ctr_out(ctx, c)


@router.put("/contracts/{cid}")
def update_contract(cid: int, data: ContractIn, ctx: Ctx = Depends(get_ctx)):
    _contract_perm(ctx, get_owned(ctx, Contract, cid, "合同").kind, True)
    c, _ = run_posting(ctx, lambda: (cm.update_contract(ctx, cid, data), True), None)
    return _ctr_out(ctx, c)


@router.post("/contracts/{cid}/orders")
def contract_to_order(cid: int, resp: Response, data: ConvertIn | None = None,
                      idem: str | None = Depends(idempotency_key), ctx: Ctx = Depends(get_ctx)):
    c0 = get_owned(ctx, Contract, cid, "合同")
    _contract_perm(ctx, c0.kind, True)
    model = SalesOrder if c0.kind == "sales" else PurchaseOrder
    o, created = run_posting(ctx, lambda: cm.contract_to_order(ctx, cid, data or ConvertIn(), idem),
                             lambda: find_by_idem(ctx, model, idem))
    _created(resp, created)
    return {"id": o.id, "doc_no": o.doc_no, "kind": c0.kind}


@router.post("/contracts/{cid}/{action}")
def contract_action(cid: int, action: str, data: StatusIn | None = None, ctx: Ctx = Depends(get_ctx)):
    if action not in ("activate", "complete", "terminate", "reopen"):
        raise HTTPException(404, "未知操作")
    c0 = get_owned(ctx, Contract, cid, "合同")
    _contract_perm(ctx, c0.kind, True)
    if action in ("activate", "terminate") and not (ctx.can("sales:approve") or ctx.can("purchase:approve")):
        raise HTTPException(403, "合同生效/终止需要审核权限")
    c, _ = run_posting(ctx, lambda: (cm.contract_action(ctx, cid, action, data.reason if data else None), True), None)
    return _ctr_out(ctx, c)


# ================================================================== attachments
@router.get("/attachments")
def list_attachments(entity_type: str, entity_id: int, ctx: Ctx = Depends(get_ctx)):
    att.check_entity(ctx, entity_type, entity_id, write=False)
    rows = ctx.db.execute(select(Attachment).where(Attachment.tenant_id == ctx.tenant_id,
                                                   Attachment.entity_type == entity_type, Attachment.entity_id == entity_id,
                                                   Attachment.deleted_at.is_(None)).order_by(Attachment.id)).scalars().all()
    users = _names(ctx, User, [a.uploaded_by for a in rows])
    return {"items": [row(a, exclude={"storage_key"}, uploaded_by_name=users.get(a.uploaded_by)) for a in rows]}


@router.post("/attachments")
async def upload_attachment(entity_type: str = Form(...), entity_id: int = Form(...), file: UploadFile = File(...),
                            category: str | None = Form(None), remark: str | None = Form(None),
                            ctx: Ctx = Depends(get_ctx)):
    from app.config import settings
    data = await file.read(settings.attachment_max_mb * 1024 * 1024 + 1)
    a = att.save(ctx, entity_type, entity_id, file.filename or "file", data, category, remark)
    ctx.db.commit()
    return row(a, exclude={"storage_key"})


@router.get("/attachments/{aid}/download")
def download_attachment(aid: int, inline: bool = False, ctx: Ctx = Depends(get_ctx)):
    a, path = att.open_file(ctx, aid)
    disp = "inline" if inline else "attachment"
    return FileResponse(path, media_type=a.content_type,
                        headers={"Content-Disposition": f"{disp}; filename*=UTF-8''{urlquote(a.file_name)}",
                                 "X-Content-Type-Options": "nosniff"})


@router.delete("/attachments/{aid}")
def delete_attachment(aid: int, ctx: Ctx = Depends(get_ctx)):
    att.delete(ctx, aid)
    ctx.db.commit()
    return {"ok": True}


