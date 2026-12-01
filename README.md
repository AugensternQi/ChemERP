# ChemERP 化贸云

面向中国中小型化工原料贸易、批发、分销企业的进销存、合规与结算平台（V0.3 演示版）。
A modern ERP for small/medium chemical trading companies in China — modular monolith, tenant-aware, Simplified Chinese UI.

> 所有演示数据均为虚构（synthetic）。All demo companies, people and figures are fictional.

**Demo guide:** [docs/DEMO.md](docs/DEMO.md) · **Delivery report:** [docs/DELIVERY_V0.3.md](docs/DELIVERY_V0.3.md) ·
Scope: [docs/PRODUCT.md](docs/PRODUCT.md) · Rules: [docs/DECISIONS.md](docs/DECISIONS.md) · Status: [docs/STATUS.md](docs/STATUS.md)

## Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2, Alembic, PostgreSQL 16, reportlab (PDF, built-in CJK font)
- Frontend: React 19, TypeScript, Vite, Ant Design 6, TanStack Query, Zustand, ECharts
- Tests: pytest (API + ledger invariants + concurrency), Vitest (decimal utils), Playwright (UI workflow)

## Quick start (Docker)
```bash
cp .env.example .env
docker compose up --build
```
Open http://localhost:5173. The backend container runs migrations and seeds the demo tenant on first start.
(Docker Compose files are provided but were not executed in the V0.1 development environment — see docs/STATUS.md.)

## Quick start (local, as used during development)
Requires PostgreSQL 16 on localhost with role `chemerp`/`chemerp` and databases `chemerp`, `chemerp_test`.
```bash
# backend
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/alembic upgrade head
.venv/bin/python -m app.seed            # --reset to drop & recreate everything
.venv/bin/uvicorn app.main:app --port 8000 --reload

# frontend (another terminal)
cd frontend
npm install
npm run dev                              # http://localhost:5173 (proxies /api to :8000)
```

## Demo accounts (企业编码 `demo`, password `demo1234` for all)
| 用户名 | 角色 | 说明 |
|---|---|---|
| admin | 系统管理员 | everything incl. users & settings |
| boss | 总经理 | approve orders & contracts, cost/profit, all reports, credit override |
| sales1 / sales2 | 销售员 | own customers' inquiries/quotes/orders, selling prices; no cost/profit |
| buyer | 采购员 | purchasing, supplier quotes & price comparison, sales demand without prices, late freight, SDS/qualifications |
| wh | 仓管员 | receive/ship/returns, transfers, counts, batch holds, deliveries & POD; no prices/cost |
| fin | 财务 | AR/AP, receipts/payments, invoices, collections & profit reports |

Demo credentials exist only in the synthetic seed. Change `CHEMERP_JWT_SECRET` and all passwords for any non-local use.

## Tests
```bash
cd backend && .venv/bin/python -m pytest -q          # needs chemerp_test DB; drops & recreates its schema
cd frontend && npm test                              # Vitest
cd frontend && npx playwright test                   # needs backend+frontend running with seeded demo data;
                                                     # uses local Google Chrome (PW_CHANNEL= for bundled Chromium)
```

## Layout
```
backend/app/models      SQLAlchemy models (tenant_id on every business table)
backend/app/services    posting logic: inventory, stock (batches/reservations/transfers/counts), finance (AR/AP),
                        purchase, sales, charges, cost_adjust, procurement, commercial, logistics, quality,
                        profit, printing/pdf, attachments, imports
backend/app/routers     REST API (/api/...)
backend/alembic         migrations
backend/tests           API, invariant, security & concurrency tests
frontend/src            React app (pages/, components/, utils/decimal.ts)
frontend/e2e            Playwright tests
docs/                   PRODUCT, DECISIONS, STATUS
```
API docs: http://localhost:8000/docs
