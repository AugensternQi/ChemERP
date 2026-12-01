# Status — V0.1 (2026-11-30)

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
| Frontend exact decimal arithmetic | `frontend/src/utils/decimal.test.ts` |

Latest results: backend `pytest` 19 passed; frontend Vitest 4 passed; Playwright 2 passed (local Chrome, against seeded dev DB);
`npm run build` OK; `alembic check` reports models and migrations in sync. All 23 UI routes were loaded in a browser with data.

## Not verified
- `docker compose up` — Docker is not installed on the development machine; the stack ran on Homebrew PostgreSQL 16 +
  local uvicorn/vite instead. Compose file, Dockerfile and CI workflow are written but unexecuted.
- GitHub Actions workflow has not run (no remote configured; nothing pushed).

## Known issues / limitations
- Payments cannot be voided or reversed yet; mistakes need a compensating document (not yet available for payments).
- No invoice tracking, freight/expense allocation, quotations, contracts, transfers, stock count workflow, PDF export
  (browser print only), multi-unit entry.
- Customer/supplier list computes balances per row (N+1 queries) — fine for hundreds of parties, needs aggregation later.
- Document numbers can have gaps after rolled-back transactions.
- JWT stored in localStorage; no login rate limiting or password policy yet.
- Sales users can see receivable balances in the customer list (useful for collection; confirm policy).
- Order and payment dates default to today in Asia/Shanghai; the backend also uses Asia/Shanghai for "today".
- Console noise: AntD static `message` theme warning; React 19 `element.ref` warning from a dependency.
- Main JS chunk ~940 KB (AntD); routes are lazy-loaded.
- E2E tests create records in the demo tenant on each run and require running servers; not in CI yet.

## Next priorities
1. Customer validation session: confirm provisional rules in DECISIONS.md (costing method, tax-inclusive pricing, tolerance,
   roles, credit policy).
2. Payment void/reversal + invoice records; opening AR/AP balances import.
3. Multi-unit order entry and ordered-vs-settled quantity on shipments; freight allocation.
4. Print templates (delivery note, order, statement) with PDF; numbering configuration.
5. Warehouse transfer & stock count; batch hold/expiry; SDS/COA attachments.
6. Run docker compose + CI on a machine with Docker; add E2E to CI with an ephemeral seeded DB.
