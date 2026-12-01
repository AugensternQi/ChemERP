"""Business intelligence reports. All figures come from posted documents (no stored aggregates)."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends

from app.deps import Ctx, require
from app.numbers import biz_today
from app.serialize import ser
from app.services import profit as pf

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    t = date_to or biz_today()
    return date_from or (t - timedelta(days=29)), t


@router.get("/profit-summary")
def profit_summary(date_from: date | None = None, date_to: date | None = None, customer_id: int | None = None,
                   salesperson_id: int | None = None, product_id: int | None = None,
                   ctx: Ctx = Depends(require("profit:view", "sales:price"))):
    d1, d2 = _range(date_from, date_to)
    out = pf.totals(ctx, date_from=d1, date_to=d2, customer_id=customer_id, salesperson_id=salesperson_id,
                    product_id=product_id)
    return ser({"date_from": d1, "date_to": d2, **out})
