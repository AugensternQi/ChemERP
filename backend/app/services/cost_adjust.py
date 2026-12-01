"""费用补录: freight / handling / other costs recorded after a receipt or shipment was posted. See DECISIONS D-17.

Receipt: payable charges are allocated to the receipt lines (by amount or qty, like charges at receipt time).
For each line, the share belonging to goods still in stock revalues that batch (value-only movement); the share
belonging to goods already sold / returned is recognised at once as cost of goods sold (cogs_amount) on the
adjustment's date. It is attributed to a sales order where traceable (supplier direct shipments), otherwise it is a
period cost (shown in profit reports as "成本调整（未归属订单）").
Shipment: payable charges are outbound freight of the order; customer charges are freight income (AR items).
"""
from decimal import Decimal

from sqlalchemy import select

from app.deps import Ctx
from app.models import (CostAdjustment, CostAdjustmentLine, Customer, PurchaseOrder, PurchaseReceipt,
                        PurchaseReceiptLine, SalesOrder, SalesShipment, Supplier)
from app.numbers import ZERO, biz_today, money
from app.schemas.trade import CostAdjustIn
from app.services import inventory
from app.services.charges import allocate_to_lines, post_charges, post_customer_charges
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no


def create(ctx: Ctx, data: CostAdjustIn, idem: str | None) -> tuple[CostAdjustment, bool]:
    if (existing := find_by_idem(ctx, CostAdjustment, idem)):
        return existing, False
    if not data.charges and not data.customer_charges:
        raise BizError("请至少录入一项费用")
    d = data.biz_date or biz_today()
    if data.doc_type == "purchase_receipt":
        return _on_receipt(ctx, data, d, idem), True
    return _on_shipment(ctx, data, d, idem), True


def _new_doc(ctx: Ctx, data: CostAdjustIn, d, idem, src_doc_no: str, **kw) -> CostAdjustment:
    adj = CostAdjustment(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "FY", d), biz_date=d, doc_type=data.doc_type,
                         doc_id=data.doc_id, source_doc_no=src_doc_no, remark=data.remark, created_by=ctx.user.id,
                         idempotency_key=idem, total_amount=ZERO, customer_amount=ZERO, inventory_amount=ZERO,
                         cogs_amount=ZERO, **kw)
    ctx.db.add(adj)
    ctx.db.flush()
    return adj


def _on_receipt(ctx: Ctx, data: CostAdjustIn, d, idem) -> CostAdjustment:
    if data.customer_charges:
        raise BizError("入库单的补录费用不能向客户收取")
    rc = get_owned(ctx, PurchaseReceipt, data.doc_id, "采购入库单")
    po = get_owned(ctx, PurchaseOrder, rc.order_id, "采购订单", lock=True)  # lock order: order -> lines -> balances
    if d < rc.biz_date:
        raise BizError("补录日期不能早于入库日期")
    rlines = ctx.db.execute(select(PurchaseReceiptLine).where(PurchaseReceiptLine.receipt_id == rc.id)
                            .order_by(PurchaseReceiptLine.id).with_for_update()
                            .execution_options(populate_existing=True)).scalars().all()
    # direct shipment: the paired sales shipment's order carries the cost
    paired = ctx.db.execute(select(SalesShipment).where(SalesShipment.tenant_id == ctx.tenant_id,
                                                        SalesShipment.direct_receipt_id == rc.id)).scalar_one_or_none()
    so_id = paired.order_id if paired else None
    adj = _new_doc(ctx, data, d, idem, rc.doc_no, purchase_order_id=po.id, sales_order_id=so_id)
    charges = post_charges(ctx, doc_type="cost_adjustment", doc=adj, charges=data.charges,
                           default_supplier_id=po.supplier_id, order_id=po.id, order_doc_no=po.doc_no, biz_date=d,
                           allocatable=True)
    sup = ctx.db.get(Supplier, rc.supplier_id)
    inv_total = cogs_total = ZERO
    for rl, share in sorted(zip(rlines, allocate_to_lines(charges, rlines)), key=lambda x: (x[0].product_id, x[0].batch_no)):
        if share == 0:
            continue
        bal = inventory.lock_balance(ctx, rc.warehouse_id, rl.product_id, rl.batch_no)
        net_in = rl.qty - rl.returned_qty
        in_stock = min(bal.qty if bal else ZERO, net_in)
        inv_part = share if in_stock == rl.qty else money(share * in_stock / rl.qty)
        cl = CostAdjustmentLine(tenant_id=ctx.tenant_id, adjustment_id=adj.id, receipt_line_id=rl.id,
                                product_id=rl.product_id, warehouse_id=rc.warehouse_id, batch_no=rl.batch_no,
                                amount=share, stock_qty=in_stock, inventory_amount=inv_part,
                                cogs_amount=share - inv_part, sales_order_id=so_id)
        ctx.db.add(cl)
        ctx.db.flush()
        if inv_part > 0:
            inventory.post_value(ctx, warehouse_id=rc.warehouse_id, product_id=rl.product_id, batch_no=rl.batch_no,
                                 amount=inv_part, source_type="cost_adjustment", source_id=adj.id,
                                 source_line_id=cl.id, doc_no=adj.doc_no, biz_date=d, partner_name=sup.name)
        inv_total += inv_part
        cogs_total += cl.cogs_amount
    adj.total_amount = money(sum((c.amount for c in charges), ZERO))
    adj.inventory_amount, adj.cogs_amount = inv_total, cogs_total
    audit(ctx, "post", "cost_adjustment", adj.id,
          f"费用补录（入库单 {rc.doc_no}）¥{adj.total_amount}：计入库存 ¥{inv_total}，计入销售成本 ¥{cogs_total}",
          adj.doc_no)
    return adj


def _on_shipment(ctx: Ctx, data: CostAdjustIn, d, idem) -> CostAdjustment:
    from app.services.sales import get_visible_order
    sh = get_owned(ctx, SalesShipment, data.doc_id, "销售出库单")
    so = get_visible_order(ctx, sh.order_id, lock=True)
    if d < sh.biz_date:
        raise BizError("补录日期不能早于出库日期")
    cust = ctx.db.get(Customer, sh.customer_id)
    adj = _new_doc(ctx, data, d, idem, sh.doc_no, sales_order_id=so.id)
    charges = post_charges(ctx, doc_type="cost_adjustment", doc=adj, charges=data.charges, default_supplier_id=None,
                           order_id=None, order_doc_no=so.doc_no, biz_date=d, allocatable=False)
    cch = post_customer_charges(ctx, doc_type="cost_adjustment", doc=adj, charges=data.customer_charges, customer=cust,
                                order_id=so.id, order_doc_no=so.doc_no, biz_date=d)
    adj.total_amount = money(sum((c.amount for c in charges), ZERO))
    adj.customer_amount = money(sum((c.amount for c in cch), ZERO))
    audit(ctx, "post", "cost_adjustment", adj.id,
          f"费用补录（出库单 {sh.doc_no}）运费等 ¥{adj.total_amount}，向客户收取 ¥{adj.customer_amount}", adj.doc_no)
    return adj


