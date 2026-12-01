"""Opening AR/AP balances (期初应收应付) — see DECISIONS D-12.

Rows are validated as a whole (all-or-nothing). A dry run returns the same validation + summary without writing.
Each accepted row becomes an OpeningBalance and one open item (source_type='opening'), so opening balances behave
exactly like normal receivables/payables: they can be paid, allocated, aged, invoiced and appear on statements.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.deps import Ctx
from app.models import Allocation, Customer, OpeningBalance, OpeningBatch, OpenItem, Supplier
from app.numbers import ZERO, biz_today, money
from app.services import finance
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no

MAX_ROWS = 5000


class OpeningRowIn(BaseModel):
    party_code: str | None = None
    party_name: str | None = None
    ref_no: str | None = None
    # Raw cell values (str / number / date) — parsed strictly by _dec/_date so we control rounding and messages
    biz_date: Any = None
    due_date: Any = None
    amount: Any = None
    invoiced_amount: Any = None
    remark: str | None = None


class OpeningIn(BaseModel):
    kind: str = Field(pattern="^(AR|AP)$")
    create_missing: bool = False
    source: str | None = Field(default=None, max_length=200)
    rows: list[OpeningRowIn] = Field(min_length=1, max_length=MAX_ROWS)


def _dec(v, label: str, errs: list[str]) -> Decimal | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        # Excel cells arrive as float; str() gives the shortest round-trip form (e.g. 1234.56), never binary noise
        d = Decimal(str(v).strip().replace(",", "").replace("¥", ""))
    except InvalidOperation:
        errs.append(f"{label}不是有效数字")
        return None
    if not d.is_finite() or d != money(d):
        errs.append(f"{label}最多2位小数")
        return None
    return money(d)


def _date(v, label: str, errs: list[str]) -> date | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip().replace("/", "-").replace(".", "-")
    try:
        return date.fromisoformat(s if len(s) > 8 else f"{s[:4]}-{s[4:6]}-{s[6:]}")
    except ValueError:
        errs.append(f"{label}格式应为 YYYY-MM-DD")
        return None


def validate(ctx: Ctx, data: OpeningIn) -> tuple[list[dict], list[dict], dict]:
    """Return (clean rows, errors[{row, messages}], summary). Row numbers are 1-based data rows."""
    ar = data.kind == "AR"
    model = Customer if ar else Supplier
    label = "客户" if ar else "供应商"
    parties = {p.code: p for p in ctx.db.execute(select(model).where(model.tenant_id == ctx.tenant_id)).scalars()}
    existing = set(ctx.db.execute(
        select(OpeningBalance.customer_id if ar else OpeningBalance.supplier_id, OpeningBalance.ref_no)
        .where(OpeningBalance.tenant_id == ctx.tenant_id, OpeningBalance.kind == data.kind,
               OpeningBalance.voided_at.is_(None))).all())
    clean, errors, seen = [], [], set()
    new_parties: dict[str, str] = {}
    for n, r in enumerate(data.rows, start=1):
        errs: list[str] = []
        code = (r.party_code or "").strip()
        name = (r.party_name or "").strip()
        ref = (r.ref_no or "").strip()
        party = parties.get(code)
        if not code:
            errs.append(f"{label}编码必填")
        elif party is None:
            if data.create_missing and name:
                if new_parties.setdefault(code, name) != name:
                    errs.append(f"编码 {code} 在文件中对应多个名称")
            else:
                errs.append(f"{label}编码 {code} 不存在" + ("（勾选“自动创建”并填写名称可新建）" if not data.create_missing else "，需填写名称以新建"))
        elif name and name.replace(" ", "") != party.name.replace(" ", ""):
            errs.append(f"名称“{name}”与系统中 {code} 的名称“{party.name}”不一致")
        if not ref:
            errs.append("原单号必填（无明细时可填“期初余额”）")
        elif len(ref) > 40:
            errs.append("原单号最长40字符")
        amount = _dec(r.amount, "金额", errs)
        if amount is None and not any(e.startswith("金额") for e in errs):
            errs.append("金额必填")
        elif amount == 0:
            errs.append("金额不能为0")
        invoiced = _dec(r.invoiced_amount, "已开票金额", errs) or ZERO
        if amount and invoiced and ((invoiced > 0) != (amount > 0) or abs(invoiced) > abs(amount)):
            errs.append("已开票金额应与金额同号且不超过金额")
        bd = _date(r.biz_date, "单据日期", errs)
        if bd is None and not any(e.startswith("单据日期") for e in errs):
            errs.append("单据日期必填")
        elif bd and bd > biz_today():
            errs.append("单据日期不能晚于今天")
        dd = _date(r.due_date, "到期日", errs)
        key = (code, ref)
        if code and ref:
            if key in seen:
                errs.append(f"文件内重复：{code} / {ref}")
            seen.add(key)
            if party is not None and (party.id, ref) in existing:
                errs.append(f"原单号 {ref} 已导入过（如需更正请先作废原期初记录）")
        if errs:
            errors.append({"row": n, "messages": errs})
            continue
        terms = party.payment_terms_days if party else 30
        clean.append({"code": code, "name": name, "party": party, "ref_no": ref, "biz_date": bd,
                      "due_date": dd or bd + timedelta(days=terms), "amount": amount, "invoiced": invoiced,
                      "remark": (r.remark or "").strip()[:300] or None})
    total = sum((c["amount"] for c in clean), ZERO)
    summary = {
        "rows": len(data.rows), "valid_rows": len(clean), "error_rows": len(errors),
        "total": money(total), "debit": money(sum((c["amount"] for c in clean if c["amount"] > 0), ZERO)),
        "credit": money(sum((c["amount"] for c in clean if c["amount"] < 0), ZERO)),
        "parties": len({c["code"] for c in clean}), "new_parties": sorted(new_parties.items()),
    }
    return clean, errors, summary


def post(ctx: Ctx, data: OpeningIn, idem: str | None) -> tuple[OpeningBatch | None, list[dict], dict, bool]:
    if (existing := find_by_idem(ctx, OpeningBatch, idem)):
        return existing, [], {}, False
    clean, errors, summary = validate(ctx, data)
    if errors:
        return None, errors, summary, False
    ar = data.kind == "AR"
    # create missing parties first
    created_parties = {}
    for code, name in summary["new_parties"]:
        p = (Customer if ar else Supplier)(tenant_id=ctx.tenant_id, code=code, name=name)
        ctx.db.add(p)
        ctx.db.flush()
        created_parties[code] = p
        audit(ctx, "create", "customers" if ar else "suppliers", p.id, f"期初导入时新建{'客户' if ar else '供应商'}：{name}")
    batch = OpeningBatch(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "QC"), kind=data.kind,
                         source=data.source, line_count=len(clean), total_amount=summary["total"],
                         created_by=ctx.user.id, idempotency_key=idem)
    ctx.db.add(batch)
    ctx.db.flush()
    credits = []
    # debit rows first so carried-over advances (credits) can offset them in the same batch
    for c in sorted(clean, key=lambda x: (x["amount"] < 0, x["biz_date"])):
        party = c["party"] or created_parties[c["code"]]
        ob = OpeningBalance(tenant_id=ctx.tenant_id, batch_id=batch.id, kind=data.kind,
                            customer_id=party.id if ar else None, supplier_id=None if ar else party.id,
                            ref_no=c["ref_no"], biz_date=c["biz_date"], due_date=c["due_date"], amount=c["amount"],
                            invoiced_amount=c["invoiced"], remark=c["remark"], created_by=ctx.user.id)
        ctx.db.add(ob)
        ctx.db.flush()
        item = finance.create_open_item(ctx, kind=data.kind, customer_id=ob.customer_id, supplier_id=ob.supplier_id,
                                        source_type="opening", source_id=ob.id, doc_no=ob.ref_no, order_id=None,
                                        order_doc_no=None, biz_date=ob.biz_date, terms_days=0, amount=ob.amount)
        item.due_date = ob.due_date
        item.invoiced_amount = ob.invoiced_amount
        ob.item_id = item.id
        if ob.amount < 0:
            credits.append(item)
    applied = sum((finance.apply_credit(ctx, cr) for cr in credits), ZERO)
    from app.services.imports import record_batch
    record_batch(ctx, f"opening_{data.kind.lower()}", data.source, {"create_missing": data.create_missing},
                 len(data.rows), {"created": len(clean), "total_amount": summary["total"], "ref_doc_no": batch.doc_no},
                 None)
    audit(ctx, "import", "opening_balance", batch.id,
          f"导入期初{'应收' if ar else '应付'} {len(clean)} 条，合计 ¥{summary['total']}（预收/预付冲抵 ¥{applied}）",
          batch.doc_no, detail={"source": data.source, "parties": summary["parties"]})
    return batch, [], summary, True


def void_opening(ctx: Ctx, opening_id: int, reason: str) -> OpeningBalance:
    """Cancel a wrongly imported opening line: post a reversing open item and offset both, leaving balance unchanged
    by the original. Only allowed while the original item has no other settlement or invoicing."""
    reason = (reason or "").strip()
    if not reason:
        raise BizError("请填写作废原因")
    ob = get_owned(ctx, OpeningBalance, opening_id, "期初记录", lock=True)
    if ob.voided_at is not None:
        raise BizError("该期初记录已作废", 409)
    item = ctx.db.execute(select(OpenItem).where(OpenItem.id == ob.item_id).with_for_update()
                          .execution_options(populate_existing=True)).scalar_one()
    if item.settled_amount != 0:
        raise BizError("该期初单据已有收付款核销或贷项冲抵，请先作废相关收付款", 409)
    if item.invoiced_amount != ob.invoiced_amount:
        raise BizError("该期初单据已登记发票，请先作废发票登记", 409)
    today = biz_today()
    rev = finance.create_open_item(ctx, kind=ob.kind, customer_id=ob.customer_id, supplier_id=ob.supplier_id,
                                   source_type="opening_void", source_id=ob.id, doc_no=ob.ref_no, order_id=None,
                                   order_doc_no=None, biz_date=today, terms_days=0, amount=-ob.amount)
    rev.invoiced_amount = -ob.invoiced_amount
    pos, neg = (item, rev) if ob.amount > 0 else (rev, item)
    amt = abs(ob.amount)
    pos.settled_amount += amt
    neg.settled_amount -= amt
    ctx.db.add(Allocation(tenant_id=ctx.tenant_id, item_id=pos.id, credit_item_id=neg.id, amount=amt,
                          created_by=ctx.user.id))
    ob.reversal_item_id = rev.id
    ob.voided_at, ob.voided_by, ob.void_reason = datetime.now(timezone.utc), ctx.user.id, reason
    audit(ctx, "void", "opening_balance", ob.id, f"作废期初{'应收' if ob.kind == 'AR' else '应付'} {ob.ref_no} ¥{ob.amount}。原因：{reason}",
          ob.ref_no)
    return ob


def apply_open_credits(ctx: Ctx, kind: str, party_id: int) -> Decimal:
    """Offset all unused credit items (returns, carried-over advances) of a party against its open debit items."""
    col = OpenItem.customer_id if kind == "AR" else OpenItem.supplier_id
    get_owned(ctx, Customer if kind == "AR" else Supplier, party_id, "往来单位")
    credits = ctx.db.execute(
        select(OpenItem).where(OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == kind, col == party_id,
                               OpenItem.amount < 0, OpenItem.settled_amount > OpenItem.amount)
        .order_by(OpenItem.biz_date, OpenItem.id).with_for_update()).scalars().all()
    applied = sum((finance.apply_credit(ctx, cr) for cr in credits), ZERO)
    if applied:
        audit(ctx, "allocate", "open_items", party_id, f"贷项冲抵 ¥{applied}")
    return applied
