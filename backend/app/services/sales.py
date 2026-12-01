from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select

from app.deps import Ctx
from app.models import (Allocation, Customer, OpenItem, Product, SalesOrder, SalesOrderLine, SalesReturn,
                        SalesReturnLine, SalesShipment, SalesShipmentLine, Tenant, User, Warehouse)
from app.numbers import ZERO, D, biz_today, line_amount, money, price, qty as q4
from app.schemas.trade import ReturnIn, SalesOrderIn, ShipmentIn
from app.services import finance, inventory, stock
from app.services.charges import post_charges, post_customer_charges
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no
from app.services.trade_common import (build_line_values, check_products, check_tolerance, fulfil_status,
                                       settle_qty_for, split_amounts, tolerance, value_of)


def visible_filter(ctx: Ctx, stmt):
    """Record-level access: without sales:read_all a user sees only own orders (salesperson or creator)."""
    if ctx.can("sales:read_all"):
        return stmt
    return stmt.where((SalesOrder.salesperson_id == ctx.user.id) | (SalesOrder.created_by == ctx.user.id))


def get_visible_order(ctx: Ctx, so_id: int, lock: bool = False) -> SalesOrder:
    so = get_owned(ctx, SalesOrder, so_id, "销售订单", lock=lock)
    if not ctx.can("sales:read_all") and ctx.user.id not in (so.salesperson_id, so.created_by):
        raise BizError("销售订单不存在", 404)
    return so


def _ref_cost(ctx: Ctx, p: Product) -> Decimal:
    return inventory.avg_unit_cost(ctx, p.id) or p.purchase_price or ZERO


def _fill_lines(ctx: Ctx, so: SalesOrder, data: SalesOrderIn):
    products = check_products(ctx, [l.product_id for l in data.lines])
    so.lines.clear()
    total = exp_cost = ZERO
    for i, l in enumerate(data.lines, 1):
        v = build_line_values(ctx, products[l.product_id], l)
        rc = price(_ref_cost(ctx, products[l.product_id]))
        so.lines.append(SalesOrderLine(tenant_id=ctx.tenant_id, line_no=i, product_id=l.product_id,
                                       ref_unit_cost=rc, remark=l.remark, **v))
        total += v["amount"]
        exp_cost += line_amount(v["qty"], rc)
    so.total_amount, so.expected_cost = money(total), money(exp_cost)


def _salesperson(ctx: Ctx, cust: Customer, sp_id: int | None) -> int:
    if sp_id:
        return get_owned(ctx, User, sp_id, "业务员").id
    return cust.salesperson_id or ctx.user.id


def create_order(ctx: Ctx, data: SalesOrderIn, idem: str | None) -> tuple[SalesOrder, bool]:
    if (existing := find_by_idem(ctx, SalesOrder, idem)):
        return existing, False
    cust = get_owned(ctx, Customer, data.customer_id, "客户")
    if not cust.is_active:
        raise BizError("客户已停用")
    d = data.order_date or biz_today()
    so = SalesOrder(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "SO", d), customer_id=cust.id,
                    salesperson_id=_salesperson(ctx, cust, data.salesperson_id), order_date=d,
                    delivery_date=data.delivery_date, delivery_address=data.delivery_address or cust.delivery_address,
                    remark=data.remark, status="draft", created_by=ctx.user.id, idempotency_key=idem)
    _fill_lines(ctx, so, data)
    from app.services.commercial import check_order_contract
    so.contract_id = getattr(check_order_contract(ctx, data.contract_id, "sales", cust.id), "id", None)
    ctx.db.add(so)
    ctx.db.flush()
    audit(ctx, "create", "sales_order", so.id, f"新建销售订单 {cust.name} ¥{so.total_amount}", so.doc_no)
    return so, True


def update_order(ctx: Ctx, so_id: int, data: SalesOrderIn) -> SalesOrder:
    so = get_visible_order(ctx, so_id, lock=True)
    if so.status != "draft":
        raise BizError("只有草稿状态的订单可以修改", 409)
    cust = get_owned(ctx, Customer, data.customer_id, "客户")
    so.customer_id = cust.id
    so.salesperson_id = _salesperson(ctx, cust, data.salesperson_id)
    so.delivery_date, so.delivery_address, so.remark = data.delivery_date, data.delivery_address, data.remark
    if data.order_date:
        so.order_date = data.order_date
    _fill_lines(ctx, so, data)
    from app.services.commercial import check_order_contract
    so.contract_id = getattr(check_order_contract(ctx, data.contract_id, "sales", cust.id), "id", None)
    audit(ctx, "update", "sales_order", so.id, f"修改销售订单 ¥{so.total_amount}", so.doc_no)
    return so


def customer_exposure(ctx: Ctx, customer_id: int) -> Decimal:
    """Receivable balance + unshipped value of approved orders (credit exposure)."""
    bal = finance.party_balance(ctx, "AR", customer_id)["balance"]
    unshipped = ctx.db.execute(
        select(func.coalesce(func.sum((SalesOrderLine.qty - SalesOrderLine.shipped_qty) * SalesOrderLine.amount
                                      / SalesOrderLine.qty), 0))
        .join(SalesOrder, SalesOrder.id == SalesOrderLine.order_id)
        .where(SalesOrder.tenant_id == ctx.tenant_id, SalesOrder.customer_id == customer_id,
               SalesOrder.status.in_(("approved", "partial")), SalesOrderLine.shipped_qty < SalesOrderLine.qty)
    ).scalar_one()
    return money(bal + D(unshipped))


def transition(ctx: Ctx, so_id: int, action: str) -> SalesOrder:
    so = get_visible_order(ctx, so_id, lock=True)
    allowed = {"approve": ({"draft"}, "approved", "审核"), "unapprove": ({"approved"}, "draft", "反审核"),
               "cancel": ({"draft", "approved"}, "cancelled", "作废"), "close": ({"partial"}, "closed", "关闭")}
    src, dst, label = allowed[action]
    if so.status not in src:
        raise BizError(f"当前状态不能{label}", 409)
    if action in ("unapprove", "cancel") and any(l.shipped_qty > 0 for l in so.lines):
        raise BizError("已有出库记录，不能" + label, 409)
    if action == "approve":
        cust = ctx.db.execute(select(Customer).where(Customer.id == so.customer_id).with_for_update()).scalar_one()
        if cust.credit_limit and cust.credit_limit > 0:
            exposure = customer_exposure(ctx, cust.id) + so.total_amount
            if exposure > cust.credit_limit and not ctx.can("credit:override"):
                raise BizError(f"超出信用额度：额度 ¥{cust.credit_limit}，审核后占用 ¥{exposure}。需总经理审核", 409)
            if exposure > cust.credit_limit:
                audit(ctx, "credit_override", "sales_order", so.id,
                      f"超信用额度审核：额度 ¥{cust.credit_limit}，占用 ¥{exposure}", so.doc_no)
        so.approved_by, so.approved_at = ctx.user.id, datetime.now(timezone.utc)
    if action in ("unapprove", "cancel", "close"):
        stock.release_for_order(ctx, so, f"订单{label}")
    so.status = dst
    audit(ctx, action, "sales_order", so.id, f"{label}销售订单", so.doc_no)
    return so


def ship(ctx: Ctx, so_id: int, data: ShipmentIn, idem: str | None,
         allow_virtual: bool = False) -> tuple[SalesShipment, bool]:
    if (existing := find_by_idem(ctx, SalesShipment, idem)):
        return existing, False
    so = get_visible_order(ctx, so_id, lock=True)
    if so.status not in ("approved", "partial"):
        raise BizError("订单未审核或已完成/关闭，不能出库", 409)
    wh = get_owned(ctx, Warehouse, data.warehouse_id, "仓库")
    if wh.is_virtual and not allow_virtual:
        raise BizError("虚拟仓（直发在途）不能直接出库，请在直发采购订单上做直发确认", 409)
    cust = ctx.db.get(Customer, so.customer_id)
    tol = tolerance(ctx, "shipment")
    olines = {l.id: l for l in so.lines}
    d = data.biz_date or biz_today()
    sh = SalesShipment(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "CK", d), order_id=so.id,
                       customer_id=so.customer_id, warehouse_id=wh.id, biz_date=d, remark=data.remark,
                       delivery_address=data.delivery_address or so.delivery_address, carrier=data.carrier,
                       vehicle_no=data.vehicle_no, driver=data.driver, created_by=ctx.user.id,
                       idempotency_key=idem, total_amount=ZERO, cost_amount=ZERO)
    ctx.db.add(sh)
    ctx.db.flush()
    total = cost = ZERO
    for li in sorted(data.lines, key=lambda x: x.order_line_id):
        ol = olines.get(li.order_line_id)
        if ol is None:
            raise BizError("出库明细不属于该订单")
        qty = q4(li.qty)
        check_tolerance(ol.qty, ol.shipped_qty, qty, tol.over, "出库", f"第{ol.line_no}行")
        settle = settle_qty_for(li, qty, tol, f"第{ol.line_no}行")
        batch = (li.batch_no or "").strip()
        picks = stock.allocate_for_sale(ctx, wh.id, ol, qty, d, batch or None)
        # split settled quantity and value across batch picks; last pick takes the remainders
        settles, acc = [], ZERO
        for k, (_, bq) in enumerate(picks):
            s_k = settle - acc if k == len(picks) - 1 else q4(settle * bq / qty)
            settles.append(s_k)
            acc += s_k
        amounts = split_amounts(value_of(ol, settle), settles)
        for (b, bq), s_k, amt in zip(picks, settles, amounts):
            sl = SalesShipmentLine(tenant_id=ctx.tenant_id, shipment_id=sh.id, order_line_id=ol.id,
                                   product_id=ol.product_id, batch_no=b, qty=bq, settle_qty=s_k,
                                   unit_price=ol.unit_price, amount=amt, cost_amount=ZERO)
            ctx.db.add(sl)
            ctx.db.flush()
            mov = inventory.post_out(ctx, warehouse_id=wh.id, product_id=ol.product_id, batch_no=b, qty=bq,
                                     move_type="sales_out", source_type="sales_shipment", source_id=sh.id,
                                     source_line_id=sl.id, doc_no=sh.doc_no, biz_date=d, partner_name=cust.name)
            sl.cost_amount = -mov.amount
            total += amt
            cost += sl.cost_amount
        ol.settled_qty += settle
        ol.shipped_qty += qty
        stock.consume(ctx, ol, wh.id, picks)
    sh.total_amount, sh.cost_amount = money(total), money(cost)
    charges = post_charges(ctx, doc_type="sales_shipment", doc=sh, charges=data.charges, default_supplier_id=None,
                           order_id=None, order_doc_no=so.doc_no, biz_date=d)
    sh.charge_amount = money(sum((c.amount for c in charges), ZERO))
    cch = post_customer_charges(ctx, doc_type="sales_shipment", doc=sh, charges=data.customer_charges, customer=cust,
                                order_id=so.id, order_doc_no=so.doc_no, biz_date=d)
    sh.customer_charge_amount = money(sum((c.amount for c in cch), ZERO))
    finance.create_open_item(ctx, kind="AR", customer_id=so.customer_id, source_type="sales_shipment",
                             source_id=sh.id, doc_no=sh.doc_no, order_id=so.id, order_doc_no=so.doc_no,
                             biz_date=d, terms_days=cust.payment_terms_days, amount=total)
    so.status = fulfil_status(so.lines, "shipped_qty")
    if so.status == "completed":
        stock.release_for_order(ctx, so, "订单已完成")
    audit(ctx, "post", "sales_shipment", sh.id, f"销售出库 {cust.name} ¥{sh.total_amount}（订单 {so.doc_no}）",
          sh.doc_no)
    return sh, True


def return_goods(ctx: Ctx, shipment_id: int, data: ReturnIn, idem: str | None) -> tuple[SalesReturn, bool]:
    if (existing := find_by_idem(ctx, SalesReturn, idem)):
        return existing, False
    sh = get_owned(ctx, SalesShipment, shipment_id, "销售出库单")
    so = get_visible_order(ctx, sh.order_id, lock=True)
    slines = {l.id: l for l in ctx.db.execute(
        select(SalesShipmentLine).where(SalesShipmentLine.shipment_id == sh.id).with_for_update()
        .execution_options(populate_existing=True)).scalars()}
    olines = {l.id: l for l in so.lines}
    cust = ctx.db.get(Customer, sh.customer_id)
    d = data.biz_date or biz_today()
    rt = SalesReturn(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "XT", d), shipment_id=sh.id, order_id=so.id,
                     customer_id=sh.customer_id, warehouse_id=sh.warehouse_id, biz_date=d, reason=data.reason,
                     created_by=ctx.user.id, idempotency_key=idem, total_amount=ZERO, cost_amount=ZERO)
    ctx.db.add(rt)
    ctx.db.flush()
    total = cost_total = ZERO
    for li in sorted(data.lines, key=lambda x: x.source_line_id):
        sl = slines.get(li.source_line_id)
        if sl is None:
            raise BizError("退货明细不属于该出库单")
        qty = q4(li.qty)
        if sl.returned_qty + qty > sl.qty:
            raise BizError(f"退货数量超过可退数量 {sl.qty - sl.returned_qty}")
        if sl.returned_qty + qty == sl.qty:
            prev_amt, prev_cost = ctx.db.execute(
                select(func.coalesce(func.sum(SalesReturnLine.amount), 0),
                       func.coalesce(func.sum(SalesReturnLine.cost_amount), 0))
                .where(SalesReturnLine.shipment_line_id == sl.id)).one()
            amt, cost = money(sl.amount - prev_amt), money(sl.cost_amount - prev_cost)
        else:
            amt, cost = money(sl.amount * qty / sl.qty), money(sl.cost_amount * qty / sl.qty)
        rtl = SalesReturnLine(tenant_id=ctx.tenant_id, return_id=rt.id, shipment_line_id=sl.id,
                              product_id=sl.product_id, batch_no=sl.batch_no, qty=qty, unit_price=sl.unit_price,
                              amount=amt, cost_amount=cost)
        ctx.db.add(rtl)
        ctx.db.flush()
        inventory.post_in(ctx, warehouse_id=sh.warehouse_id, product_id=sl.product_id, batch_no=sl.batch_no,
                          qty=qty, amount=cost, move_type="sales_return_in", source_type="sales_return",
                          source_id=rt.id, source_line_id=rtl.id, doc_no=rt.doc_no, biz_date=d,
                          partner_name=cust.name)
        sl.returned_qty += qty
        olines[sl.order_line_id].returned_qty += qty
        total += amt
        cost_total += cost
    rt.total_amount, rt.cost_amount = money(total), money(cost_total)
    credit = finance.create_open_item(ctx, kind="AR", customer_id=sh.customer_id, source_type="sales_return",
                                      source_id=rt.id, doc_no=rt.doc_no, order_id=so.id, order_doc_no=so.doc_no,
                                      biz_date=d, terms_days=0, amount=-total)
    finance.apply_credit(ctx, credit)
    audit(ctx, "post", "sales_return", rt.id, f"销售退货 {cust.name} ¥{rt.total_amount}（出库单 {sh.doc_no}）",
          rt.doc_no)
    return rt, True


def order_profit(ctx: Ctx, so: SalesOrder) -> dict:
    from app.services import profit as pf
    t = pf.totals(ctx, order_id=so.id)
    item_scope = (OpenItem.tenant_id == ctx.tenant_id, OpenItem.kind == "AR", OpenItem.order_id == so.id)
    outstanding = ctx.db.execute(
        select(func.coalesce(func.sum(OpenItem.amount - OpenItem.settled_amount), 0)).where(*item_scope)).scalar_one()
    received = ctx.db.execute(
        select(func.coalesce(func.sum(Allocation.amount), 0)).join(OpenItem, OpenItem.id == Allocation.item_id)
        .where(*item_scope, Allocation.payment_id.is_not(None), Allocation.reversed_at.is_(None))).scalar_one()
    invoiced, billed = ctx.db.execute(
        select(func.coalesce(func.sum(OpenItem.invoiced_amount), 0), func.coalesce(func.sum(OpenItem.amount), 0))
        .where(*item_scope)).one()
    ship_amt, = ctx.db.execute(select(func.coalesce(func.sum(SalesShipment.total_amount), 0))
                               .where(SalesShipment.order_id == so.id, SalesShipment.tenant_id == ctx.tenant_id)).one()
    exp_profit = so.total_amount - so.expected_cost
    t_settings = ctx.db.get(Tenant, ctx.tenant_id)
    threshold = D((t_settings.settings or {}).get("low_margin_threshold", "0.05"))
    margin = t["margin"]
    exp_margin = (exp_profit / so.total_amount) if so.total_amount > 0 else None
    return {
        "order_amount": so.total_amount, "expected_cost": so.expected_cost, "expected_profit": money(exp_profit),
        "expected_margin": None if exp_margin is None else round(exp_margin, 4),
        "shipped_amount": money(ship_amt), "returned_amount": money(D(ship_amt) - t["revenue"]),
        **t,
        "billed_amount": money(billed),  # goods + freight billed to the customer, net of returns
        "received_amount": money(received), "outstanding_amount": money(outstanding),
        "collection_rate": round(D(received) / D(billed), 4) if D(billed) > 0 else None,
        "invoiced_amount": money(invoiced), "uninvoiced_amount": money(D(billed) - D(invoiced)),
        "low_margin": (margin is not None and margin < threshold) or (exp_margin is not None and exp_margin < threshold),
        "low_margin_threshold": threshold,
    }
