from datetime import datetime, timezone

from sqlalchemy import func, select

from app.deps import Ctx
from app.models import (PurchaseOrder, PurchaseOrderLine, PurchaseReceipt, PurchaseReceiptLine, PurchaseReturn,
                        PurchaseReturnLine, Supplier, Warehouse)
from app.numbers import ZERO, biz_today, line_amount, money, qty as q4
from app.schemas.trade import PurchaseOrderIn, ReceiptIn, ReturnIn
from app.services import finance, inventory, stock
from app.services.charges import allocate_to_lines, post_charges
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no
from app.services.trade_common import (build_line_values, check_products, check_tolerance, fulfil_status,
                                       settle_qty_for, tolerance, value_of)


def _fill_lines(ctx: Ctx, po: PurchaseOrder, data: PurchaseOrderIn):
    products = check_products(ctx, [l.product_id for l in data.lines])
    po.lines.clear()
    total = ZERO
    for i, l in enumerate(data.lines, 1):
        v = build_line_values(ctx, products[l.product_id], l)
        po.lines.append(PurchaseOrderLine(tenant_id=ctx.tenant_id, line_no=i, product_id=l.product_id,
                                          remark=l.remark, **v))
        total += v["amount"]
    po.total_amount = money(total)


def create_order(ctx: Ctx, data: PurchaseOrderIn, idem: str | None) -> tuple[PurchaseOrder, bool]:
    if (existing := find_by_idem(ctx, PurchaseOrder, idem)):
        return existing, False
    sup = get_owned(ctx, Supplier, data.supplier_id, "供应商")
    d = data.order_date or biz_today()
    po = PurchaseOrder(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "PO", d), supplier_id=sup.id,
                       order_date=d, expected_date=data.expected_date, remark=data.remark, status="draft",
                       created_by=ctx.user.id, idempotency_key=idem)
    _fill_lines(ctx, po, data)
    from app.services.commercial import check_order_contract
    po.contract_id = getattr(check_order_contract(ctx, data.contract_id, "purchase", sup.id), "id", None)
    ctx.db.add(po)
    ctx.db.flush()
    audit(ctx, "create", "purchase_order", po.id, f"新建采购订单 {sup.name} ¥{po.total_amount}", po.doc_no)
    return po, True


def update_order(ctx: Ctx, po_id: int, data: PurchaseOrderIn) -> PurchaseOrder:
    po = get_owned(ctx, PurchaseOrder, po_id, "采购订单", lock=True)
    if po.status != "draft":
        raise BizError("只有草稿状态的订单可以修改", 409)
    sup = get_owned(ctx, Supplier, data.supplier_id, "供应商")
    po.supplier_id, po.expected_date, po.remark = sup.id, data.expected_date, data.remark
    if data.order_date:
        po.order_date = data.order_date
    _fill_lines(ctx, po, data)
    from app.services.commercial import check_order_contract
    po.contract_id = getattr(check_order_contract(ctx, data.contract_id, "purchase", sup.id), "id", None)
    audit(ctx, "update", "purchase_order", po.id, f"修改采购订单 ¥{po.total_amount}", po.doc_no)
    return po


def transition(ctx: Ctx, po_id: int, action: str) -> PurchaseOrder:
    po = get_owned(ctx, PurchaseOrder, po_id, "采购订单", lock=True)
    allowed = {"approve": ({"draft"}, "approved", "审核"), "unapprove": ({"approved"}, "draft", "反审核"),
               "cancel": ({"draft", "approved"}, "cancelled", "作废"), "close": ({"partial"}, "closed", "关闭")}
    src, dst, label = allowed[action]
    if po.status not in src:
        raise BizError(f"当前状态不能{label}", 409)
    if action in ("unapprove", "cancel") and any(l.received_qty > 0 for l in po.lines):
        raise BizError("已有入库记录，不能" + label, 409)
    po.status = dst
    if action == "approve":
        po.approved_by, po.approved_at = ctx.user.id, datetime.now(timezone.utc)
    audit(ctx, action, "purchase_order", po.id, f"{label}采购订单", po.doc_no)
    return po


def receive(ctx: Ctx, po_id: int, data: ReceiptIn, idem: str | None,
            allow_virtual: bool = False) -> tuple[PurchaseReceipt, bool]:
    if (existing := find_by_idem(ctx, PurchaseReceipt, idem)):
        return existing, False
    po = get_owned(ctx, PurchaseOrder, po_id, "采购订单", lock=True)
    if po.status not in ("approved", "partial"):
        raise BizError("订单未审核或已完成/关闭，不能入库", 409)
    wh = get_owned(ctx, Warehouse, data.warehouse_id, "仓库")
    if wh.is_virtual and not allow_virtual:
        raise BizError("虚拟仓（直发在途）不能直接入库，请使用直发确认", 409)
    sup = ctx.db.get(Supplier, po.supplier_id)
    # 以销定采: lock the linked sales order now (order rows before balance rows) to allocate arrivals to it
    linked_so = None
    if po.sales_order_id and not wh.is_virtual:
        from app.models import SalesOrder
        linked_so = get_owned(ctx, SalesOrder, po.sales_order_id, "销售订单", lock=True)
    tol = tolerance(ctx, "receipt")
    lines_by_id = {l.id: l for l in po.lines}
    d = data.biz_date or biz_today()
    rc = PurchaseReceipt(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "RK", d), order_id=po.id,
                         supplier_id=po.supplier_id, warehouse_id=wh.id, biz_date=d, remark=data.remark,
                         created_by=ctx.user.id, idempotency_key=idem, total_amount=ZERO)
    ctx.db.add(rc)
    ctx.db.flush()
    total = ZERO
    built: list[tuple[PurchaseReceiptLine, PurchaseOrderLine]] = []
    for li in sorted(data.lines, key=lambda x: x.order_line_id):
        ol = lines_by_id.get(li.order_line_id)
        if ol is None:
            raise BizError("入库明细不属于该订单")
        qty = q4(li.qty)
        check_tolerance(ol.qty, ol.received_qty, qty, tol.over, "入库", f"第{ol.line_no}行")
        settle = settle_qty_for(li, qty, tol, f"第{ol.line_no}行")
        amt = value_of(ol, settle)  # inventory is valued at what we pay for (settled quantity)
        rl = PurchaseReceiptLine(tenant_id=ctx.tenant_id, receipt_id=rc.id, order_line_id=ol.id,
                                 product_id=ol.product_id, batch_no=(li.batch_no or "").strip(), qty=qty,
                                 settle_qty=settle, unit_price=ol.unit_price, amount=amt, charge_amount=ZERO)
        ctx.db.add(rl)
        built.append((rl, ol))
        ol.received_qty += qty
        ol.settled_qty += settle
        total += amt
    ctx.db.flush()
    # freight / handling: payable to the carrier (default: goods supplier), allocated into inventory cost
    charges = post_charges(ctx, doc_type="purchase_receipt", doc=rc, charges=data.charges,
                           default_supplier_id=po.supplier_id, order_id=po.id, order_doc_no=po.doc_no, biz_date=d)
    for (rl, _), share in zip(built, allocate_to_lines(charges, [b[0] for b in built])):
        rl.charge_amount = share
    rc.charge_amount = money(sum((c.amount for c in charges), ZERO))
    dates = {li.order_line_id: li for li in data.lines}
    for rl, ol in built:
        inventory.post_in(ctx, warehouse_id=wh.id, product_id=ol.product_id, batch_no=rl.batch_no, qty=rl.qty,
                          amount=rl.amount + rl.charge_amount, move_type="purchase_in", source_type="purchase_receipt",
                          source_id=rc.id, source_line_id=rl.id, doc_no=rc.doc_no, biz_date=d, partner_name=sup.name)
        li = dates.get(ol.id)
        stock.ensure_batch(ctx, ol.product_id, rl.batch_no, supplier_id=po.supplier_id,
                           mfg_date=getattr(li, "mfg_date", None), expiry_date=getattr(li, "expiry_date", None))
    if linked_so is not None and linked_so.status in ("approved", "partial"):
        so_lines = {l.id: l for l in linked_so.lines}
        for rl, ol in built:
            sl = so_lines.get(ol.sales_order_line_id)
            if sl is not None:  # allocate arrivals of sales-linked purchases to their sales order line (锁库)
                stock.reserve(ctx, linked_so, sl, wh.id, rl.batch_no, rl.qty, source="po_receipt",
                              receipt_line_id=rl.id, remark=f"采购入库 {rc.doc_no}", cap=True)
    rc.total_amount = money(total)
    finance.create_open_item(ctx, kind="AP", supplier_id=po.supplier_id, source_type="purchase_receipt",
                             source_id=rc.id, doc_no=rc.doc_no, order_id=po.id, order_doc_no=po.doc_no,
                             biz_date=d, terms_days=sup.payment_terms_days, amount=total)
    po.status = fulfil_status(po.lines, "received_qty")
    audit(ctx, "post", "purchase_receipt", rc.id, f"采购入库 {sup.name} ¥{rc.total_amount}（订单 {po.doc_no}）"
          + (f"，费用 ¥{rc.charge_amount}" if rc.charge_amount else ""),
          rc.doc_no)
    return rc, True


def return_goods(ctx: Ctx, receipt_id: int, data: ReturnIn, idem: str | None) -> tuple[PurchaseReturn, bool]:
    if (existing := find_by_idem(ctx, PurchaseReturn, idem)):
        return existing, False
    rc = get_owned(ctx, PurchaseReceipt, receipt_id, "采购入库单")
    po = get_owned(ctx, PurchaseOrder, rc.order_id, "采购订单", lock=True)  # serializes per order
    rlines = {l.id: l for l in ctx.db.execute(
        select(PurchaseReceiptLine).where(PurchaseReceiptLine.receipt_id == rc.id).with_for_update()
        .execution_options(populate_existing=True)).scalars()}
    olines = {l.id: l for l in po.lines}
    sup = ctx.db.get(Supplier, rc.supplier_id)
    d = data.biz_date or biz_today()
    rt = PurchaseReturn(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "CT", d), receipt_id=rc.id,
                        order_id=po.id, supplier_id=rc.supplier_id, warehouse_id=rc.warehouse_id, biz_date=d,
                        reason=data.reason, created_by=ctx.user.id, idempotency_key=idem, total_amount=ZERO)
    ctx.db.add(rt)
    ctx.db.flush()
    total = ZERO
    for li in sorted(data.lines, key=lambda x: x.source_line_id):
        rl = rlines.get(li.source_line_id)
        if rl is None:
            raise BizError("退货明细不属于该入库单")
        qty = q4(li.qty)
        if rl.returned_qty + qty > rl.qty:
            raise BizError(f"退货数量超过可退数量 {rl.qty - rl.returned_qty}")
        if rl.returned_qty + qty == rl.qty:  # final return takes exact remainder -> no rounding drift
            prev = ctx.db.execute(select(func.coalesce(func.sum(PurchaseReturnLine.amount), 0))
                                  .where(PurchaseReturnLine.receipt_line_id == rl.id)).scalar_one()
            amt = money(rl.amount - prev)
        else:
            amt = money(rl.amount * qty / rl.qty)  # proportional to the receipt's settled value
        rtl = PurchaseReturnLine(tenant_id=ctx.tenant_id, return_id=rt.id, receipt_line_id=rl.id,
                                 product_id=rl.product_id, batch_no=rl.batch_no, qty=qty,
                                 unit_price=rl.unit_price, amount=amt, cost_amount=ZERO)
        ctx.db.add(rtl)
        ctx.db.flush()
        mov = inventory.post_out(ctx, warehouse_id=rc.warehouse_id, product_id=rl.product_id,
                                 batch_no=rl.batch_no, qty=qty, move_type="purchase_return_out",
                                 source_type="purchase_return", source_id=rt.id, source_line_id=rtl.id,
                                 doc_no=rt.doc_no, biz_date=d, partner_name=sup.name)
        rtl.cost_amount = -mov.amount
        stock.check_reservations_intact(ctx, rc.warehouse_id, rl.product_id)
        rl.returned_qty += qty
        olines[rl.order_line_id].returned_qty += qty
        total += amt
    rt.total_amount = money(total)
    credit = finance.create_open_item(ctx, kind="AP", supplier_id=rc.supplier_id, source_type="purchase_return",
                                      source_id=rt.id, doc_no=rt.doc_no, order_id=po.id, order_doc_no=po.doc_no,
                                      biz_date=d, terms_days=0, amount=-total)
    finance.apply_credit(ctx, credit)
    audit(ctx, "post", "purchase_return", rt.id, f"采购退货 {sup.name} ¥{rt.total_amount}（入库单 {rc.doc_no}）",
          rt.doc_no)
    return rt, True
