from app.deps import Ctx
from app.models import InventoryAdjustment, InventoryAdjustmentLine, Warehouse
from app.numbers import biz_today, line_amount, money, price, qty as q4
from app.schemas.trade import AdjustmentIn
from app.services import inventory
from app.services.common import BizError, audit, find_by_idem, get_owned, next_doc_no
from app.services.trade_common import check_products

REASON_LABELS = {"opening": "期初库存", "count": "盘点调整", "damage": "报损", "other": "其他调整"}


def create_adjustment(ctx: Ctx, data: AdjustmentIn, idem: str | None):
    if (existing := find_by_idem(ctx, InventoryAdjustment, idem)):
        return existing, False
    wh = get_owned(ctx, Warehouse, data.warehouse_id, "仓库")
    if wh.is_virtual:
        raise BizError("虚拟仓（直发在途）不能做库存调整", 409)
    products = check_products(ctx, [l.product_id for l in data.lines])
    d = data.biz_date or biz_today()
    adj = InventoryAdjustment(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "TZ", d), biz_date=d,
                              warehouse_id=wh.id, reason=data.reason, remark=data.remark, created_by=ctx.user.id,
                              idempotency_key=idem)
    ctx.db.add(adj)
    ctx.db.flush()
    for li in sorted(data.lines, key=lambda x: (x.product_id, x.batch_no)):
        qty = q4(li.qty)
        if qty == 0:
            raise BizError("调整数量不能为0")
        line = InventoryAdjustmentLine(tenant_id=ctx.tenant_id, adjustment_id=adj.id, product_id=li.product_id,
                                       batch_no=li.batch_no.strip(), qty=qty)
        ctx.db.add(line)
        ctx.db.flush()
        common = dict(warehouse_id=wh.id, product_id=li.product_id, batch_no=line.batch_no,
                      source_type="inventory_adjustment", source_id=adj.id, source_line_id=line.id,
                      doc_no=adj.doc_no, biz_date=d, partner_name=REASON_LABELS[data.reason])
        if qty > 0:
            p = products[li.product_id]
            unit_cost = li.unit_cost if li.unit_cost is not None else (
                inventory.avg_unit_cost(ctx, p.id) or p.purchase_price or 0)
            if li.amount is not None:  # explicit total value (e.g. opening stock valuation) wins over unit cost
                line.amount = money(li.amount)
                line.unit_cost = price(line.amount / qty)
            else:
                line.unit_cost = unit_cost
                line.amount = line_amount(qty, unit_cost)
            inventory.post_in(ctx, qty=qty, amount=line.amount, move_type="adjust_in", **common)
        else:
            mov = inventory.post_out(ctx, qty=-qty, move_type="adjust_out", **common)
            line.unit_cost, line.amount = mov.unit_cost, mov.amount
    audit(ctx, "post", "inventory_adjustment", adj.id, f"库存调整（{REASON_LABELS[data.reason]}）{wh.name}",
          adj.doc_no)
    return adj, True
