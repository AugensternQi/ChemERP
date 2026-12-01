# Status — V0.3 demonstration version (2026-12-01)

## Working & tested
| Area | Evidence |
|---|---|
| Purchase → receive → stock & AP → sale → ship → stock & AR → receipt → remaining AR & profit | `backend/tests/test_workflow.py::test_full_purchase_to_cash_workflow`, `frontend/e2e/workflow.spec.ts` (UI) |
| Partial receipt / shipment / payment, manual & auto allocation, advances | `test_partial_receipt_shipment_payment` |
| Purchase & sales returns, credit offset, exact remainder on final return | `test_purchase_and_sales_returns` |
| Batch FIFO costing & rounding (no residue) | `test_cost_tracking_across_batches_and_rounding`, `test_same_batch_twice_in_one_shipment` |
| Insufficient stock rolls back whole document | `test_insufficient_stock_rolls_back_everything` |
| Over-delivery tolerance, state rules (no edit after approval, no receipt on draft) | `test_over_delivery_tolerance_and_state_rules` |
| Credit-limit approval & audited override | `test_credit_limit_blocks_approval` |
| Auth, role permissions, cost hiding, sales record-level visibility | `test_security.py` (UI: sales-role E2E) |
| Cross-tenant isolation (reads, lists, search, writes, foreign references, forged token) | `test_cross_tenant_isolation`, `test_token_from_other_tenant_user_id_mismatch` |
| Duplicate submission (same Idempotency-Key, sequential and 8 concurrent) | `test_idempotency_concurrency.py` |
| Concurrent shipments cannot oversell; concurrent payments cannot over-allocate | same file |
| Ledger invariants (balances = Σ movements, settled = Σ allocations, AR/AP identity, fulfilment counters) | `tests/helpers.check_invariants`, run in most tests |
| Payment void: allocations reversed, balances/account/dashboard/order restored, statement reversal line, re-payment, return credits untouched, permissions, isolation | `tests/test_void_invoice.py` (4 tests), Playwright workflow |
| Invoices: partial/full, tax split, duplicate number, over-invoicing, red-letter for returns, no blue/red mixing, wrong party, idempotency, void & re-register, permissions, isolation | `tests/test_void_invoice.py` (3 tests), Playwright workflow |
| Opening AR/AP: dry run, posting, advances offset, aging/statement/payment, all-or-nothing validation, duplicates & idempotency, auto-create parties, Excel import (row numbers, float cells, blank rows, bad header), void & re-import, apply-credits, permissions, isolation | `tests/test_opening.py` (8 tests), `frontend/e2e/opening.spec.ts` |
| Imports: customers/suppliers (create/update/skip, blank-no-overwrite, validation), opening stock (valuation rules, duplicates, batches with activity, 4 concurrent uploads post once), opening cash (lock after payments), idempotency, templates, history | `tests/test_imports.py` (9), `e2e/imports.spec.ts` |
| Units & settlement: unit setup/validation, ton & drum pricing exact, weight gain/loss on receipt & shipment, tolerance, proportional returns, FIFO split | `tests/test_units_settlement.py` (5), `e2e/units.spec.ts` |
| Freight: landed-cost allocation by amount/qty, carrier payables, outbound freight in profit/dashboard, zero-value fallback, isolation | `tests/test_charges.py` (3), `e2e/units.spec.ts` |
| Sales-linked purchasing & direct shipment: suggestions, linking rules, atomic receipt+shipment, partial, rollback on over-delivery, idempotent & concurrent retries, permissions, isolation | `tests/test_procurement.py` (4), `e2e/procurement.spec.ts` |
| Frontend exact decimal arithmetic | `frontend/src/utils/decimal.test.ts` |

| Late freight (费用补录): stock/COGS split, direct-ship attribution, customer freight income, profit measures, tolerances, purchaser/warehouse price hiding, virtual-warehouse isolation & concurrent direct ships | `tests/test_cost_adjust_profit.py` (6) |
| Transfers, counts (book changes during count), reservations (protect/consume/release, concurrent reserve vs ship), linked-purchase allocation, FEFO, holds & expiry, batch trace | `tests/test_stock.py` (8), `e2e/v03.spec.ts` (count) |
| Inquiry → quotation → order, expiry, visibility; supplier quote → PO; contracts (activation, linking, execution); attachments (types, size, isolation, permissions, soft delete) | `tests/test_commercial.py` (2), `e2e/v03.spec.ts` (quotation) |
| Deliveries: tracking, exceptions, POD with variance, hazmat & expired-permit guards, isolation; print data & PDF, price visibility, 大写 | `tests/test_logistics.py` (3), `e2e/v03.spec.ts` (delivery, print/PDF) |
| SDS versioning, COA per batch, qualifications & alerts, complaints with batch hold & impact, hold/release rights | `tests/test_quality.py` (3), `e2e/v03.spec.ts` (complaint) |
| BI reconciles with documents: trends, profitability + drill-down, supplier prices, turnover, valuation at date = stock summary, collections/DSO, salesperson, risk alerts & role filtering | `tests/test_reports.py` (3), `e2e/v03.spec.ts` (drill-down) |
| Extended ledger invariants: charges ↔ open items, cost-adjustment splits ↔ movements, transfers value-neutral, reservations bounded, virtual warehouse nets to zero | `tests/helpers.check_invariants`; also run against the seeded demo tenant |

Latest results (V0.3): backend `pytest` **80 passed**; frontend Vitest 5 passed; Playwright **11 passed**
(local Chrome, freshly seeded demo); `npm run build` OK; `alembic check` in sync (12 migrations, each new one
upgrade/downgrade round-tripped); demo seed passes `check_invariants`; all 50+ UI routes loaded in a browser without
console errors.

## Not verified
- `docker compose up` — Docker is not installed on the development machine; the stack ran on Homebrew PostgreSQL 16 +
  local uvicorn/vite instead. Compose file, Dockerfile and CI workflow are written but unexecuted.
- GitHub Actions workflow has not run (no remote configured; nothing pushed).

## Known issues / limitations
- Allocations cannot be undone individually (void the payment and re-enter). Invoices are records only (no e-invoice
  platform integration).
- Late-freight in-stock share is approximate for batches fed by several receipts (batch stock is not tracked per receipt);
  non-traceable consumed share is a period cost, not attributed to orders (D-17).
- Expired qualifications warn but do not block trading (D-23, provisional). Hazmat/permit checks apply to dispatch only.
- Reports are computed on request; fine for SME volumes, will need indexes/materialisation for large tenants.
- Customer/supplier list computes balances per row (N+1); risk alerts compute credit exposure per customer with a limit.
- Document numbers can have gaps after rolled-back transactions.
- JWT stored in localStorage; no login rate limiting or password policy yet.
- Attachments live on local disk (`backend/var/attachments`), must be backed up with the database; no virus scanning.
- E2E tests add records to the demo tenant; reseed (`python -m app.seed --reset`) before a demonstration.
- Console noise: AntD static `message` theme warning; React 19 `element.ref` warning from a dependency. Main JS chunk
  ~1 MB (AntD); routes are lazy-loaded.
- Docker Compose / GitHub Actions still unexecuted (no Docker on the dev machine, nothing pushed).

## Next priorities (next phase — not started)
1. Customer validation session on every *Provisional* rule in DECISIONS.md (tolerances, landed-cost split, permission
   matrix, qualification blocking, hold rights, VAT assumptions in profit).
2. Bank transfers & expenses, un-allocate, e-invoice import, period close; backup/restore tooling.
3. Run docker compose + CI with an ephemeral seeded DB and the Playwright suite.
4. Performance: aggregate queries for party balances and reports on large data sets.
