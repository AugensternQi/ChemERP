from decimal import Decimal

from app.deps import Ctx
from app.models import Product, Tenant
from app.numbers import D
from app.services.common import BizError, get_owned


DEFAULT_SETTINGS = {
    "over_delivery_tolerance": "0.05",   # legacy single tolerance; fallback for the specific ones below
    "receipt_over_tolerance": None,      # max receipt qty above PO qty (fraction)
    "shipment_over_tolerance": None,     # max shipment qty above SO qty
    "settle_over_tolerance": None,       # max settlement qty above physical qty
    "settle_under_tolerance": "1",       # max settlement qty below physical qty (1 = no limit)
    "low_margin_threshold": "0.05",
    "freight_tax_rate": "0.09",          # VAT rate used to state freight ex-VAT in profit reports
    "cert_alert_days": 60,               # warn this many days before a certificate / qualification expires
    "batch_expiry_alert_days": 30,       # warn this many days before a batch expires
    "quote_valid_days": 15,              # default quotation validity
}


def tenant_settings(ctx: Ctx) -> dict:
    t = ctx.db.get(Tenant, ctx.tenant_id)
    s = {**DEFAULT_SETTINGS, **{k: v for k, v in (t.settings or {}).items()
                                if k in DEFAULT_SETTINGS and v is not None and v != ""}}
    base = s["over_delivery_tolerance"]
    for k in ("receipt_over_tolerance", "shipment_over_tolerance", "settle_over_tolerance"):
        if s.get(k) in (None, ""):
            s[k] = base
    return s


class Tolerance:
    def __init__(self, over: Decimal, settle_over: Decimal, settle_under: Decimal):
        self.over, self.settle_over, self.settle_under = over, settle_over, settle_under


def tolerance(ctx: Ctx, direction: str) -> Tolerance:
    s = tenant_settings(ctx)
    return Tolerance(D(s["receipt_over_tolerance" if direction == "receipt" else "shipment_over_tolerance"]),
                     D(s["settle_over_tolerance"]), D(s["settle_under_tolerance"]))


def over_delivery_tolerance(ctx: Ctx) -> Decimal:
    return D(tenant_settings(ctx)["shipment_over_tolerance"])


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
        raise BizError(f"{name} 累计{label}数量 {done_qty + add_qty} 超过订单数量 {line_qty}（允许超量 {tol * 100:.1f}%）")


def fulfil_status(lines, done_attr: str) -> str:
    if all(getattr(l, done_attr) >= l.qty for l in lines):
        return "completed"
    if any(getattr(l, done_attr) > 0 for l in lines):
        return "partial"
    return "approved"


def build_line_values(ctx: Ctx, product, line_in) -> dict:
    """Convert an entered order line (unit, qty, price per unit) into stored values. Stock is kept in base units."""
    from app.numbers import line_amount, price, qty as q4
    from app.services.units import resolve_factor
    unit, factor = resolve_factor(ctx, product, line_in.unit)
    unit_qty = q4(line_in.qty)
    base_qty = q4(unit_qty * factor)
    if base_qty <= 0:
        raise BizError(f"{product.name} 换算后数量为0")
    return {"unit": unit, "unit_factor": factor, "unit_qty": unit_qty, "entry_price": line_in.unit_price,
            "qty": base_qty, "unit_price": price(line_in.unit_price / factor), "amount": line_amount(unit_qty, line_in.unit_price)}


def value_of(order_line, base_qty: Decimal) -> Decimal:
    """Settlement value of a base-unit quantity at the order line's entered price (exact for package/ton pricing)."""
    from app.numbers import money
    return money(D(base_qty) * order_line.entry_price / order_line.unit_factor)


def settle_qty_for(li, qty: Decimal, tol: "Tolerance", label: str) -> Decimal:
    from app.numbers import qty as q4
    settle = q4(li.settle_qty) if li.settle_qty is not None else qty
    if settle > qty * (1 + tol.settle_over):
        raise BizError(f"{label} 结算数量 {settle} 超过实际数量 {qty}（允许超出 {tol.settle_over * 100:.1f}%）")
    if tol.settle_under < 1 and settle < qty * (1 - tol.settle_under):
        raise BizError(f"{label} 结算数量 {settle} 低于实际数量 {qty}（允许少于 {tol.settle_under * 100:.1f}%）")
    return settle


def split_amounts(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split a money total proportionally to weights; the last share takes the rounding remainder."""
    from app.numbers import money
    wsum = sum(weights, Decimal(0))
    out, acc = [], Decimal(0)
    for i, w in enumerate(weights):
        if i == len(weights) - 1:
            out.append(money(total - acc))
        else:
            a = money(total * w / wsum) if wsum else Decimal(0)
            out.append(a)
            acc += a
    return out
