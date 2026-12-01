from decimal import Decimal

from app.deps import Ctx
from app.models import Product, Tenant
from app.numbers import D
from app.services.common import BizError, get_owned


def over_delivery_tolerance(ctx: Ctx) -> Decimal:
    t = ctx.db.get(Tenant, ctx.tenant_id)
    return D((t.settings or {}).get("over_delivery_tolerance", "0.05"))


def check_products(ctx: Ctx, product_ids: list[int]) -> dict[int, Product]:
    out = {}
    for pid in set(product_ids):
        p = get_owned(ctx, Product, pid, "商品")
        if not p.is_active:
            raise BizError(f"商品 {p.name} 已停用")
        out[pid] = p
    return out


def check_tolerance(line_qty: Decimal, done_qty: Decimal, add_qty: Decimal, tol: Decimal, label: str, name: str):
    limit = line_qty * (1 + tol)
    if done_qty + add_qty > limit:
        raise BizError(f"{name} 累计{label}数量 {done_qty + add_qty} 超过订单数量 {line_qty}（允许超量 {tol * 100:.0f}%）")


def fulfil_status(lines, done_attr: str) -> str:
    if all(getattr(l, done_attr) >= l.qty for l in lines):
        return "completed"
    if any(getattr(l, done_attr) > 0 for l in lines):
        return "partial"
    return "approved"
