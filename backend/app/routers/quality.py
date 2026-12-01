"""SDS/TDS/COA library, qualifications, quality complaints and compliance alerts."""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import or_, select

from app.deps import Ctx, idempotency_key, require
from app.models import (Customer, Product, QualityComplaint, QualityDocument, Qualification, SalesShipment, Supplier, User)
from app.models.quality import CERT_TYPES, COMPLAINT_STATUS, QDOC_TYPES
from app.numbers import biz_today
from app.routers.util import paginate, run_posting
from app.schemas.quality import ComplaintActionIn, ComplaintIn, ComplaintUpdateIn, QualificationIn, QualityDocIn
from app.serialize import row
from app.services import quality as qs
from app.services.attachments import register
from app.services.common import find_by_idem, get_owned

router = APIRouter(prefix="/api/quality", tags=["quality"])
register("quality_document", QualityDocument, "quality:read", "quality:write")
register("qualification", Qualification, "quality:read", "quality:write")
register("complaint", QualityComplaint, "quality:read", "quality:write")


def _names(ctx, model, ids):
    ids = {i for i in ids if i}
    if not ids:
        return {}
    col = model.display_name if model is User else model.name
    return dict(ctx.db.execute(select(model.id, col).where(model.id.in_(ids), model.tenant_id == ctx.tenant_id)).all())


@router.get("/meta")
def meta(ctx: Ctx = Depends(require("quality:read"))):
    return {"doc_types": QDOC_TYPES, "cert_types": CERT_TYPES, "complaint_status": COMPLAINT_STATUS}


# ------------------------------------------------------------------ documents
def _doc_rows(ctx: Ctx, docs) -> list[dict]:
    prods = _names(ctx, Product, [d.product_id for d in docs])
    sups = _names(ctx, Supplier, [d.supplier_id for d in docs])
    today = biz_today()
    return [row(d, product_name=prods.get(d.product_id), supplier_name=sups.get(d.supplier_id),
                doc_type_label=QDOC_TYPES[d.doc_type],
                days_to_expiry=(d.expiry_date - today).days if d.expiry_date else None) for d in docs]


@router.get("/documents")
def list_documents(doc_type: str | None = None, product_id: int | None = None, batch_no: str | None = None,
                   q: str | None = None, include_superseded: bool = False, page: int = 1, page_size: int = 20,
                   ctx: Ctx = Depends(require("quality:read"))):
    stmt = select(QualityDocument).join(Product, Product.id == QualityDocument.product_id).where(QualityDocument.tenant_id == ctx.tenant_id)
    if doc_type:
        stmt = stmt.where(QualityDocument.doc_type == doc_type)
    if product_id:
        stmt = stmt.where(QualityDocument.product_id == product_id)
    if batch_no:
        stmt = stmt.where(QualityDocument.batch_no == batch_no)
    if not include_superseded:
        stmt = stmt.where(QualityDocument.status == "active")
    if q:
        stmt = stmt.where(or_(Product.name.ilike(f"%{q}%"), Product.cas_no.ilike(f"%{q}%"), QualityDocument.title.ilike(f"%{q}%"),
                              QualityDocument.batch_no.ilike(f"%{q}%")))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[QualityDocument.id.desc()])
    return {"items": _doc_rows(ctx, [r for (r,) in rows]), "total": total}


@router.get("/documents/{did}")
def get_document(did: int, ctx: Ctx = Depends(require("quality:read"))):
    return _doc_rows(ctx, [get_owned(ctx, QualityDocument, did, "文件")])[0]


@router.post("/documents", status_code=201)
def create_document(data: QualityDocIn, ctx: Ctx = Depends(require("quality:write"))):
    d, _ = run_posting(ctx, lambda: (qs.create_document(ctx, data), True), None)
    return _doc_rows(ctx, [d])[0]


@router.put("/documents/{did}")
def update_document(did: int, data: QualityDocIn, ctx: Ctx = Depends(require("quality:write"))):
    d, _ = run_posting(ctx, lambda: (qs.update_document(ctx, did, data), True), None)
    return _doc_rows(ctx, [d])[0]


# ------------------------------------------------------------------ qualifications
def _qual_rows(ctx: Ctx, qs_) -> list[dict]:
    sups = _names(ctx, Supplier, [q.supplier_id for q in qs_])
    custs = _names(ctx, Customer, [q.customer_id for q in qs_])
    today = biz_today()
    return [row(q, party_id=q.supplier_id or q.customer_id, cert_type_label=CERT_TYPES.get(q.cert_type, q.cert_type),
                party_name=sups.get(q.supplier_id) or custs.get(q.customer_id) or "本公司",
                days_to_expiry=(q.expiry_date - today).days if q.expiry_date else None) for q in qs_]


@router.get("/qualifications")
def list_qualifications(party_type: str | None = None, party_id: int | None = None, expiring_days: int | None = None,
                        q: str | None = None, page: int = 1, page_size: int = 20, ctx: Ctx = Depends(require("quality:read"))):
    from datetime import timedelta
    stmt = (select(Qualification).outerjoin(Supplier, Supplier.id == Qualification.supplier_id)
            .outerjoin(Customer, Customer.id == Qualification.customer_id).where(Qualification.tenant_id == ctx.tenant_id))
    if party_type:
        stmt = stmt.where(Qualification.party_type == party_type)
    if party_id:
        stmt = stmt.where(or_(Qualification.supplier_id == party_id, Qualification.customer_id == party_id))
    if expiring_days is not None:
        stmt = stmt.where(Qualification.expiry_date <= biz_today() + timedelta(days=expiring_days))
    if q:
        stmt = stmt.where(or_(Supplier.name.ilike(f"%{q}%"), Customer.name.ilike(f"%{q}%"), Qualification.cert_no.ilike(f"%{q}%")))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[Qualification.expiry_date.asc().nulls_last()])
    return {"items": _qual_rows(ctx, [r for (r,) in rows]), "total": total}


@router.post("/qualifications", status_code=201)
def create_qualification(data: QualificationIn, ctx: Ctx = Depends(require("quality:write"))):
    q, _ = run_posting(ctx, lambda: (qs.save_qualification(ctx, data), True), None)
    return _qual_rows(ctx, [q])[0]


@router.put("/qualifications/{qid}")
def update_qualification(qid: int, data: QualificationIn, ctx: Ctx = Depends(require("quality:write"))):
    q, _ = run_posting(ctx, lambda: (qs.save_qualification(ctx, data, qid), True), None)
    return _qual_rows(ctx, [q])[0]


# ------------------------------------------------------------------ complaints
def _cmp_out(ctx: Ctx, c: QualityComplaint, full=False) -> dict:
    users = _names(ctx, User, [c.owner_id, c.created_by])
    sh = ctx.db.get(SalesShipment, c.shipment_id) if c.shipment_id else None
    extra = dict(customer_name=ctx.db.get(Customer, c.customer_id).name, product_name=ctx.db.get(Product, c.product_id).name,
                 supplier_name=ctx.db.get(Supplier, c.supplier_id).name if c.supplier_id else None,
                 owner_name=users.get(c.owner_id), status_label=COMPLAINT_STATUS[c.status],
                 shipment_doc_no=sh.doc_no if sh else None, order_id=sh.order_id if sh else None)
    if full:
        extra["impact"] = qs.complaint_impact(ctx, c)
    return row(c, **extra)


@router.get("/complaints")
def list_complaints(status: str | None = None, q: str | None = None, customer_id: int | None = None,
                    product_id: int | None = None, page: int = 1, page_size: int = 20,
                    ctx: Ctx = Depends(require("quality:read"))):
    stmt = (select(QualityComplaint).join(Customer, Customer.id == QualityComplaint.customer_id)
            .join(Product, Product.id == QualityComplaint.product_id).where(QualityComplaint.tenant_id == ctx.tenant_id))
    if status:
        stmt = stmt.where(QualityComplaint.status.in_(status.split(",")))
    if customer_id:
        stmt = stmt.where(QualityComplaint.customer_id == customer_id)
    if product_id:
        stmt = stmt.where(QualityComplaint.product_id == product_id)
    if q:
        stmt = stmt.where(or_(QualityComplaint.doc_no.ilike(f"%{q}%"), Customer.name.ilike(f"%{q}%"),
                              Product.name.ilike(f"%{q}%"), QualityComplaint.batch_no.ilike(f"%{q}%")))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[QualityComplaint.id.desc()])
    return {"items": [_cmp_out(ctx, c) for (c,) in rows], "total": total}


@router.get("/complaints/{cid}")
def get_complaint(cid: int, ctx: Ctx = Depends(require("quality:read"))):
    return _cmp_out(ctx, get_owned(ctx, QualityComplaint, cid, "质量投诉"), full=True)


@router.post("/complaints")
def create_complaint(data: ComplaintIn, resp: Response, idem: str | None = Depends(idempotency_key),
                     ctx: Ctx = Depends(require("quality:write"))):
    c, created = run_posting(ctx, lambda: qs.create_complaint(ctx, data, idem), lambda: find_by_idem(ctx, QualityComplaint, idem))
    resp.status_code = 201 if created else 200
    return _cmp_out(ctx, c, full=True)


@router.put("/complaints/{cid}")
def update_complaint(cid: int, data: ComplaintUpdateIn, ctx: Ctx = Depends(require("quality:write"))):
    c, _ = run_posting(ctx, lambda: (qs.update_complaint(ctx, cid, data), True), None)
    return _cmp_out(ctx, c, full=True)


@router.post("/complaints/{cid}/{action}")
def complaint_action(cid: int, action: str, data: ComplaintActionIn | None = None, ctx: Ctx = Depends(require("quality:write"))):
    if action not in ("investigate", "resolve", "close", "reopen"):
        raise HTTPException(404, "未知操作")
    c, _ = run_posting(ctx, lambda: (qs.complaint_action(ctx, cid, action, data.note if data else None), True), None)
    return _cmp_out(ctx, c, full=True)


@router.get("/alerts")
def compliance_alerts(ctx: Ctx = Depends(require("quality:read"))):
    return {"items": qs.alerts(ctx)}
