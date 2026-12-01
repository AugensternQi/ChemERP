from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select

from app.deps import Ctx, idempotency_key, require
from app.models import (Allocation, Customer, FinanceAccount, Invoice, InvoiceLine, OpeningBalance, OpeningBatch,
                        OpenItem, Payment, Supplier, User)
from app.numbers import ZERO, biz_today, money
from app.routers.util import paginate, run_posting, xlsx_response
from app.schemas.trade import AllocateIn, PaymentIn
from app.serialize import row, ser
from app.services import finance as fs
from app.services import invoice as inv_svc
from app.services import opening as op_svc
from app.services.common import audit, find_by_idem, get_owned

router = APIRouter(prefix="/api/finance", tags=["finance"])

SOURCE_LABELS = {"purchase_receipt": "采购入库", "purchase_return": "采购退货", "sales_shipment": "销售出库",
                 "sales_return": "销售退货", "opening": "期初", "opening_void": "期初作废",
                 "receipt_charge": "入库费用", "shipment_charge": "出库运费"}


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


# ------------------------------------------------------------------ opening balances (期初应收应付)
@router.get("/opening")
def list_opening(kind: str, party_id: int | None = None, q: str | None = None, include_voided: bool = True,
                 page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("finance:read"))):
    _kind(kind)
    model, col = (Customer, OpeningBalance.customer_id) if kind == "AR" else (Supplier, OpeningBalance.supplier_id)
    stmt = (select(OpeningBalance, model.code, model.name, OpenItem, OpeningBatch.doc_no)
            .join(model, model.id == col).join(OpenItem, OpenItem.id == OpeningBalance.item_id)
            .join(OpeningBatch, OpeningBatch.id == OpeningBalance.batch_id)
            .where(OpeningBalance.tenant_id == ctx.tenant_id, OpeningBalance.kind == kind))
    if party_id:
        stmt = stmt.where(col == party_id)
    if q:
        stmt = stmt.where(OpeningBalance.ref_no.ilike(f"%{q}%") | model.name.ilike(f"%{q}%") | model.code.ilike(f"%{q}%"))
    if not include_voided:
        stmt = stmt.where(OpeningBalance.voided_at.is_(None))
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[OpeningBalance.id.desc()])
    tot = ctx.db.execute(select(func.coalesce(func.sum(OpeningBalance.amount), 0), func.count())
                         .where(OpeningBalance.tenant_id == ctx.tenant_id, OpeningBalance.kind == kind,
                                OpeningBalance.voided_at.is_(None))).one()
    return {"items": [row(ob, party_code=c, party_name=n, batch_doc_no=b, voided=ob.voided_at is not None,
                          settled_amount=ser(it.settled_amount), outstanding=ser(it.amount - it.settled_amount),
                          item_invoiced=ser(it.invoiced_amount))
                      for ob, c, n, it, b in rows], "total": total,
            "valid_total": ser(money(tot[0])), "valid_count": tot[1]}


def _opening_response(ctx: Ctx, data: op_svc.OpeningIn, dry_run: bool, idem: str | None, row_map=None):
    def renumber(errors):
        return [{**e, "row": row_map[e["row"] - 1] if row_map else e["row"]} for e in errors]
    if dry_run:
        clean, errors, summary = op_svc.validate(ctx, data)
        ctx.db.rollback()
        preview = [ser({"party_code": c["code"], "party_name": c["party"].name if c["party"] else c["name"],
                        "new_party": c["party"] is None, "ref_no": c["ref_no"], "biz_date": c["biz_date"],
                        "due_date": c["due_date"], "amount": c["amount"], "invoiced_amount": c["invoiced"],
                        "remark": c["remark"]}) for c in clean[:500]]
        return {"ok": not errors, "dry_run": True, "errors": renumber(errors), "summary": ser(summary), "preview": preview}
    result = {}

    def go():
        batch, errors, summary, created = op_svc.post(ctx, data, idem)
        result.update(errors=errors, summary=summary)
        if batch is None:
            raise _ValidationFailed()
        return batch, created
    try:
        batch, created = run_posting(ctx, go, lambda: find_by_idem(ctx, OpeningBatch, idem))
    except _ValidationFailed:
        ctx.db.rollback()
        return {"ok": False, "dry_run": False, "errors": renumber(result["errors"]), "summary": ser(result["summary"])}
    return {"ok": True, "dry_run": False, "created": created, "batch": row(batch), "summary": ser(result.get("summary", {}))}


class _ValidationFailed(Exception):
    pass


@router.post("/opening")
def post_opening(data: op_svc.OpeningIn, dry_run: bool = False, idem: str | None = Depends(idempotency_key),
                 ctx: Ctx = Depends(require("finance:opening"))):
    if data.create_missing and not ctx.can("customer:write" if data.kind == "AR" else "supplier:write"):
        raise HTTPException(403, "无权限自动创建往来单位")
    return _opening_response(ctx, data, dry_run, idem)


OPENING_HEADERS = {"AR": ["客户编码", "客户名称", "原单号", "单据日期", "到期日", "应收金额", "已开票金额", "备注"],
                   "AP": ["供应商编码", "供应商名称", "原单号", "单据日期", "到期日", "应付金额", "已开票金额", "备注"]}
_HEADER_FIELDS = {"客户编码": "party_code", "供应商编码": "party_code", "往来单位编码": "party_code",
                  "客户名称": "party_name", "供应商名称": "party_name", "往来单位名称": "party_name",
                  "原单号": "ref_no", "单号": "ref_no", "单据日期": "biz_date", "日期": "biz_date", "到期日": "due_date",
                  "应收金额": "amount", "应付金额": "amount", "金额": "amount", "已开票金额": "invoiced_amount",
                  "备注": "remark"}


@router.get("/opening/template")
def opening_template(kind: str, ctx: Ctx = Depends(require("finance:read"))):
    _kind(kind)
    pre = "KH" if kind == "AR" else "GYS"
    sample = [[f"{pre}001", "示例公司（请替换）", "XS-2026-0101", "2026-10-15", "2026-11-14", "12800.00", "12800.00", "旧系统销售单"],
              [f"{pre}001", "示例公司（请替换）", "期初余额", "2026-11-30", "", "-2000.00", "", "预收款（负数）"]]
    return xlsx_response(f"期初{'应收' if kind == 'AR' else '应付'}导入模板.xlsx", OPENING_HEADERS[kind], sample)


@router.post("/opening/import")
async def import_opening(kind: str = Form(...), create_missing: bool = Form(False), dry_run: bool = Form(True),
                         file: UploadFile = File(...), idem: str | None = Depends(idempotency_key),
                         ctx: Ctx = Depends(require("finance:opening"))):
    import io

    from openpyxl import load_workbook
    _kind(kind)
    if create_missing and not ctx.can("customer:write" if kind == "AR" else "supplier:write"):
        raise HTTPException(403, "无权限自动创建往来单位")
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "文件过大（最大 5MB）")
    try:
        ws = load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
        all_rows = list(ws.iter_rows(values_only=True))
    except Exception:
        raise HTTPException(400, "无法读取Excel文件（请使用 .xlsx 格式）")
    if not all_rows:
        raise HTTPException(400, "文件为空")
    header = [str(h).strip() if h is not None else "" for h in all_rows[0]]
    fields = [_HEADER_FIELDS.get(h) for h in header]
    for need, lbl in (("party_code", "编码"), ("ref_no", "原单号"), ("biz_date", "单据日期"), ("amount", "金额")):
        if need not in fields:
            raise HTTPException(400, f"表头缺少“{lbl}”列，请使用导入模板")
    rows, row_map = [], []
    for excel_row, r in enumerate(all_rows[1:], start=2):
        if r is None or all(v is None or (isinstance(v, str) and not v.strip()) for v in r):
            continue
        rows.append({f: v for f, v in zip(fields, r) if f})
        row_map.append(excel_row)
    if not rows:
        raise HTTPException(400, "没有数据行")
    if len(rows) > op_svc.MAX_ROWS:
        raise HTTPException(400, f"单次最多导入 {op_svc.MAX_ROWS} 行")
    data = op_svc.OpeningIn(kind=kind, create_missing=create_missing, source=(file.filename or "")[:200], rows=rows)
    return _opening_response(ctx, data, dry_run, idem, row_map)


@router.post("/opening/{opening_id}/void")
def void_opening(opening_id: int, data: VoidIn, ctx: Ctx = Depends(require("finance:opening"))):
    ob, _ = run_posting(ctx, lambda: (op_svc.void_opening(ctx, opening_id, data.reason), True), None)
    return row(ob, voided=True)


class ApplyCreditsIn(BaseModel):
    kind: str = Field(pattern="^(AR|AP)$")
    party_id: int


@router.post("/apply-credits")
def apply_credits(data: ApplyCreditsIn, ctx: Ctx = Depends(require("finance:write"))):
    applied, _ = run_posting(ctx, lambda: (op_svc.apply_open_credits(ctx, data.kind, data.party_id), True), None)
    return {"applied": ser(applied)}
