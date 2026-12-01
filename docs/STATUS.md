# Status — V0.2 checkpoint (2026-12-01)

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

Latest results: backend `pytest` 55 passed; frontend Vitest 5 passed; Playwright 6 passed (local Chrome, against seeded dev DB);
`npm run build` OK; `alembic check` reports models and migrations in sync. All 23 UI routes were loaded in a browser with data.

## Not verified
- `docker compose up` — Docker is not installed on the development machine; the stack ran on Homebrew PostgreSQL 16 +
  local uvicorn/vite instead. Compose file, Dockerfile and CI workflow are written but unexecuted.
- GitHub Actions workflow has not run (no remote configured; nothing pushed).

## Known issues / limitations
- Allocations cannot be undone individually (void the payment and re-enter). Invoices are records only — no e-invoice
  platform integration, no line-item goods detail on the invoice.
- Freight can only be entered when posting the receipt/shipment (no late freight invoices yet).
- No expense records, quotations, contracts, transfers, stock count workflow, PDF export
  (browser print only), multi-unit entry.
- Customer/supplier list computes balances per row (N+1 queries) — fine for hundreds of parties, needs aggregation later.
- Document numbers can have gaps after rolled-back transactions.
- JWT stored in localStorage; no login rate limiting or password policy yet.
- Sales users can see receivable balances in the customer list (useful for collection; confirm policy).
- Order and payment dates default to today in Asia/Shanghai; the backend also uses Asia/Shanghai for "today".
- Console noise: AntD static `message` theme warning; React 19 `element.ref` warning from a dependency.
- Main JS chunk ~940 KB (AntD); routes are lazy-loaded.
- E2E tests create records in the demo tenant on each run and require running servers; not in CI yet. The opening
  import E2E builds .xlsx files with the backend venv's Python (`CHEMERP_PYTHON` to override).
- Unused credits (returns, advances) are offset when created; credits that predate later shipments need “冲抵贷项”.

## Next priorities
1. Customer validation session: confirm provisional rules in DECISIONS.md (costing method, tax-inclusive pricing, tolerance,
   roles, credit policy).
2. Bank transfers & expense records; late freight allocation.
3. Delivery note / receipt print templates showing delivered and settled weights; PDF export.
4. Numbering configuration; quotations and contracts.
5. Warehouse transfer & stock count; batch hold/expiry; SDS/COA attachments.
6. Run docker compose + CI on a machine with Docker; add E2E to CI with an ephemeral seeded DB.
- The browser caches the user's permissions; the app now refreshes them from `/auth/me` on load.

## V0.3 in progress (2026-11-30)
- Done: late cost adjustments / customer freight / profit split / tolerances / purchaser data access (1fda5c9);
  inventory control: batches, holds, FEFO, reservations, transfers, counts, trace (cb1b667);
  inquiries, quotations, supplier quotes, contracts, attachments — backend + API tests only (no UI yet).
- Next: commercial UI; logistics & print/PDF; chemical documents & complaints (services/quality.py is a stub);
  BI reports beyond /api/reports/profit-summary; seed data and E2E for the new modules.
