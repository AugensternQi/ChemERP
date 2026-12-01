"""Inventory posting. All stock changes go through post_in / post_out.

Rules (provisional, see DECISIONS D-06):
- Balances are kept per (warehouse, product, batch). Cost is tracked per batch row
  (moving average within a batch); outbound cost = proportional share of the batch value,
  and a full depletion takes the exact remaining value so no rounding residue remains.
- Negative stock is not allowed (DB check constraint + service check).
- Rows are locked with SELECT ... FOR UPDATE to serialize concurrent postings.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.deps import Ctx
from app.models import InventoryBalance, InventoryMovement, Product
from app.numbers import ZERO, money, price
from app.services.common import BizError


def _lock_balance(ctx: Ctx, warehouse_id: int, product_id: int, batch_no: str, create: bool = False):
    if create:
        ctx.db.execute(
            pg_insert(InventoryBalance)
            .values(tenant_id=ctx.tenant_id, warehouse_id=warehouse_id, product_id=product_id,
                    batch_no=batch_no, qty=ZERO, amount=ZERO)
            .on_conflict_do_nothing(constraint="uq_inv_bal_key")
        )
    return ctx.db.execute(
        select(InventoryBalance)
        .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBalance.warehouse_id == warehouse_id,
               InventoryBalance.product_id == product_id, InventoryBalance.batch_no == batch_no)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()


def post_in(ctx: Ctx, *, warehouse_id: int, product_id: int, batch_no: str, qty: Decimal, amount: Decimal,
            move_type: str, source_type: str, source_id: int, source_line_id: int, doc_no: str,
            biz_date: date, partner_name: str | None = None) -> InventoryMovement:
    if qty <= 0:
        raise BizError("入库数量必须大于0")
    amount = money(amount)
    if batch_no:
        from app.services.stock import ensure_batch
        ensure_batch(ctx, product_id, batch_no)
    bal = _lock_balance(ctx, warehouse_id, product_id, batch_no, create=True)
    if bal.qty == 0:
        bal.first_in_date = biz_date
    bal.qty += qty
    bal.amount += amount
    mov = InventoryMovement(
        tenant_id=ctx.tenant_id, warehouse_id=warehouse_id, product_id=product_id, batch_no=batch_no,
        move_type=move_type, qty=qty, unit_cost=price(amount / qty), amount=amount,
        balance_qty=bal.qty, balance_amount=bal.amount, source_type=source_type, source_id=source_id,
        source_line_id=source_line_id, doc_no=doc_no, biz_date=biz_date, partner_name=partner_name,
        created_by=ctx.user.id,
    )
    ctx.db.add(mov)
    return mov


def post_out(ctx: Ctx, *, warehouse_id: int, product_id: int, batch_no: str, qty: Decimal,
             move_type: str, source_type: str, source_id: int, source_line_id: int, doc_no: str,
             biz_date: date, partner_name: str | None = None) -> InventoryMovement:
    if qty <= 0:
        raise BizError("出库数量必须大于0")
    bal = _lock_balance(ctx, warehouse_id, product_id, batch_no)
    if bal is None or bal.qty < qty:
        p = ctx.db.get(Product, product_id)
        have = bal.qty if bal else ZERO
        batch_txt = f"批次[{batch_no}]" if batch_no else ""
        raise BizError(f"库存不足：{p.name if p else product_id}{batch_txt} 可用 {have}，需要 {qty}", 409)
    cost = bal.amount if qty == bal.qty else money(bal.amount * qty / bal.qty)
    bal.qty -= qty
    bal.amount -= cost
    mov = InventoryMovement(
        tenant_id=ctx.tenant_id, warehouse_id=warehouse_id, product_id=product_id, batch_no=batch_no,
        move_type=move_type, qty=-qty, unit_cost=price(cost / qty), amount=-cost,
        balance_qty=bal.qty, balance_amount=bal.amount, source_type=source_type, source_id=source_id,
        source_line_id=source_line_id, doc_no=doc_no, biz_date=biz_date, partner_name=partner_name,
        created_by=ctx.user.id,
    )
    ctx.db.add(mov)
    return mov


def post_value(ctx: Ctx, *, warehouse_id: int, product_id: int, batch_no: str, amount: Decimal, source_type: str,
               source_id: int, source_line_id: int, doc_no: str, biz_date: date,
               partner_name: str | None = None) -> InventoryMovement:
    """Value-only revaluation of a batch in stock (late landed cost). Requires the batch to have stock."""
    amount = money(amount)
    bal = _lock_balance(ctx, warehouse_id, product_id, batch_no)
    if bal is None or bal.qty <= 0:
        raise BizError("批次无库存，不能调整库存价值", 409)
    if bal.amount + amount < 0:
        raise BizError("调整后库存金额不能为负", 409)
    bal.amount += amount
    mov = InventoryMovement(
        tenant_id=ctx.tenant_id, warehouse_id=warehouse_id, product_id=product_id, batch_no=batch_no,
        move_type="cost_adjust", qty=ZERO, unit_cost=ZERO, amount=amount, balance_qty=bal.qty,
        balance_amount=bal.amount, source_type=source_type, source_id=source_id, source_line_id=source_line_id,
        doc_no=doc_no, biz_date=biz_date, partner_name=partner_name, created_by=ctx.user.id,
    )
    ctx.db.add(mov)
    return mov


def lock_balance(ctx: Ctx, warehouse_id: int, product_id: int, batch_no: str):
    return _lock_balance(ctx, warehouse_id, product_id, batch_no)


def fifo_allocate(ctx: Ctx, warehouse_id: int, product_id: int, qty: Decimal) -> list[tuple[str, Decimal]]:
    """Pick batches first-in-first-out for an outbound quantity. Locks candidate rows."""
    rows = ctx.db.execute(
        select(InventoryBalance)
        .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBalance.warehouse_id == warehouse_id,
               InventoryBalance.product_id == product_id, InventoryBalance.qty > 0)
        .order_by(InventoryBalance.id)  # lock in id order (deadlock-free with other multi-row locks)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalars().all()
    from datetime import date as _date
    rows = sorted(rows, key=lambda r: (r.first_in_date or _date.min, r.id))
    remaining, picks = qty, []
    for r in rows:
        if remaining <= 0:
            break
        take = min(r.qty, remaining)
        picks.append((r.batch_no, take))
        remaining -= take
    if remaining > 0:
        p = ctx.db.get(Product, product_id)
        avail = sum((r.qty for r in rows), ZERO)
        raise BizError(f"库存不足：{p.name if p else product_id} 可用 {avail}，需要 {qty}", 409)
    return picks


def avg_unit_cost(ctx: Ctx, product_id: int) -> Decimal | None:
    from sqlalchemy import func
    q, a = ctx.db.execute(
        select(func.coalesce(func.sum(InventoryBalance.qty), 0), func.coalesce(func.sum(InventoryBalance.amount), 0))
        .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBalance.product_id == product_id)
    ).one()
    if q and q > 0:
        return price(Decimal(a) / Decimal(q))
    return None
