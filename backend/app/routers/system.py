from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app.db import get_db
from app.deps import Ctx, get_ctx, require
from app.models import (AuditLog, Customer, InventoryBalance, OpenItem, Payment, Product, PurchaseOrder,
                        SalesOrder, SalesReturn, SalesShipment, Supplier, Tenant, User, Warehouse)
from app.numbers import biz_today, money
from app.permissions import ROLE_LABELS
from app.routers.util import paginate
from app.security import create_token, verify_password
from app.serialize import row, ser
from app.services import sales as ss

router = APIRouter(prefix="/api", tags=["system"])


class LoginIn(BaseModel):
    tenant_code: str
    username: str
    password: str


def _me(ctx_user: User, perms: set[str], db) -> dict:
    t = db.get(Tenant, ctx_user.tenant_id)
    return {"id": ctx_user.id, "username": ctx_user.username, "display_name": ctx_user.display_name,
            "role": ctx_user.role, "role_label": ROLE_LABELS.get(ctx_user.role), "permissions": sorted(perms),
            "tenant": {"id": t.id, "code": t.code, "name": t.name}}


@router.post("/auth/login")
def login(data: LoginIn, db=Depends(get_db)):
    from app.permissions import permissions_for
    t = db.execute(select(Tenant).where(Tenant.code == data.tenant_code.strip())).scalar_one_or_none()
    u = None
    if t:
        u = db.execute(select(User).where(User.tenant_id == t.id, User.username == data.username.strip())
                       ).scalar_one_or_none()
    if not u or not verify_password(data.password, u.password_hash) or not u.is_active:
        raise HTTPException(401, "企业编码、用户名或密码错误")
    return {"token": create_token(u.id, u.tenant_id), "user": _me(u, permissions_for(u.role), db)}


@router.get("/auth/me")
def me(ctx: Ctx = Depends(get_ctx)):
    return _me(ctx.user, ctx.perms, ctx.db)


@router.get("/dashboard")
def dashboard(ctx: Ctx = Depends(require("dashboard:view"))):
    db, tid = ctx.db, ctx.tenant_id
    today = biz_today()
    month_start = today.replace(day=1)
    show_cost = ctx.can("cost:view")
    show_price = ctx.can("sales:price")
    show_profit = ctx.can("profit:view") and show_price
    show_fin = ctx.can("finance:read")
    from app.services import profit as pf

    p_month = pf.totals(ctx, date_from=month_start, date_to=today)
    p_30 = pf.totals(ctx, date_from=today - timedelta(days=29), date_to=today)
    rev_m, rev_30 = p_month["revenue"], p_30["revenue"]

    def balance(kind):
        items = db.execute(select(func.coalesce(func.sum(OpenItem.amount), 0))
                           .where(OpenItem.tenant_id == tid, OpenItem.kind == kind)).scalar_one()
        paid = db.execute(select(func.coalesce(func.sum(Payment.amount), 0))
                          .where(Payment.tenant_id == tid, Payment.voided_at.is_(None),
                                 Payment.kind == ("receipt" if kind == "AR" else "payment"))
                          ).scalar_one()
        return money(Decimal(items) - Decimal(paid))

    overdue = db.execute(select(func.coalesce(func.sum(OpenItem.amount - OpenItem.settled_amount), 0),
                                func.count(OpenItem.id))
                         .where(OpenItem.tenant_id == tid, OpenItem.kind == "AR", OpenItem.amount > 0,
                                OpenItem.settled_amount < OpenItem.amount, OpenItem.due_date < today)).one()
    inv_value = db.execute(select(func.coalesce(func.sum(InventoryBalance.amount), 0))
                           .join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
                           .where(InventoryBalance.tenant_id == tid, Warehouse.is_virtual.is_(False))).scalar_one()
    so_pending = db.execute(ss.visible_filter(ctx, select(func.count(SalesOrder.id)).where(
        SalesOrder.tenant_id == tid, SalesOrder.status.in_(("draft", "approved", "partial"))))).scalar_one()
    po_pending = db.execute(select(func.count(PurchaseOrder.id)).where(
        PurchaseOrder.tenant_id == tid, PurchaseOrder.status.in_(("draft", "approved", "partial")))).scalar_one()
    so_draft = db.execute(ss.visible_filter(ctx, select(func.count(SalesOrder.id)).where(
        SalesOrder.tenant_id == tid, SalesOrder.status == "draft"))).scalar_one()

    # 30-day daily trend (goods revenue; recognised gross profit ex-VAT)
    start = today - timedelta(days=29)
    gf = pf.goods_facts(ctx)
    daily = {d: (a, r, c) for d, a, r, c in db.execute(
        select(gf.c.biz_date, func.sum(gf.c.amount), func.sum(gf.c.amount / (1 + gf.c.tax_rate)),
               func.sum(gf.c.cost / (1 + gf.c.tax_rate)))
        .where(gf.c.biz_date >= start).group_by(gf.c.biz_date)).all()}
    trend = []
    for i in range(30):
        d = start + timedelta(days=i)
        a, rn, cn = daily.get(d, (0, 0, 0))
        pt = {"date": d.isoformat()}
        if show_price:
            pt["revenue"] = ser(money(a))
        if show_profit:
            pt["profit"] = ser(money(Decimal(rn) - Decimal(cn)))
        trend.append(pt)

    top_customers = [] if not show_price else [ser({"name": n, "amount": a}) for n, a in db.execute(
        select(Customer.name, func.sum(SalesShipment.total_amount).label("amt"))
        .join(Customer, Customer.id == SalesShipment.customer_id)
        .where(SalesShipment.tenant_id == tid, SalesShipment.biz_date >= today - timedelta(days=89))
        .group_by(Customer.name).order_by(func.sum(SalesShipment.total_amount).desc()).limit(5)).all()]

    bal = (select(InventoryBalance.product_id.label("pid"), func.sum(InventoryBalance.qty).label("qty"))
           .where(InventoryBalance.tenant_id == tid).group_by(InventoryBalance.product_id).subquery())
    low = db.execute(select(Product.id, Product.name, Product.min_stock, func.coalesce(bal.c.qty, 0))
                     .outerjoin(bal, bal.c.pid == Product.id)
                     .where(Product.tenant_id == tid, Product.is_active, Product.min_stock.is_not(None),
                            func.coalesce(bal.c.qty, 0) < Product.min_stock).limit(10)).all()
    expiring = db.execute(select(Supplier.id, Supplier.name, Supplier.license_expiry)
                          .where(Supplier.tenant_id == tid, Supplier.license_expiry.is_not(None),
                                 Supplier.license_expiry <= today + timedelta(days=60))
                          .order_by(Supplier.license_expiry).limit(10)).all()
    alerts = []
    for pid, name, mn, q in low:
        alerts.append({"type": "low_stock", "level": "warning", "text": f"{name} 库存 {money(q)}，低于安全库存 {money(mn)}",
                       "link": "/inventory?low=1"})
    if show_fin and overdue[1]:
        alerts.append({"type": "overdue", "level": "error",
                       "text": f"{overdue[1]} 笔应收已逾期，合计 ¥{money(overdue[0])}", "link": "/finance/receivables"})
    for sid, name, exp in expiring:
        alerts.append({"type": "license", "level": "warning" if exp >= today else "error",
                       "text": f"供应商 {name} 资质证照{'已过期' if exp < today else '即将到期'}（{exp.isoformat()}）",
                       "link": f"/suppliers?id={sid}"})

    acts = []
    if ctx.can("audit:view"):
        acts = [row(a) for a in db.execute(select(AuditLog).where(AuditLog.tenant_id == tid)
                                           .order_by(AuditLog.id.desc()).limit(10)).scalars()]
    uninvoiced = db.execute(select(func.coalesce(func.sum(OpenItem.amount - OpenItem.invoiced_amount), 0))
                            .where(OpenItem.tenant_id == tid, OpenItem.kind == "AR")).scalar_one()
    kpi = {"pending_sales_orders": so_pending, "draft_sales_orders": so_draft, "pending_purchase_orders": po_pending}
    if show_price:
        kpi.update({"sales_month": ser(rev_m), "sales_30d": ser(rev_30),
                    "freight_income_30d": ser(p_30["freight_income"])})
    if show_profit:
        kpi.update({"gross_profit_month": ser(p_month["gross_profit"]), "gross_profit_30d": ser(p_30["gross_profit"]),
                    "gross_margin_month": ser(p_month["margin"]), "gross_margin_30d": ser(p_30["margin"]),
                    "spread_30d": ser(p_30["spread"]), "contribution_30d": ser(p_30["contribution"]),
                    "revenue_net_30d": ser(p_30["revenue_net"])})
    if show_cost:
        kpi["inventory_value"] = ser(money(inv_value))
    if show_fin:
        kpi.update({"receivable": ser(balance("AR")), "payable": ser(balance("AP")),
                    "overdue_receivable": ser(money(overdue[0])), "overdue_count": overdue[1],
                    "uninvoiced_sales": ser(money(uninvoiced))})
    return {"kpi": kpi, "trend": trend, "top_customers": top_customers, "alerts": alerts, "activities": acts}


@router.get("/audit-logs")
def audit_logs(q: str | None = None, entity_type: str | None = None, page: int = 1, page_size: int = 50,
               ctx: Ctx = Depends(require("audit:view"))):
    stmt = select(AuditLog).where(AuditLog.tenant_id == ctx.tenant_id)
    if q:
        stmt = stmt.where(or_(AuditLog.summary.ilike(f"%{q}%"), AuditLog.doc_no.ilike(f"%{q}%"),
                              AuditLog.user_name.ilike(f"%{q}%")))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    rows, total = paginate(ctx, stmt, page, page_size, default_sort=[AuditLog.id.desc()])
    return {"items": [row(r[0]) for r in rows], "total": total}


@router.get("/search")
def global_search(q: str, ctx: Ctx = Depends(get_ctx)):
    """Global search across products, customers, suppliers and orders (permission-aware)."""
    q = q.strip()
    if not q:
        return {"items": []}
    like, tid, out = f"%{q}%", ctx.tenant_id, []
    if ctx.can("master:read"):
        for p in ctx.db.execute(select(Product).where(Product.tenant_id == tid, or_(
                Product.name.ilike(like), Product.code.ilike(like), Product.cas_no.ilike(like),
                Product.alias.ilike(like))).limit(6)).scalars():
            out.append({"type": "product", "id": p.id, "title": p.name,
                        "sub": " ".join(x for x in [p.code, p.cas_no and f"CAS {p.cas_no}", p.spec] if x)})
        for c in ctx.db.execute(select(Customer).where(Customer.tenant_id == tid, or_(
                Customer.name.ilike(like), Customer.code.ilike(like), Customer.short_name.ilike(like))).limit(5)).scalars():
            out.append({"type": "customer", "id": c.id, "title": c.name, "sub": c.code})
        for s in ctx.db.execute(select(Supplier).where(Supplier.tenant_id == tid, or_(
                Supplier.name.ilike(like), Supplier.code.ilike(like))).limit(5)).scalars():
            out.append({"type": "supplier", "id": s.id, "title": s.name, "sub": s.code})
    if ctx.can("sales:read"):
        stmt = ss.visible_filter(ctx, select(SalesOrder).where(SalesOrder.tenant_id == tid,
                                                                SalesOrder.doc_no.ilike(like)).limit(5))
        for so in ctx.db.execute(stmt).scalars():
            out.append({"type": "sales_order", "id": so.id, "title": so.doc_no,
                        "sub": f"¥{so.total_amount}" if ctx.can("sales:price") else so.status})
    if ctx.can("purchase:read"):
        for po in ctx.db.execute(select(PurchaseOrder).where(PurchaseOrder.tenant_id == tid,
                                                             PurchaseOrder.doc_no.ilike(like)).limit(5)).scalars():
            out.append({"type": "purchase_order", "id": po.id, "title": po.doc_no, "sub": f"¥{po.total_amount}"})
    return {"items": out}


SETTING_KEYS = ("over_delivery_tolerance", "receipt_over_tolerance", "shipment_over_tolerance", "settle_over_tolerance",
                "settle_under_tolerance", "low_margin_threshold", "freight_tax_rate", "cert_alert_days",
                "batch_expiry_alert_days", "quote_valid_days")


@router.get("/settings")
def get_settings(ctx: Ctx = Depends(get_ctx)):
    from app.services.trade_common import tenant_settings
    t = ctx.db.get(Tenant, ctx.tenant_id)
    return {"company_name": t.name, **{k: v for k, v in tenant_settings(ctx).items()},
            "company": (t.settings or {}).get("company", {})}


class CompanyIn(BaseModel):
    """Letterhead for printed documents."""
    address: str | None = None
    phone: str | None = None
    tax_no: str | None = None
    bank: str | None = None


class SettingsIn(BaseModel):
    company_name: str
    over_delivery_tolerance: Decimal
    low_margin_threshold: Decimal
    receipt_over_tolerance: Decimal | None = None
    shipment_over_tolerance: Decimal | None = None
    settle_over_tolerance: Decimal | None = None
    settle_under_tolerance: Decimal | None = None
    freight_tax_rate: Decimal | None = None
    cert_alert_days: int | None = None
    batch_expiry_alert_days: int | None = None
    quote_valid_days: int | None = None
    company: CompanyIn | None = None


@router.put("/settings")
def update_settings(data: SettingsIn, ctx: Ctx = Depends(require("user:manage"))):
    from app.services.common import BizError, audit
    half = Decimal("0.5")
    for k in ("over_delivery_tolerance", "receipt_over_tolerance", "shipment_over_tolerance", "settle_over_tolerance"):
        v = getattr(data, k)
        if v is not None and not (0 <= v <= half):
            raise BizError("超量容差应在 0 ~ 50% 之间")
    if data.settle_under_tolerance is not None and not (0 <= data.settle_under_tolerance <= 1):
        raise BizError("结算少于实际的容差应在 0 ~ 100% 之间（100% 表示不限制）")
    if not (0 <= data.low_margin_threshold < 1) or (data.freight_tax_rate is not None and not 0 <= data.freight_tax_rate < 1):
        raise BizError("参数超出范围")
    for k in ("cert_alert_days", "batch_expiry_alert_days", "quote_valid_days"):
        v = getattr(data, k)
        if v is not None and not (0 < v <= 3650):
            raise BizError("天数应在 1 ~ 3650 之间")
    t = ctx.db.get(Tenant, ctx.tenant_id)
    t.name = data.company_name
    new = dict(t.settings or {})
    for k in SETTING_KEYS:
        v = getattr(data, k)
        if v is None:
            new.pop(k, None) if k not in ("over_delivery_tolerance", "low_margin_threshold") else None
        else:
            new[k] = str(v) if isinstance(v, Decimal) else v
    if data.company is not None:
        new["company"] = data.company.model_dump()
    t.settings = new
    audit(ctx, "update", "settings", t.id, "修改系统参数", detail=ser(data.model_dump()))
    ctx.db.commit()
    return get_settings(ctx)
