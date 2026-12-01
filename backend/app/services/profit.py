"""Profit measures, kept deliberately separate (see DECISIONS D-18):

- spread (含税价差):        tax-inclusive goods revenue − tax-inclusive cost of goods (incl. late landed cost)
- gross_profit (确认毛利):   the same, ex-VAT (revenue and cost ÷ (1 + product VAT rate))
- contribution (运费后贡献): gross_profit + freight billed to customers − freight we pay, both ex-VAT
- cash collection (回款):    receipts actually allocated (not part of profit)

All amounts in the stock ledger and on documents are tax-inclusive (含税). Ex-VAT figures are derived for reporting
only, using the product's tax rate for goods and the tenant's freight_tax_rate for freight / late landed cost.
"""
from decimal import Decimal

from sqlalchemy import and_, func, literal, select, union_all

from app.deps import Ctx
from app.models import (CostAdjustment, CostAdjustmentLine, Product, SalesOrder, SalesReturn, SalesReturnLine,
                        SalesShipment, SalesShipmentLine)
from app.numbers import ZERO, D, money
from app.services.trade_common import tenant_settings


def goods_facts(ctx: Ctx):
    """Signed sales lines: shipments (+) and returns (−). Columns usable for any grouping."""
    sh = (select(SalesShipment.biz_date.label("biz_date"), SalesShipment.order_id.label("order_id"),
                 SalesShipment.customer_id.label("customer_id"), SalesOrder.salesperson_id.label("salesperson_id"),
                 SalesShipmentLine.product_id.label("product_id"), SalesShipment.warehouse_id.label("warehouse_id"),
                 literal("sales_shipment").label("doc_type"), SalesShipment.id.label("doc_id"),
                 SalesShipment.doc_no.label("doc_no"), SalesShipmentLine.qty.label("qty"),
                 SalesShipmentLine.amount.label("amount"), SalesShipmentLine.cost_amount.label("cost"),
                 Product.tax_rate.label("tax_rate"))
          .join(SalesShipment, SalesShipment.id == SalesShipmentLine.shipment_id)
          .join(SalesOrder, SalesOrder.id == SalesShipment.order_id)
          .join(Product, Product.id == SalesShipmentLine.product_id)
          .where(SalesShipment.tenant_id == ctx.tenant_id))
    rt = (select(SalesReturn.biz_date, SalesReturn.order_id, SalesReturn.customer_id, SalesOrder.salesperson_id,
                 SalesReturnLine.product_id, SalesReturn.warehouse_id, literal("sales_return"), SalesReturn.id,
                 SalesReturn.doc_no, -SalesReturnLine.qty, -SalesReturnLine.amount, -SalesReturnLine.cost_amount,
                 Product.tax_rate)
          .join(SalesReturn, SalesReturn.id == SalesReturnLine.return_id)
          .join(SalesOrder, SalesOrder.id == SalesReturn.order_id)
          .join(Product, Product.id == SalesReturnLine.product_id)
          .where(SalesReturn.tenant_id == ctx.tenant_id))
    return union_all(sh, rt).subquery("gf")


def charge_facts(ctx: Ctx):
    """Freight income / freight cost / late landed cost recognised in COGS. kind: income | freight | late_cogs."""
    so = SalesOrder
    sh_cost = (select(SalesShipment.biz_date.label("biz_date"), SalesShipment.order_id.label("order_id"),
                      SalesShipment.customer_id.label("customer_id"), so.salesperson_id.label("salesperson_id"),
                      literal("freight").label("kind"), literal("sales_shipment").label("doc_type"),
                      SalesShipment.id.label("doc_id"), SalesShipment.doc_no.label("doc_no"),
                      SalesShipment.charge_amount.label("amount"))
               .join(so, so.id == SalesShipment.order_id)
               .where(SalesShipment.tenant_id == ctx.tenant_id, SalesShipment.charge_amount != 0))
    sh_inc = (select(SalesShipment.biz_date, SalesShipment.order_id, SalesShipment.customer_id, so.salesperson_id,
                     literal("income"), literal("sales_shipment"), SalesShipment.id, SalesShipment.doc_no,
                     SalesShipment.customer_charge_amount)
              .join(so, so.id == SalesShipment.order_id)
              .where(SalesShipment.tenant_id == ctx.tenant_id, SalesShipment.customer_charge_amount != 0))
    ca = CostAdjustment
    ca_cost = (select(ca.biz_date, ca.sales_order_id, so.customer_id, so.salesperson_id, literal("freight"),
                      literal("cost_adjustment"), ca.id, ca.doc_no, ca.total_amount)
               .join(so, so.id == ca.sales_order_id)
               .where(ca.tenant_id == ctx.tenant_id, ca.doc_type == "sales_shipment", ca.total_amount != 0))
    ca_inc = (select(ca.biz_date, ca.sales_order_id, so.customer_id, so.salesperson_id, literal("income"),
                     literal("cost_adjustment"), ca.id, ca.doc_no, ca.customer_amount)
              .join(so, so.id == ca.sales_order_id)
              .where(ca.tenant_id == ctx.tenant_id, ca.doc_type == "sales_shipment", ca.customer_amount != 0))
    ca_cogs = (select(ca.biz_date, ca.sales_order_id, so.customer_id, so.salesperson_id, literal("late_cogs"),
                      literal("cost_adjustment"), ca.id, ca.doc_no, ca.cogs_amount)
               .outerjoin(so, so.id == ca.sales_order_id)
               .where(ca.tenant_id == ctx.tenant_id, ca.doc_type == "purchase_receipt", ca.cogs_amount != 0))
    return union_all(sh_cost, sh_inc, ca_cost, ca_inc, ca_cogs).subquery("cf")


def _net(amount_col, rate_col):
    return func.coalesce(func.sum(amount_col / (1 + rate_col)), 0)


def totals(ctx: Ctx, *, order_id: int | None = None, date_from=None, date_to=None, customer_id: int | None = None,
           salesperson_id: int | None = None, product_id: int | None = None) -> dict:
    gf, cf = goods_facts(ctx), charge_facts(ctx)
    gw, cw = [], []
    for col, val in (("order_id", order_id), ("customer_id", customer_id), ("salesperson_id", salesperson_id)):
        if val is not None:
            gw.append(gf.c[col] == val)
            cw.append(cf.c[col] == val)
    if product_id is not None:
        gw.append(gf.c.product_id == product_id)
        cw.append(literal(False))  # charges are not product-specific
    if date_from:
        gw.append(gf.c.biz_date >= date_from)
        cw.append(cf.c.biz_date >= date_from)
    if date_to:
        gw.append(gf.c.biz_date <= date_to)
        cw.append(cf.c.biz_date <= date_to)
    g = ctx.db.execute(select(func.coalesce(func.sum(gf.c.amount), 0), func.coalesce(func.sum(gf.c.cost), 0),
                              _net(gf.c.amount, gf.c.tax_rate), _net(gf.c.cost, gf.c.tax_rate))
                       .where(and_(True, *gw))).one()
    c = dict(ctx.db.execute(select(cf.c.kind, func.sum(cf.c.amount)).where(and_(True, *cw))
                            .group_by(cf.c.kind)).all())
    return compose(ctx, revenue=g[0], cost=g[1], revenue_net=g[2], cost_net=g[3], income=c.get("income", 0),
                   freight=c.get("freight", 0), late_cogs=c.get("late_cogs", 0))


def compose(ctx: Ctx, *, revenue, cost, revenue_net, cost_net, income, freight, late_cogs, fr: Decimal | None = None) -> dict:
    fr = D(tenant_settings(ctx)["freight_tax_rate"]) if fr is None else fr
    revenue, cost, income, freight, late_cogs = (D(x) for x in (revenue, cost, income, freight, late_cogs))
    revenue_net, cost_net = D(revenue_net), D(cost_net)
    late_net = late_cogs / (1 + fr)
    gross = revenue_net - cost_net - late_net
    contribution = gross + income / (1 + fr) - freight / (1 + fr)
    return {
        "revenue": money(revenue), "revenue_net": money(revenue_net),
        "cost": money(cost), "cost_net": money(cost_net), "late_cost": money(late_cogs),
        "spread": money(revenue - cost - late_cogs),
        "gross_profit": money(gross),
        "margin": round(gross / revenue_net, 4) if revenue_net > 0 else None,
        "freight_income": money(income), "freight": money(freight),
        "contribution": money(contribution),
        "contribution_margin": round(contribution / revenue_net, 4) if revenue_net > 0 else None,
    }
