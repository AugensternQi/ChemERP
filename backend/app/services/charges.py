"""Freight/handling charges on receipts (landed cost) and shipments (cost of sale). See DECISIONS D-15."""
from datetime import date
from decimal import Decimal

from app.deps import Ctx
from app.models import DocCharge, Supplier
from app.models.trade import CHARGE_TYPES
from app.numbers import ZERO, money
from app.services import finance
from app.services.common import BizError, get_owned
from app.services.trade_common import split_amounts


def post_charges(ctx: Ctx, *, doc_type: str, doc, charges, default_supplier_id: int | None, order_id: int | None,
                 order_doc_no: str | None, biz_date: date) -> list[DocCharge]:
    out = []
    for c in charges:
        sid = c.supplier_id or default_supplier_id
        if sid is None:
            raise BizError("出库费用必须选择承运商/收款供应商")
        payee = get_owned(ctx, Supplier, sid, "费用收款方（供应商）")
        ch = DocCharge(tenant_id=ctx.tenant_id, doc_type=doc_type, doc_id=doc.id, charge_type=c.charge_type,
                       supplier_id=payee.id, amount=money(c.amount),
                       allocate_by=c.allocate_by if doc_type == "purchase_receipt" else "none", remark=c.remark)
        ctx.db.add(ch)
        ctx.db.flush()
        item = finance.create_open_item(
            ctx, kind="AP", supplier_id=payee.id,
            source_type="receipt_charge" if doc_type == "purchase_receipt" else "shipment_charge", source_id=ch.id,
            doc_no=doc.doc_no, order_id=order_id if payee.id == default_supplier_id else None,
            order_doc_no=order_doc_no, biz_date=biz_date, terms_days=payee.payment_terms_days, amount=ch.amount)
        ch.item_id = item.id
        out.append(ch)
    return out


def allocate_to_lines(charges: list[DocCharge], lines: list, amount_attr: str = "amount") -> list[Decimal]:
    """Allocate each charge across lines by goods amount or quantity; returns per-line totals (sum exact)."""
    per_line = [ZERO] * len(lines)
    for ch in charges:
        weights = [getattr(l, amount_attr) if ch.allocate_by == "amount" else l.qty for l in lines]
        if sum(weights, ZERO) == 0:  # e.g. zero-priced goods: fall back to quantity
            weights = [l.qty for l in lines]
        for i, share in enumerate(split_amounts(ch.amount, weights)):
            per_line[i] += share
    return per_line


def charge_label(t: str) -> str:
    return CHARGE_TYPES.get(t, t)
