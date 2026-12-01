# ChemERP — development rules

ERP correctness is non-negotiable. Read docs/DECISIONS.md before changing posting logic.

## Money & quantities
- Never use float. Backend: `Decimal` + `app/numbers.py` helpers (`money`, `qty`, `line_amount`, ROUND_HALF_UP).
  DB: NUMERIC(18,2) money, NUMERIC(18,4) qty/price. API emits decimals as strings (`app/serialize.py`).
- Frontend: use `src/utils/decimal.ts` (BigInt) for any arithmetic/formatting; server values are authoritative.

## Posting
- Orders never touch stock or AR/AP. Only posted docs (receipt, shipment, returns, adjustment, payment) do.
- All stock changes go through `services/inventory.post_in/post_out`; all AR/AP through `services/finance`.
- One request = one transaction (`routers/util.run_posting`). Lock order: order row → document lines → balance rows.
- Posted docs are immutable. Corrections = return / adjustment / reversal documents. Never add UPDATE/DELETE on posted docs.
- Every posting endpoint accepts `Idempotency-Key`; unique constraints on `(tenant_id, idempotency_key)`,
  `(tenant_id, source_type, source_line_id)` for movements and `(tenant_id, source_type, source_id)` for open items.
- Session uses autoflush=True — required because posting code re-queries rows with `populate_existing`.

- Quantities in stock/ledger are BASE units. Order lines also keep unit/factor/unit_qty/entry_price; value any base qty with
  `trade_common.value_of(line, qty)` — never `qty × unit_price` (unit_price is a rounded base price for display).
- Receipt/shipment `qty` = physical (stock), `settle_qty` = billed. Charges go through `services/charges` (always AP items).
- Imports: add a `Spec` in `services/imports.py`; validation must be all-or-nothing and side-effect free.

## Tenancy & permissions
- Every business table has `tenant_id`; fetch by id only via `services/common.get_owned` (cross-tenant -> 404).
- Validate every referenced id (product, warehouse, party, line) belongs to the tenant / parent document.
- Enforce permissions with `deps.require(...)` in routers; hide cost fields unless `cost:view`.
- Sales record-level visibility: `services/sales.visible_filter` / `get_visible_order`.

## Workflow
- Schema change: edit models → `alembic revision --autogenerate -m ...` → review → `alembic upgrade head`.
- Run `pytest` (includes `check_invariants`) before committing posting changes; add invariant tests for new postings.
- UI text in Simplified Chinese; code identifiers in English. Synthetic data only.
- Keep docs/STATUS.md and docs/DECISIONS.md current; mark assumptions as provisional.
