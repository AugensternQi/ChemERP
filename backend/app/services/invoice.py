"""VAT invoice records (开票/收票登记). Operational tracking only — not a tax-control or filing system.

See DECISIONS D-11. An invoice covers one or more AR/AP open items (shipments/receipts, or returns for red-letter
invoices). open_items.invoiced_amount tracks how much of each document has been invoiced.
"""
from datetime import date, datetime, timezone
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.deps import Ctx
from app.models import Customer, Invoice, InvoiceLine, OpenItem, Supplier
from app.numbers import ZERO, biz_today, money
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no

INVOICE_TYPES = {
    "vat_special": "增值税专用发票", "vat_normal": "增值税普通发票",
    "digital_special": "数电发票（专用）", "digital_normal": "数电发票（普通）", "other": "其他",
}


class InvoiceLineIn(BaseModel):
    item_id: int
    amount: Decimal = Field(max_digits=18, decimal_places=2)  # signed like the open item


class InvoiceIn(BaseModel):
    direction: str = Field(pattern="^(out|in)$")
    party_id: int
    invoice_type: str = "vat_special"
    invoice_no: str = Field(min_length=1, max_length=40)
    invoice_date: date | None = None
    tax_rate: Decimal = Field(default=Decimal("0.13"), ge=0, le=1, max_digits=6, decimal_places=4)
    remark: str | None = None
    lines: list[InvoiceLineIn] = Field(min_length=1)


def split_tax(total: Decimal, rate: Decimal) -> tuple[Decimal, Decimal]:
    """价税分离: tax = round(total × rate / (1 + rate), 2); amount = total − tax (so the split always sums exactly)."""
    tax = money(total * rate / (1 + rate))
    return money(total - tax), tax


def create_invoice(ctx: Ctx, data: InvoiceIn, idem: str | None) -> tuple[Invoice, bool]:
    if (existing := find_by_idem(ctx, Invoice, idem)):
        return existing, False
    if data.invoice_type not in INVOICE_TYPES:
        raise BizError("发票类型无效")
    out = data.direction == "out"
    kind = "AR" if out else "AP"
    party = get_owned(ctx, Customer if out else Supplier, data.party_id, "客户" if out else "供应商")
    invoice_no = data.invoice_no.strip()
    # Issued invoice numbers are unique per tenant; received ones per supplier. Voided registrations don't count.
    dup_q = select(Invoice.doc_no).where(Invoice.tenant_id == ctx.tenant_id, Invoice.direction == data.direction,
                                         Invoice.invoice_no == invoice_no, Invoice.voided_at.is_(None))
    if not out:
        dup_q = dup_q.where(Invoice.supplier_id == party.id)
    dup = ctx.db.execute(dup_q).first()
    if dup:
        raise BizError(f"发票号码 {invoice_no} 已登记（{dup[0]}）", 409)

    merged: dict[int, Decimal] = {}
    for ln in data.lines:
        merged[ln.item_id] = merged.get(ln.item_id, ZERO) + money(ln.amount)
    if any(v == 0 for v in merged.values()):
        raise BizError("开票金额不能为0")
    signs = {v > 0 for v in merged.values()}
    if len(signs) > 1:
        raise BizError("蓝字发票与红字发票不能混开：请分别登记")
    total = ZERO
    items: list[tuple[OpenItem, Decimal]] = []
    for item_id in sorted(merged):  # deterministic lock order
        amt = merged[item_id]
        item = get_owned(ctx, OpenItem, item_id, "应收应付单据", lock=True)
        if item.kind != kind or (item.customer_id if out else item.supplier_id) != party.id:
            raise BizError(f"单据 {item.doc_no} 不属于该{'客户' if out else '供应商'}")
        if (amt > 0) != (item.amount > 0):
            raise BizError(f"单据 {item.doc_no} 为{'退货（需开红字发票）' if item.amount < 0 else '正常出入库'}，金额方向不符")
        remaining = item.amount - item.invoiced_amount
        if abs(amt) > abs(remaining):
            raise BizError(f"单据 {item.doc_no} 开票金额 {amt} 超过未开票金额 {remaining}")
        items.append((item, amt))
        total += amt
    amount, tax = split_tax(total, data.tax_rate)
    d = data.invoice_date or biz_today()
    inv = Invoice(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "KP" if out else "SP", d), direction=data.direction,
                  customer_id=party.id if out else None, supplier_id=None if out else party.id,
                  invoice_type=data.invoice_type, invoice_no=invoice_no, invoice_date=d, tax_rate=data.tax_rate,
                  total_amount=money(total), amount=amount, tax_amount=tax, remark=data.remark,
                  created_by=ctx.user.id, idempotency_key=idem)
    ctx.db.add(inv)
    ctx.db.flush()
    for item, amt in items:
        ctx.db.add(InvoiceLine(tenant_id=ctx.tenant_id, invoice_id=inv.id, item_id=item.id, amount=amt))
        item.invoiced_amount += amt
    red = "红字" if total < 0 else ""
    audit(ctx, "create", "invoice", inv.id,
          f"{'开具' if out else '收到'}{red}发票 {invoice_no}（{party.name}）价税合计 ¥{inv.total_amount}", inv.doc_no)
    return inv, True


def void_invoice(ctx: Ctx, invoice_id: int, reason: str) -> Invoice:
    reason = (reason or "").strip()
    if not reason:
        raise BizError("请填写作废原因")
    inv = get_owned(ctx, Invoice, invoice_id, "发票", lock=True)
    if inv.voided_at is not None:
        raise BizError("该发票已作废", 409)
    lines = ctx.db.execute(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)
                           .order_by(InvoiceLine.item_id)).scalars().all()
    for ln in lines:
        item = ctx.db.execute(select(OpenItem).where(OpenItem.id == ln.item_id).with_for_update()
                              .execution_options(populate_existing=True)).scalar_one()
        item.invoiced_amount -= ln.amount
    inv.voided_at, inv.voided_by, inv.void_reason = datetime.now(timezone.utc), ctx.user.id, reason
    audit(ctx, "void", "invoice", inv.id, f"作废发票登记 {inv.invoice_no} ¥{inv.total_amount}。原因：{reason}", inv.doc_no)
    return inv
