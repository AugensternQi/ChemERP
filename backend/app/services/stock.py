"""Batch master, hard reservations (锁库), FEFO allocation, transfers (调拨), stock counts (盘点), batch trace.
See DECISIONS D-20.

Lock order everywhere: order row(s) -> document lines -> inventory balance rows (multi-row locks ordered by id).
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.deps import Ctx
from app.models import (InventoryBalance, InventoryBatch, Product, SalesOrder, SalesOrderLine, StockCount,
                        StockCountLine, StockReservation, StockTransfer, StockTransferLine, Warehouse)
from app.numbers import ZERO, biz_today, money, price, qty as q4
from app.services import inventory
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no

RESV_ACTIVE = StockReservation.released_at.is_(None)


# ------------------------------------------------------------------ batch master
def ensure_batch(ctx: Ctx, product_id: int, batch_no: str, *, supplier_id: int | None = None,
                 mfg_date: date | None = None, expiry_date: date | None = None) -> InventoryBatch | None:
    if not batch_no:
        return None
    ctx.db.execute(pg_insert(InventoryBatch).values(tenant_id=ctx.tenant_id, product_id=product_id, batch_no=batch_no,
                                                    status="normal")
                   .on_conflict_do_nothing(constraint="uq_inv_batch"))
    b = ctx.db.execute(select(InventoryBatch).where(InventoryBatch.tenant_id == ctx.tenant_id,
                                                    InventoryBatch.product_id == product_id,
                                                    InventoryBatch.batch_no == batch_no)
                       .execution_options(populate_existing=True)).scalar_one()
    if b.supplier_id is None and supplier_id:
        b.supplier_id = supplier_id
    if b.mfg_date is None and mfg_date:
        b.mfg_date = mfg_date
    if b.expiry_date is None:
        if expiry_date:
            b.expiry_date = expiry_date
        elif b.mfg_date:
            p = ctx.db.get(Product, product_id)
            if p.shelf_life_days:
                b.expiry_date = b.mfg_date + timedelta(days=p.shelf_life_days)
    return b


def batch_meta(ctx: Ctx, product_id: int) -> dict[str, InventoryBatch]:
    return {b.batch_no: b for b in ctx.db.execute(select(InventoryBatch).where(
        InventoryBatch.tenant_id == ctx.tenant_id, InventoryBatch.product_id == product_id)).scalars()}


def unsellable_reason(b: InventoryBatch | None, on: date) -> str | None:
    if b is None:
        return None
    if b.status == "hold":
        return f"批次 {b.batch_no} 已冻结（{b.hold_reason or '质量冻结'}）"
    if b.expiry_date and b.expiry_date < on:
        return f"批次 {b.batch_no} 已过期（有效期至 {b.expiry_date.isoformat()}）"
    return None


def set_hold(ctx: Ctx, batch_id: int, hold: bool, reason: str | None) -> InventoryBatch:
    b = get_owned(ctx, InventoryBatch, batch_id, "批次", lock=True)
    p = ctx.db.get(Product, b.product_id)
    if hold:
        if not (reason or "").strip():
            raise BizError("请填写冻结原因")
        b.status, b.hold_reason, b.held_at, b.held_by = "hold", reason.strip(), datetime.now(timezone.utc), ctx.user.id
        audit(ctx, "hold", "inventory_batch", b.id, f"冻结批次 {p.name} [{b.batch_no}]：{reason}")
    else:
        old = b.hold_reason
        b.status, b.hold_reason, b.held_at, b.held_by = "normal", None, None, None
        audit(ctx, "release", "inventory_batch", b.id, f"解冻批次 {p.name} [{b.batch_no}]" + (f"（原因：{reason}）" if reason else ""),
              detail={"previous_hold_reason": old})
    return b


# ------------------------------------------------------------------ reservations
def _lock_rows(ctx: Ctx, warehouse_id: int, product_id: int) -> list[InventoryBalance]:
    return ctx.db.execute(
        select(InventoryBalance).where(InventoryBalance.tenant_id == ctx.tenant_id,
                                       InventoryBalance.warehouse_id == warehouse_id,
                                       InventoryBalance.product_id == product_id)
        .order_by(InventoryBalance.id).with_for_update().execution_options(populate_existing=True)).scalars().all()


def reserved_by_others(ctx: Ctx, warehouse_id: int, product_id: int, exclude_line_id: int | None = None):
    """(per-batch reserved qty, generic reserved qty) of active reservations, excluding one sales line."""
    stmt = (select(StockReservation.batch_no, func.sum(StockReservation.qty - StockReservation.consumed_qty))
            .where(StockReservation.tenant_id == ctx.tenant_id, StockReservation.warehouse_id == warehouse_id,
                   StockReservation.product_id == product_id, RESV_ACTIVE)
            .group_by(StockReservation.batch_no))
    if exclude_line_id is not None:
        stmt = stmt.where(StockReservation.sales_order_line_id != exclude_line_id)
    per = {b: Decimal(q) for b, q in ctx.db.execute(stmt).all() if q}
    generic = per.pop("", ZERO)
    return per, generic


def _free_after(rows, per, generic, meta, on, picks: dict[str, Decimal] | None = None) -> Decimal:
    """Sellable stock left for generic reservations after batch-specific reservations and picks."""
    picks = picks or {}
    free = ZERO
    for r in rows:
        if unsellable_reason(meta.get(r.batch_no), on):
            continue
        free += max(r.qty - per.get(r.batch_no, ZERO) - picks.get(r.batch_no, ZERO), ZERO)
    return free - generic


def check_reservations_intact(ctx: Ctx, warehouse_id: int, product_id: int, exclude_line_id: int | None = None):
    """After an outbound posting: stock must still cover other lines' reservations."""
    per, generic = reserved_by_others(ctx, warehouse_id, product_id, exclude_line_id)
    if not per and not generic:
        return
    rows = _lock_rows(ctx, warehouse_id, product_id)
    by_batch = {r.batch_no: r.qty for r in rows}
    for b, q in per.items():
        if by_batch.get(b, ZERO) < q:
            raise BizError(f"批次 [{b}] 有 {q} 已被销售订单锁定，不能出库", 409)
    meta = batch_meta(ctx, product_id)
    if _free_after(rows, per, generic, meta, biz_today()) < 0:
        raise BizError(f"该仓库此商品有 {generic} 已被销售订单锁定，可用库存不足", 409)


def line_reserved(ctx: Ctx, line_id: int) -> Decimal:
    v = ctx.db.execute(select(func.coalesce(func.sum(StockReservation.qty - StockReservation.consumed_qty), 0))
                       .where(StockReservation.sales_order_line_id == line_id, RESV_ACTIVE)).scalar_one()
    return Decimal(v)


def reserve(ctx: Ctx, so: SalesOrder, line: SalesOrderLine, warehouse_id: int, batch_no: str, qty: Decimal,
            source: str = "manual", receipt_line_id: int | None = None, remark: str | None = None,
            cap: bool = False) -> StockReservation | None:
    """Create a hard reservation. cap=True reserves what is possible (auto allocation) instead of failing."""
    from app.services.trade_common import over_delivery_tolerance
    if so.status not in ("approved", "partial"):
        raise BizError("只有已审核、未完成的销售订单可以锁库", 409)
    wh = get_owned(ctx, Warehouse, warehouse_id, "仓库")
    if wh.is_virtual:
        raise BizError("虚拟仓不能锁库", 409)
    qty = q4(qty)
    tol = over_delivery_tolerance(ctx)
    room = line.qty * (1 + tol) - line.shipped_qty - line_reserved(ctx, line.id)
    if cap:
        qty = min(qty, room)
    if qty <= 0:
        if cap:
            return None
        raise BizError("锁库数量必须大于0")
    if qty > room:
        raise BizError(f"第{line.line_no}行最多还可锁库 {max(room, ZERO)}")
    rows = _lock_rows(ctx, wh.id, line.product_id)
    per, generic = reserved_by_others(ctx, wh.id, line.product_id)
    meta = batch_meta(ctx, line.product_id)
    on = biz_today()
    if batch_no:
        reason = unsellable_reason(meta.get(batch_no), on)
        if reason and not cap:
            raise BizError(reason, 409)
        have = next((r.qty for r in rows if r.batch_no == batch_no), ZERO) - per.get(batch_no, ZERO)
        if not reason:
            # batch-specific reservation must also leave enough for generic reservations
            have = min(have, _free_after(rows, per, generic, meta, on))
        else:
            have = ZERO
    else:
        have = _free_after(rows, per, generic, meta, on)
    if cap:
        qty = min(qty, max(have, ZERO))
        if qty <= 0:
            return None
    elif qty > have:
        raise BizError(f"可锁库存不足：可用 {max(have, ZERO)}，需要 {qty}", 409)
    r = StockReservation(tenant_id=ctx.tenant_id, sales_order_id=so.id, sales_order_line_id=line.id,
                         warehouse_id=wh.id, product_id=line.product_id, batch_no=batch_no, qty=qty,
                         consumed_qty=ZERO, source=source, receipt_line_id=receipt_line_id, remark=remark,
                         created_by=ctx.user.id)
    ctx.db.add(r)
    ctx.db.flush()
    p = ctx.db.get(Product, line.product_id)
    audit(ctx, "reserve", "sales_order", so.id,
          f"{'采购到货自动' if source == 'po_receipt' else ''}锁库 {p.name} {qty}{p.base_unit}"
          + (f" 批次[{batch_no}]" if batch_no else "") + f" @{wh.name}", so.doc_no)
    return r


def release(ctx: Ctx, r: StockReservation, reason: str) -> None:
    if r.released_at is None:
        r.released_at, r.released_by, r.release_reason = datetime.now(timezone.utc), ctx.user.id, reason


def release_for_order(ctx: Ctx, so: SalesOrder, reason: str) -> int:
    rs = ctx.db.execute(select(StockReservation).where(StockReservation.sales_order_id == so.id, RESV_ACTIVE)
                        .with_for_update()).scalars().all()
    for r in rs:
        release(ctx, r, reason)
    if rs:
        audit(ctx, "release", "sales_order", so.id, f"释放锁库 {len(rs)} 条：{reason}", so.doc_no)
    return len(rs)


def consume(ctx: Ctx, line: SalesOrderLine, warehouse_id: int, picks: list[tuple[str, Decimal]]) -> None:
    """A shipment of the line uses up its reservations in that warehouse: matching batches first, then generic."""
    rs = ctx.db.execute(select(StockReservation).where(
        StockReservation.sales_order_line_id == line.id, StockReservation.warehouse_id == warehouse_id, RESV_ACTIVE)
        .order_by(StockReservation.id).with_for_update().execution_options(populate_existing=True)).scalars().all()
    if not rs:
        return
    left = {}
    for b, q in picks:
        left[b] = left.get(b, ZERO) + q
    for r in [r for r in rs if r.batch_no] + [r for r in rs if not r.batch_no]:
        open_q = r.qty - r.consumed_qty
        if r.batch_no:
            take = min(open_q, left.get(r.batch_no, ZERO))
            left[r.batch_no] = left.get(r.batch_no, ZERO) - take
        else:
            total = sum(left.values(), ZERO)
            take = min(open_q, total)
            rem = take
            for b in list(left):
                t = min(left[b], rem)
                left[b] -= t
                rem -= t
        r.consumed_qty += take
        if r.consumed_qty >= r.qty:
            release(ctx, r, "已出库")


# ------------------------------------------------------------------ allocation for sales
def allocate_for_sale(ctx: Ctx, warehouse_id: int, line: SalesOrderLine, qty: Decimal, on: date,
                      batch_no: str | None) -> list[tuple[str, Decimal]]:
    """Pick batches for a sales shipment: skips held/expired batches and stock reserved for other lines; uses this
    line's own reserved batches first, then FEFO (earliest expiry, then first-in)."""
    rows = _lock_rows(ctx, warehouse_id, line.product_id)
    meta = batch_meta(ctx, line.product_id)
    per, generic = reserved_by_others(ctx, warehouse_id, line.product_id, exclude_line_id=line.id)
    p = ctx.db.get(Product, line.product_id)
    if batch_no:
        reason = unsellable_reason(meta.get(batch_no), on)
        if reason:
            raise BizError(f"{p.name}：{reason}，不能销售出库", 409)
        have = next((r.qty for r in rows if r.batch_no == batch_no), ZERO)
        if have - per.get(batch_no, ZERO) < qty:
            locked = per.get(batch_no, ZERO)
            raise BizError(f"库存不足：{p.name} 批次[{batch_no}] 可用 {have - locked}" + (f"（另有 {locked} 已锁定）" if locked else "")
                           + f"，需要 {qty}", 409)
        picks = [(batch_no, qty)]
    else:
        own = {r.batch_no for r in ctx.db.execute(select(StockReservation).where(
            StockReservation.sales_order_line_id == line.id, StockReservation.warehouse_id == warehouse_id,
            StockReservation.batch_no != "", RESV_ACTIVE)).scalars()}
        far = date.max

        def key(r):
            m = meta.get(r.batch_no)
            return (0 if r.batch_no in own else 1, (m.expiry_date if m and m.expiry_date else far),
                    r.first_in_date or date.min, r.id)
        remaining, picks, blocked = qty, [], []
        for r in sorted(rows, key=key):
            if remaining <= 0:
                break
            if r.qty <= 0:
                continue
            if (why := unsellable_reason(meta.get(r.batch_no), on)):
                blocked.append(why)
                continue
            take = min(r.qty - per.get(r.batch_no, ZERO), remaining)
            if take > 0:
                picks.append((r.batch_no, take))
                remaining -= take
        if remaining > 0:
            avail = qty - remaining
            msg = f"库存不足：{p.name} 可销售 {avail}，需要 {qty}"
            if per or generic:
                msg += "（部分库存已被其他订单锁定）"
            if blocked:
                msg += "；" + "；".join(blocked[:3])
            raise BizError(msg, 409)
    taken: dict[str, Decimal] = {}
    for b, q in picks:
        taken[b] = taken.get(b, ZERO) + q
    if generic and _free_after(rows, per, generic, meta, on, taken) < 0:
        raise BizError(f"库存不足：{p.name} 有 {generic} 已被其他销售订单锁定", 409)
    return picks


# ------------------------------------------------------------------ transfers
def create_transfer(ctx: Ctx, data, idem: str | None) -> tuple[StockTransfer, bool]:
    if (existing := find_by_idem(ctx, StockTransfer, idem)):
        return existing, False
    src = get_owned(ctx, Warehouse, data.from_warehouse_id, "调出仓库")
    dst = get_owned(ctx, Warehouse, data.to_warehouse_id, "调入仓库")
    if src.id == dst.id:
        raise BizError("调出与调入仓库不能相同")
    if src.is_virtual or dst.is_virtual:
        raise BizError("虚拟仓不能调拨", 409)
    if not dst.is_active:
        raise BizError("调入仓库已停用")
    d = data.biz_date or biz_today()
    t = StockTransfer(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "DB", d), biz_date=d, from_warehouse_id=src.id,
                      to_warehouse_id=dst.id, remark=data.remark, created_by=ctx.user.id, idempotency_key=idem,
                      total_amount=ZERO)
    ctx.db.add(t)
    ctx.db.flush()
    total = ZERO
    products = set()
    for li in sorted(data.lines, key=lambda x: (x.product_id, x.batch_no or "")):
        p = get_owned(ctx, Product, li.product_id, "商品")
        qty = q4(li.qty)
        picks = [((li.batch_no or "").strip(), qty)] if li.batch_no is not None else \
            inventory.fifo_allocate(ctx, src.id, p.id, qty)
        for b, bq in picks:
            tl = StockTransferLine(tenant_id=ctx.tenant_id, transfer_id=t.id, product_id=p.id, batch_no=b, qty=bq)
            ctx.db.add(tl)
            ctx.db.flush()
            out = inventory.post_out(ctx, warehouse_id=src.id, product_id=p.id, batch_no=b, qty=bq,
                                     move_type="transfer_out", source_type="stock_transfer_out", source_id=t.id,
                                     source_line_id=tl.id, doc_no=t.doc_no, biz_date=d, partner_name=dst.name)
            tl.amount = -out.amount
            inventory.post_in(ctx, warehouse_id=dst.id, product_id=p.id, batch_no=b, qty=bq, amount=tl.amount,
                              move_type="transfer_in", source_type="stock_transfer_in", source_id=t.id,
                              source_line_id=tl.id, doc_no=t.doc_no, biz_date=d, partner_name=src.name)
            total += tl.amount
        products.add(p.id)
    for pid in sorted(products):
        check_reservations_intact(ctx, src.id, pid)
    t.total_amount = money(total)
    audit(ctx, "post", "stock_transfer", t.id, f"库存调拨 {src.name} → {dst.name}", t.doc_no)
    return t, True


# ------------------------------------------------------------------ stock counts
def create_count(ctx: Ctx, data, idem: str | None) -> tuple[StockCount, bool]:
    if (existing := find_by_idem(ctx, StockCount, idem)):
        return existing, False
    wh = get_owned(ctx, Warehouse, data.warehouse_id, "仓库")
    if wh.is_virtual:
        raise BizError("虚拟仓不能盘点", 409)
    d = data.count_date or biz_today()
    c = StockCount(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "PD", d), warehouse_id=wh.id, count_date=d,
                   status="draft", remark=data.remark, created_by=ctx.user.id, idempotency_key=idem,
                   gain_amount=ZERO, loss_amount=ZERO)
    stmt = (select(InventoryBalance).where(InventoryBalance.tenant_id == ctx.tenant_id,
                                           InventoryBalance.warehouse_id == wh.id, InventoryBalance.qty > 0)
            .order_by(InventoryBalance.product_id, InventoryBalance.batch_no))
    if data.product_ids:
        stmt = stmt.where(InventoryBalance.product_id.in_(data.product_ids))
    if data.category_id:
        stmt = stmt.join(Product, Product.id == InventoryBalance.product_id).where(Product.category_id == data.category_id)
    for b in ctx.db.execute(stmt).scalars():
        c.lines.append(StockCountLine(tenant_id=ctx.tenant_id, product_id=b.product_id, batch_no=b.batch_no,
                                      book_qty=b.qty))
    ctx.db.add(c)
    ctx.db.flush()
    audit(ctx, "create", "stock_count", c.id, f"新建盘点单 {wh.name}（{len(c.lines)} 行）", c.doc_no)
    return c, True


def update_count(ctx: Ctx, count_id: int, data) -> StockCount:
    c = get_owned(ctx, StockCount, count_id, "盘点单", lock=True)
    if c.status != "draft":
        raise BizError("盘点单已过账或已作废，不能修改", 409)
    by_key = {(l.product_id, l.batch_no): l for l in c.lines}
    for li in data.lines:
        key = (li.product_id, (li.batch_no or "").strip())
        line = by_key.get(key)
        if line is None:
            get_owned(ctx, Product, li.product_id, "商品")
            line = StockCountLine(tenant_id=ctx.tenant_id, product_id=key[0], batch_no=key[1], book_qty=ZERO)
            c.lines.append(line)
            by_key[key] = line
        line.counted_qty = None if li.counted_qty is None else q4(li.counted_qty)
        line.remark = li.remark
    if data.remark is not None:
        c.remark = data.remark
    return c


def post_count(ctx: Ctx, count_id: int) -> StockCount:
    c = get_owned(ctx, StockCount, count_id, "盘点单", lock=True)
    if c.status != "draft":
        raise BizError("盘点单已过账或已作废", 409)
    counted = [l for l in c.lines if l.counted_qty is not None]
    if not counted:
        raise BizError("请先录入实盘数量")
    wh = ctx.db.get(Warehouse, c.warehouse_id)
    d = biz_today() if c.count_date > biz_today() else c.count_date
    gain = loss = ZERO
    for l in sorted(counted, key=lambda x: (x.product_id, x.batch_no)):
        bal = inventory.lock_balance(ctx, wh.id, l.product_id, l.batch_no)
        book = bal.qty if bal else ZERO
        l.posted_book_qty = book
        l.diff_qty = l.counted_qty - book
        common = dict(warehouse_id=wh.id, product_id=l.product_id, batch_no=l.batch_no, source_type="stock_count",
                      source_id=c.id, source_line_id=l.id, doc_no=c.doc_no, biz_date=d, partner_name="盘点")
        if l.diff_qty > 0:
            p = ctx.db.get(Product, l.product_id)
            unit = (bal.amount / bal.qty) if bal and bal.qty > 0 else (
                inventory.avg_unit_cost(ctx, p.id) or p.purchase_price or ZERO)
            l.amount = money(l.diff_qty * unit)
            inventory.post_in(ctx, qty=l.diff_qty, amount=l.amount, move_type="count_in", **common)
            ensure_batch(ctx, l.product_id, l.batch_no)
            gain += l.amount
        elif l.diff_qty < 0:
            mov = inventory.post_out(ctx, qty=-l.diff_qty, move_type="count_out", **common)
            l.amount = mov.amount
            loss += -mov.amount
        else:
            l.amount = ZERO
    c.status, c.posted_by, c.posted_at = "posted", ctx.user.id, datetime.now(timezone.utc)
    c.gain_amount, c.loss_amount = money(gain), money(loss)
    changed = sum(1 for l in counted if l.posted_book_qty != l.book_qty)
    audit(ctx, "post", "stock_count", c.id, f"盘点过账 {wh.name}：盘盈 ¥{c.gain_amount}，盘亏 ¥{c.loss_amount}"
          + (f"；{changed} 行账面数在盘点期间有变动，按过账时账面计算差异" if changed else ""), c.doc_no)
    return c


def cancel_count(ctx: Ctx, count_id: int) -> StockCount:
    c = get_owned(ctx, StockCount, count_id, "盘点单", lock=True)
    if c.status != "draft":
        raise BizError("只有草稿盘点单可以作废", 409)
    c.status = "cancelled"
    audit(ctx, "cancel", "stock_count", c.id, "作废盘点单", c.doc_no)
    return c


