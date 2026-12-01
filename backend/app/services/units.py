"""Product units of measure. Base unit factor = 1; package unit (product.package_unit/size) and extra product_units."""
from decimal import Decimal

from sqlalchemy import select

from app.deps import Ctx
from app.models import Product, ProductUnit
from app.services.common import BizError


def unit_options(ctx: Ctx, product: Product, extra: list[ProductUnit] | None = None) -> list[dict]:
    if extra is None:
        extra = ctx.db.execute(select(ProductUnit).where(ProductUnit.product_id == product.id,
                                                         ProductUnit.tenant_id == ctx.tenant_id)
                               .order_by(ProductUnit.factor)).scalars().all()
    out = [{"unit": product.base_unit, "factor": Decimal(1), "base": True}]
    seen = {product.base_unit}
    if product.package_unit and product.package_size and product.package_unit not in seen:
        out.append({"unit": product.package_unit, "factor": Decimal(product.package_size), "package": True})
        seen.add(product.package_unit)
    for u in extra:
        if u.unit not in seen:
            out.append({"unit": u.unit, "factor": Decimal(u.factor)})
            seen.add(u.unit)
    return out


def resolve_factor(ctx: Ctx, product: Product, unit: str | None) -> tuple[str, Decimal]:
    if not unit or unit == product.base_unit:
        return product.base_unit, Decimal(1)
    for o in unit_options(ctx, product):
        if o["unit"] == unit:
            return o["unit"], o["factor"]
    raise BizError(f"商品 {product.name} 没有单位“{unit}”，请先在商品资料中设置换算")
