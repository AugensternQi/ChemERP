from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select

from app.deps import Ctx, idempotency_key, require
from app.models import Allocation, Customer, FinanceAccount, Invoice, InvoiceLine, OpenItem, Payment, Supplier, User
from app.numbers import ZERO, biz_today, money
from app.routers.util import paginate, run_posting
from app.schemas.trade import AllocateIn, PaymentIn
from app.serialize import row, ser
from app.services import finance as fs
from app.services import invoice as inv_svc
from app.services.common import audit, find_by_idem, get_owned

router = APIRouter(prefix="/api/finance", tags=["finance"])

SOURCE_LABELS = {"purchase_receipt": "采购入库", "purchase_return": "采购退货", "sales_shipment": "销售出库",
                 "sales_return": "销售退货", "opening": "期初"}


def _kind(kind: str) -> str:
    if kind not in ("AR", "AP"):
        raise HTTPException(400, "kind 必须为 AR 或 AP")
    return kind


def _party(kind):
    return (Customer, OpenItem.customer_id, Payment.customer_id, "receipt") if kind == "AR" else \
        (Supplier, OpenItem.supplier_id, Payment.supplier_id, "payment")


@router.get("/open-items")
def open_items(kind: str, party_id: int | None = None, outstanding_only: bool = True, overdue: bool = False,
               uninvoiced_only: bool = False, order_id: int | None = None, page: int = 1, page_size: int = 50,
               ctx: Ctx = Depends(require("finance:read"))):
    _kind(kind)
    model, col, _, _ = _party(kind)
    stmt = (select(OpenItem, model.name).join(model, model.id == col)
            .where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind))
    if party_id:
        stmt = stmt.where(col == party_id)
    if order_id:
        stmt = stmt.where(OpenItem.order_id == order_id)
    if outstanding_only:
        stmt = stmt.where(OpenItem.settled_amount != OpenItem.amount)
    if uninvoiced_only:
        stmt = stmt.where(OpenItem.invoiced_amount != OpenItem.amount)
    if overdue:
        stmt = stmt.where(OpenItem.due_date < biz_today(), OpenItem.amount > 0)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[OpenItem.due_date, OpenItem.id])
    today = biz_today()
    return {"items": [row(i, party_name=n, outstanding=ser(i.amount - i.settled_amount),
                          uninvoiced=ser(i.amount - i.invoiced_amount),
                          source_label=SOURCE_LABELS.get(i.source_type),
                          overdue_days=max((today - i.due_date).days, 0) if i.amount > i.settled_amount and i.amount > 0 else 0)
                      for i, n in rows], "total": total}


@router.get("/summary")
def party_summary(kind: str, q: str | None = None, nonzero: bool = True, page: int = 1, page_size: int = 50,
                  ctx: Ctx = Depends(require("finance:read"))):
    """Per customer/supplier: billed, paid, balance, overdue."""
    _kind(kind)
    model, icol, pcol, pkind = _party(kind)
    today = biz_today()
    items = (select(icol.label("pid"), func.sum(OpenItem.amount).label("billed"),
                    func.sum(OpenItem.amount - OpenItem.settled_amount).label("outstanding"),
                    func.sum(case((OpenItem.due_date < today, OpenItem.amount - OpenItem.settled_amount), else_=0))
                    .filter(OpenItem.amount > 0).label("overdue"),
                    func.sum(OpenItem.amount - OpenItem.invoiced_amount).label("uninvoiced"))
             .where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind).group_by(icol).subquery())
    pays = (select(pcol.label("pid"), func.sum(Payment.amount).label("paid"),
                   func.sum(Payment.amount - Payment.allocated_amount).label("unallocated"))
            .where(Payment.tenant_id == ctx.tenant_id, Payment.kind == pkind, fs.PAYMENT_ACTIVE)
            .group_by(pcol).subquery())
    billed = func.coalesce(items.c.billed, 0)
    paid = func.coalesce(pays.c.paid, 0)
    stmt = (select(model.id, model.code, model.name, billed, paid, billed - paid,
                   func.coalesce(items.c.outstanding, 0), func.coalesce(pays.c.unallocated, 0),
                   func.coalesce(items.c.overdue, 0), func.coalesce(items.c.uninvoiced, 0))
            .outerjoin(items, items.c.pid == model.id).outerjoin(pays, pays.c.pid == model.id)
            .where(model.tenant_id == ctx.tenant_id))
    if q:
        stmt = stmt.where(model.name.ilike(f"%{q}%"))
    if nonzero:
        stmt = stmt.where((items.c.pid.is_not(None)) | (pays.c.pid.is_not(None)))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[(billed - paid).desc(), model.id])
    keys = ("party_id", "code", "name", "billed", "paid", "balance", "outstanding", "unallocated", "overdue", "uninvoiced")
    out = [ser(dict(zip(keys, r))) for r in rows]
    tot = ctx.db.execute(select(func.coalesce(func.sum(OpenItem.amount), 0))
                         .where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind)).scalar_one()
    tot_paid = ctx.db.execute(select(func.coalesce(func.sum(Payment.amount), 0))
                              .where(Payment.tenant_id == ctx.tenant_id, Payment.kind == pkind,
                                     fs.PAYMENT_ACTIVE)).scalar_one()
    return {"items": out, "total": total, "grand_balance": ser(money(Decimal(tot) - Decimal(tot_paid)))}


@router.get("/aging")
def aging(kind: str, ctx: Ctx = Depends(require("finance:read"))):
    _kind(kind)
    model, icol, _, _ = _party(kind)
    today = biz_today()
    od = func.greatest(today - OpenItem.due_date, -1)
    out = OpenItem.amount - OpenItem.settled_amount
    buckets = [("not_due", od < 0), ("d1_30", od.between(0, 30)), ("d31_60", od.between(31, 60)),
               ("d61_90", od.between(61, 90)), ("d90_plus", od > 90)]
    cols = [func.coalesce(func.sum(case((cond, out), else_=0)), 0).label(k) for k, cond in buckets]
    stmt = (select(model.id, model.name, *cols, func.sum(out).label("total"))
            .join(model, model.id == icol)
            .where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind, OpenItem.amount > 0,
                   OpenItem.settled_amount < OpenItem.amount)
            .group_by(model.id, model.name).order_by(func.sum(out).desc()))
    keys = ["party_id", "name"] + [k for k, _ in buckets] + ["total"]
    rows = [ser(dict(zip(keys, r))) for r in ctx.db.execute(stmt).all()]
    return {"items": rows, "buckets": [{"key": "not_due", "label": "未到期"}, {"key": "d1_30", "label": "逾期1-30天"},
                                       {"key": "d31_60", "label": "逾期31-60天"}, {"key": "d61_90", "label": "逾期61-90天"},
                                       {"key": "d90_plus", "label": "逾期90天以上"}]}


@router.get("/payments")
def list_payments(kind: str | None = None, party_id: int | None = None, q: str | None = None,
                  include_voided: bool = True, page: int = 1, page_size: int = 20,
                  ctx: Ctx = Depends(require("finance:read"))):
    stmt = (select(Payment, Customer.name, Supplier.name, FinanceAccount.name)
            .outerjoin(Customer, Customer.id == Payment.customer_id)
            .outerjoin(Supplier, Supplier.id == Payment.supplier_id)
            .join(FinanceAccount, FinanceAccount.id == Payment.account_id)
            .where(Payment.tenant_id == ctx.tenant_id))
    if kind:
        stmt = stmt.where(Payment.kind == kind)
    if not include_voided:
        stmt = stmt.where(fs.PAYMENT_ACTIVE)
    if party_id:
        stmt = stmt.where((Payment.customer_id == party_id) if kind == "receipt" else (Payment.supplier_id == party_id))
    if q:
        stmt = stmt.where(Payment.doc_no.ilike(f"%{q}%") | Customer.name.ilike(f"%{q}%") | Supplier.name.ilike(f"%{q}%"))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[Payment.biz_date.desc(), Payment.id.desc()])
    return {"items": [row(p, party_name=c or s, account_name=a, voided=p.is_voided,
                          unallocated=ser(ZERO if p.is_voided else p.amount - p.allocated_amount))
                      for p, c, s, a in rows], "total": total}


def _payment_detail(ctx: Ctx, p: Payment) -> dict:
    allocs = ctx.db.execute(select(Allocation, OpenItem).join(OpenItem, OpenItem.id == Allocation.item_id)
                            .where(Allocation.payment_id == p.id, Allocation.tenant_id == ctx.tenant_id)
                            .order_by(Allocation.id)).all()
    party = ctx.db.get(Customer, p.customer_id) if p.customer_id else ctx.db.get(Supplier, p.supplier_id)
    users = dict(ctx.db.execute(select(User.id, User.display_name).where(User.tenant_id == ctx.tenant_id)).all())
    return row(p, party_name=party.name, account_name=ctx.db.get(FinanceAccount, p.account_id).name,
               voided=p.is_voided, voided_by_name=users.get(p.voided_by), created_by_name=users.get(p.created_by),
               unallocated=ser(ZERO if p.is_voided else p.amount - p.allocated_amount),
               allocations=[row(a, item_doc_no=i.doc_no, order_doc_no=i.order_doc_no) for a, i in allocs])


@router.get("/payments/{pay_id}")
def get_payment(pay_id: int, ctx: Ctx = Depends(require("finance:read"))):
    return _payment_detail(ctx, get_owned(ctx, Payment, pay_id, "收付款单"))


@router.post("/receipts")
def create_receipt(data: PaymentIn, resp: Response, idem: str | None = Depends(idempotency_key),
                   ctx: Ctx = Depends(require("finance:write"))):
    return _create(ctx, "receipt", data, resp, idem)


@router.post("/payments")
def create_supplier_payment(data: PaymentIn, resp: Response, idem: str | None = Depends(idempotency_key),
                            ctx: Ctx = Depends(require("finance:write"))):
    return _create(ctx, "payment", data, resp, idem)


def _create(ctx: Ctx, kind: str, data: PaymentIn, resp: Response, idem: str | None):
    allocs = [(a.item_id, a.amount) for a in data.allocations] if data.allocations else None
    p, created = run_posting(ctx, lambda: fs.create_payment(
        ctx, kind=kind, party_id=data.party_id, account_id=data.account_id, biz_date=data.biz_date or biz_today(),
        amount=data.amount, method=data.method, reference=data.reference, remark=data.remark,
        allocations=allocs, auto_allocate=data.auto_allocate, idem_key=idem),
        lambda: find_by_idem(ctx, Payment, idem))
    resp.status_code = 201 if created else 200
    return _payment_detail(ctx, p)


@router.post("/payments/{pay_id}/allocate")
def allocate(pay_id: int, data: AllocateIn, ctx: Ctx = Depends(require("finance:write"))):
    def go():
        p = get_owned(ctx, Payment, pay_id, "收付款单", lock=True)
        allocs = [(a.item_id, a.amount) for a in data.allocations] if data.allocations else None
        applied = fs.allocate_payment(ctx, p, allocs)
        audit(ctx, "allocate", "payment", p.id, f"核销 ¥{applied}", p.doc_no)
        return p, True
    p, _ = run_posting(ctx, go, None)
    return _payment_detail(ctx, p)


@router.get("/statement")
def statement(kind: str, party_id: int, date_from: date | None = None, date_to: date | None = None,
              ctx: Ctx = Depends(require("finance:read"))):
    """对账单: chronological documents and payments with running balance."""
    _kind(kind)
    model, icol, pcol, pkind = _party(kind)
    party = get_owned(ctx, model, party_id, "往来单位")
    d1, d2 = date_from or date(2000, 1, 1), date_to or biz_today()

    def opening():
        a = ctx.db.execute(select(func.coalesce(func.sum(OpenItem.amount), 0)).where(
            OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind, icol == party_id, OpenItem.biz_date < d1)).scalar_one()
        b = ctx.db.execute(select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.tenant_id == ctx.tenant_id, Payment.kind == pkind, pcol == party_id, Payment.biz_date < d1)).scalar_one()
        v = ctx.db.execute(select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.tenant_id == ctx.tenant_id, Payment.kind == pkind, pcol == party_id, Payment.void_date < d1)).scalar_one()
        return Decimal(a) - Decimal(b) + Decimal(v)

    plabel = "收款" if pkind == "receipt" else "付款"
    entries = []
    for i in ctx.db.execute(select(OpenItem).where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind,
                                                   icol == party_id, OpenItem.biz_date.between(d1, d2))).scalars():
        entries.append((i.biz_date, i.created_at, i.doc_no, SOURCE_LABELS.get(i.source_type), i.order_doc_no,
                        i.amount, Decimal(0)))
    for p in ctx.db.execute(select(Payment).where(Payment.tenant_id == ctx.tenant_id, Payment.kind == pkind,
                                                  pcol == party_id, Payment.biz_date.between(d1, d2))).scalars():
        entries.append((p.biz_date, p.created_at, p.doc_no, plabel + ("（已作废）" if p.is_voided else ""), None,
                        Decimal(0), p.amount))
    # A void is shown as its own reversing line on the void date, so past statements stay reproducible.
    for p in ctx.db.execute(select(Payment).where(Payment.tenant_id == ctx.tenant_id, Payment.kind == pkind,
                                                  pcol == party_id, Payment.void_date.between(d1, d2))).scalars():
        entries.append((p.void_date, p.voided_at, p.doc_no, f"{plabel}作废", None, p.amount, Decimal(0)))
    entries.sort(key=lambda e: (e[0], e[1]))
    bal = opening_bal = opening()
    lines = []
    for d, _, no, label, order_no, debit, credit in entries:
        bal += debit - credit
        lines.append(ser({"date": d, "doc_no": no, "type": label, "order_doc_no": order_no, "debit": debit,
                          "credit": credit, "balance": bal}))
    return {"party": {"id": party.id, "name": party.name, "code": party.code}, "date_from": ser(d1),
            "date_to": ser(d2), "opening_balance": ser(opening_bal), "closing_balance": ser(bal), "lines": lines}


class VoidIn(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


@router.post("/payments/{pay_id}/void")
def void_payment(pay_id: int, data: VoidIn, ctx: Ctx = Depends(require("finance:void"))):
    p, _ = run_posting(ctx, lambda: (fs.void_payment(ctx, pay_id, data.reason), True), None)
    return _payment_detail(ctx, p)


# ------------------------------------------------------------------ invoices
def _invoice_row(ctx: Ctx, inv: Invoice, party_name: str | None = None, **extra) -> dict:
    return row(inv, party_name=party_name, voided=inv.voided_at is not None,
               type_label=inv_svc.INVOICE_TYPES.get(inv.invoice_type), **extra)


@router.get("/invoices")
def list_invoices(direction: str, party_id: int | None = None, q: str | None = None, include_voided: bool = True,
                  date_from: date | None = None, date_to: date | None = None, page: int = 1, page_size: int = 20,
                  ctx: Ctx = Depends(require("finance:read"))):
    if direction not in ("out", "in"):
        raise HTTPException(400, "direction 必须为 out 或 in")
    model, col = (Customer, Invoice.customer_id) if direction == "out" else (Supplier, Invoice.supplier_id)
    stmt = (select(Invoice, model.name).join(model, model.id == col)
            .where(Invoice.tenant_id == ctx.tenant_id, Invoice.direction == direction))
    if party_id:
        stmt = stmt.where(col == party_id)
    if q:
        stmt = stmt.where(Invoice.invoice_no.ilike(f"%{q}%") | Invoice.doc_no.ilike(f"%{q}%") | model.name.ilike(f"%{q}%"))
    if not include_voided:
        stmt = stmt.where(Invoice.voided_at.is_(None))
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[Invoice.invoice_date.desc(), Invoice.id.desc()])
    totals = ctx.db.execute(select(func.coalesce(func.sum(Invoice.total_amount), 0), func.coalesce(func.sum(Invoice.tax_amount), 0))
                            .where(Invoice.tenant_id == ctx.tenant_id, Invoice.direction == direction,
                                   Invoice.voided_at.is_(None))).one()
    return {"items": [_invoice_row(ctx, i, n) for i, n in rows], "total": total,
            "sum_total": ser(money(totals[0])), "sum_tax": ser(money(totals[1])),
            "types": [{"value": k, "label": v} for k, v in inv_svc.INVOICE_TYPES.items()]}


def _invoice_detail(ctx: Ctx, inv: Invoice) -> dict:
    party = ctx.db.get(Customer, inv.customer_id) if inv.customer_id else ctx.db.get(Supplier, inv.supplier_id)
    lines = ctx.db.execute(select(InvoiceLine, OpenItem).join(OpenItem, OpenItem.id == InvoiceLine.item_id)
                           .where(InvoiceLine.invoice_id == inv.id).order_by(InvoiceLine.id)).all()
    users = dict(ctx.db.execute(select(User.id, User.display_name).where(User.tenant_id == ctx.tenant_id)).all())
    return _invoice_row(ctx, inv, party.name, created_by_name=users.get(inv.created_by),
                        voided_by_name=users.get(inv.voided_by),
                        lines=[row(l, item_doc_no=i.doc_no, order_doc_no=i.order_doc_no, item_date=ser(i.biz_date),
                                   source_label=SOURCE_LABELS.get(i.source_type), item_amount=ser(i.amount))
                               for l, i in lines])


@router.get("/invoices/{inv_id}")
def get_invoice(inv_id: int, ctx: Ctx = Depends(require("finance:read"))):
    return _invoice_detail(ctx, get_owned(ctx, Invoice, inv_id, "发票"))


@router.post("/invoices")
def create_invoice(data: inv_svc.InvoiceIn, resp: Response, idem: str | None = Depends(idempotency_key),
                   ctx: Ctx = Depends(require("finance:write"))):
    inv, created = run_posting(ctx, lambda: inv_svc.create_invoice(ctx, data, idem),
                               lambda: find_by_idem(ctx, Invoice, idem))
    resp.status_code = 201 if created else 200
    return _invoice_detail(ctx, inv)


@router.post("/invoices/{inv_id}/void")
def void_invoice(inv_id: int, data: VoidIn, ctx: Ctx = Depends(require("finance:void"))):
    inv, _ = run_posting(ctx, lambda: (inv_svc.void_invoice(ctx, inv_id, data.reason), True), None)
    return _invoice_detail(ctx, inv)
