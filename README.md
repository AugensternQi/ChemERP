# ChemERP 化贸云

面向中国中小型化工原料贸易、批发、分销企业的进销存与结算平台（V0.1）。
A modern ERP for small/medium chemical trading companies in China — modular monolith, tenant-aware, Simplified Chinese UI.

> 所有演示数据均为虚构（synthetic）。All demo companies, people and figures are fictional.

## Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2, Alembic, PostgreSQL 16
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
| boss | 总经理 | approve orders, see cost/profit, credit override |
| sales1 / sales2 | 销售员 | own customers' orders only, no cost visibility |
| buyer | 采购员 | purchasing, sees purchase cost |
| wh | 仓管员 | receive / ship / returns / adjustments, no cost |
| fin | 财务 | AR/AP, receipts/payments, statements |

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
backend/app/services    posting logic: inventory, finance (AR/AP), purchase, sales, adjustment
backend/app/routers     REST API (/api/...)
backend/alembic         migrations
backend/tests           API, invariant, security & concurrency tests
frontend/src            React app (pages/, components/, utils/decimal.ts)
frontend/e2e            Playwright tests
docs/                   PRODUCT, DECISIONS, STATUS
```
API docs: http://localhost:8000/docs
