"""AR/AP open items, customer receipts, supplier payments, allocations, voids. See DECISIONS D-07, D-10."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from app.deps import Ctx
from app.models import Allocation, Customer, FinanceAccount, OpenItem, Payment, Supplier
from app.numbers import ZERO, biz_today, money
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no


# A payment counts toward balances only while it is not voided.
PAYMENT_ACTIVE = Payment.voided_at.is_(None)
ALLOCATION_ACTIVE = Allocation.reversed_at.is_(None)


def create_open_item(ctx: Ctx, *, kind: str, customer_id: int | None = None, supplier_id: int | None = None,
                     source_type: str, source_id: int, doc_no: str, order_id: int | None,
                     order_doc_no: str | None, biz_date: date, terms_days: int, amount: Decimal) -> OpenItem:
    item = OpenItem(
        tenant_id=ctx.tenant_id, kind=kind, customer_id=customer_id, supplier_id=supplier_id,
        source_type=source_type, source_id=source_id, doc_no=doc_no, order_id=order_id,
        order_doc_no=order_doc_no, biz_date=biz_date, due_date=biz_date + timedelta(days=terms_days),
        amount=money(amount), settled_amount=ZERO,
    )
    ctx.db.add(item)
    ctx.db.flush()
    return item


def _party_filter(kind: str, party_id: int):
    return OpenItem.customer_id == party_id if kind == "AR" else OpenItem.supplier_id == party_id


def _lock_open_positive_items(ctx: Ctx, kind: str, party_id: int, order_id: int | None = None):
    stmt = (
        select(OpenItem)
        .where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind, _party_filter(kind, party_id),
               OpenItem.amount > 0, OpenItem.settled_amount < OpenItem.amount)
        .order_by(OpenItem.due_date, OpenItem.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order_id is not None:
        stmt = stmt.where(OpenItem.order_id == order_id)
    return ctx.db.execute(stmt).scalars().all()


def apply_credit(ctx: Ctx, credit: OpenItem) -> Decimal:
    """Offset a return credit against the same order's open items first, then oldest items of the party."""
    party_id = credit.customer_id if credit.kind == "AR" else credit.supplier_id
    available = -(credit.amount - credit.settled_amount)  # positive amount of unused credit
    applied = ZERO
    for scope in (credit.order_id, None):
        if available <= 0:
            break
        for item in _lock_open_positive_items(ctx, credit.kind, party_id, scope):
            if available <= 0:
                break
            amt = min(item.amount - item.settled_amount, available)
            if amt <= 0:
                continue
            item.settled_amount += amt
            credit.settled_amount -= amt
            available -= amt
            applied += amt
            ctx.db.add(Allocation(tenant_id=ctx.tenant_id, item_id=item.id, credit_item_id=credit.id,
                                  amount=amt, created_by=ctx.user.id))
    return applied


def allocate_payment(ctx: Ctx, payment: Payment, allocations: list[tuple[int, Decimal]] | None) -> Decimal:
    """Apply unallocated payment amount to open items. allocations=None -> automatic oldest-due-first."""
    if payment.is_voided:
        raise BizError("该收付款已作废，不能核销", 409)
    kind = "AR" if payment.kind == "receipt" else "AP"
    party_id = payment.customer_id if kind == "AR" else payment.supplier_id
    unallocated = payment.amount - payment.allocated_amount
    applied = ZERO
    if allocations is None:
        for item in _lock_open_positive_items(ctx, kind, party_id):
            if unallocated <= 0:
                break
            amt = min(item.amount - item.settled_amount, unallocated)
            item.settled_amount += amt
            unallocated -= amt
            applied += amt
            ctx.db.add(Allocation(tenant_id=ctx.tenant_id, item_id=item.id, payment_id=payment.id,
                                  amount=amt, created_by=ctx.user.id))
    else:
        for item_id, amt in sorted(allocations):
            amt = money(amt)
            if amt <= 0:
                continue
            item = get_owned(ctx, OpenItem, item_id, "应收应付单据", lock=True)
            if item.kind != kind or (item.customer_id if kind == "AR" else item.supplier_id) != party_id:
                raise BizError(f"单据 {item.doc_no} 不属于该往来单位")
            if item.amount <= 0:
                raise BizError(f"单据 {item.doc_no} 为贷项，不能核销收付款")
            if amt > item.amount - item.settled_amount:
                raise BizError(f"单据 {item.doc_no} 核销金额 {amt} 超过未结金额 {item.amount - item.settled_amount}")
            if amt > unallocated:
                raise BizError("核销合计超过收付款未分配金额")
            item.settled_amount += amt
            unallocated -= amt
            applied += amt
            ctx.db.add(Allocation(tenant_id=ctx.tenant_id, item_id=item.id, payment_id=payment.id,
                                  amount=amt, created_by=ctx.user.id))
    payment.allocated_amount += applied
    return applied


def create_payment(ctx: Ctx, *, kind: str, party_id: int, account_id: int, biz_date: date, amount: Decimal,
                   method: str | None, reference: str | None, remark: str | None,
                   allocations: list[tuple[int, Decimal]] | None, auto_allocate: bool,
                   idem_key: str | None) -> tuple[Payment, bool]:
    existing = find_by_idem(ctx, Payment, idem_key)
    if existing:
        return existing, False
    amount = money(amount)
    if amount <= 0:
        raise BizError("金额必须大于0")
    get_owned(ctx, FinanceAccount, account_id, "资金账户")
    if kind == "receipt":
        party = get_owned(ctx, Customer, party_id, "客户")
        pay = Payment(kind=kind, customer_id=party.id)
        prefix, label = "SK", "收款"
    else:
        party = get_owned(ctx, Supplier, party_id, "供应商")
        pay = Payment(kind=kind, supplier_id=party.id)
        prefix, label = "FK", "付款"
    pay.tenant_id = ctx.tenant_id
    pay.doc_no = next_doc_no(ctx, prefix, biz_date)
    pay.account_id = account_id
    pay.biz_date = biz_date
    pay.amount = amount
    pay.allocated_amount = ZERO
    pay.method, pay.reference, pay.remark = method, reference, remark
    pay.created_by = ctx.user.id
    pay.idempotency_key = idem_key
    ctx.db.add(pay)
    ctx.db.flush()
    applied = ZERO
    if allocations:
        applied = allocate_payment(ctx, pay, allocations)
    elif auto_allocate:
        applied = allocate_payment(ctx, pay, None)
    audit(ctx, "post", "payment", pay.id, f"{label} {party.name} ¥{amount}，核销 ¥{applied}", pay.doc_no)
    return pay, True


def party_balance(ctx: Ctx, kind: str, party_id: int) -> dict:
    """Balance = sum(open item amounts) - sum(payments). Positive = party owes us (AR) / we owe (AP)."""
    items_total, outstanding = ctx.db.execute(
        select(func.coalesce(func.sum(OpenItem.amount), 0),
               func.coalesce(func.sum(OpenItem.amount - OpenItem.settled_amount), 0))
        .where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind, _party_filter(kind, party_id))
    ).one()
    pkind = "receipt" if kind == "AR" else "payment"
    pcol = Payment.customer_id if kind == "AR" else Payment.supplier_id
    paid, unalloc = ctx.db.execute(
        select(func.coalesce(func.sum(Payment.amount), 0),
               func.coalesce(func.sum(Payment.amount - Payment.allocated_amount), 0))
        .where(Payment.tenant_id == ctx.tenant_id, Payment.kind == pkind, pcol == party_id, PAYMENT_ACTIVE)
    ).one()
    return {
        "billed": money(items_total), "paid": money(paid), "balance": money(Decimal(items_total) - Decimal(paid)),
        "open_items_outstanding": money(outstanding), "unallocated_payments": money(unalloc),
    }


def void_payment(ctx: Ctx, payment_id: int, reason: str) -> Payment:
    """作废 a receipt/payment. The record is kept; its allocations are reversed (items re-opened) and it no longer
    counts toward balances. Statements show the void as a separate line on the void date."""
    reason = (reason or "").strip()
    if not reason:
        raise BizError("请填写作废原因")
    pay = get_owned(ctx, Payment, payment_id, "收付款单", lock=True)
    if pay.is_voided:
        raise BizError("该单据已作废", 409)
    allocs = ctx.db.execute(
        select(Allocation).where(Allocation.payment_id == pay.id, Allocation.tenant_id == ctx.tenant_id,
                                 ALLOCATION_ACTIVE).order_by(Allocation.item_id).with_for_update()
    ).scalars().all()
    now = datetime.now(timezone.utc)
    reversed_total = ZERO
    for a in allocs:
        item = ctx.db.execute(select(OpenItem).where(OpenItem.id == a.item_id).with_for_update()
                              .execution_options(populate_existing=True)).scalar_one()
        item.settled_amount -= a.amount
        a.reversed_at = now
        reversed_total += a.amount
    pay.allocated_amount = ZERO
    pay.voided_at, pay.voided_by, pay.void_date, pay.void_reason = now, ctx.user.id, biz_today(), reason
    label = "收款" if pay.kind == "receipt" else "付款"
    audit(ctx, "void", "payment", pay.id, f"作废{label} ¥{pay.amount}，撤销核销 ¥{reversed_total}。原因：{reason}",
          pay.doc_no, detail={"reason": reason, "reversed_allocations": len(allocs)})
    return pay
