from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import commercial, finance, logistics, quality, imports, inventory, master, reports, stock, system, trade

app = FastAPI(title="ChemERP API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

for r in (system.router, master.router, trade.router, inventory.router, finance.router, imports.router, reports.router, stock.router, commercial.router, logistics.router, quality.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"status": "ok"}
