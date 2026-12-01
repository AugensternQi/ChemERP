"""Quality & compliance documents (SDS/TDS/COA, qualifications, complaints). Filled in by the quality module."""
from app.deps import Ctx


def batch_links(ctx: Ctx, product_id: int, batch_no: str) -> dict:
    return {"documents": [], "complaints": []}
