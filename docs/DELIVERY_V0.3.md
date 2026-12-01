# ChemERP V0.3 — consolidated delivery report (2026-12-01)

Stable demonstration version. Local commits only (nothing pushed or deployed). Synthetic data only. No paid AI.
How to run and demonstrate: [DEMO.md](DEMO.md). Business rules and provisional assumptions: [DECISIONS.md](DECISIONS.md)
(D-17 … D-24 are new in V0.3). Test evidence per feature: [STATUS.md](STATUS.md).

## 1. What V0.3 adds

| Area | Delivered | Commit |
|---|---|---|
| Costs & profit | Late freight/handling after posting (费用补录, FY): AP to payee, in-stock share revalues the batch, sold share → COGS (attributed to the order for direct shipments). Freight billed to customers (separate, invoiceable AR). Profit split into 含税价差 / 确认毛利（不含税）/ 运费后贡献 / 回款. Configurable receipt, shipment and settlement tolerances. | `1fda5c9` |
| Permissions | New `sales:price`, `profit:view`, `charge:write`, `inventory:reserve`, `quality:*`, `logistics:write`. Purchasers lose sales-order access and get a price-free 采购需求 view; warehouse staff ship without seeing prices. | `1fda5c9` |
| Direct shipment | Virtual warehouse rejected by normal postings, excluded from physical reports, invariant-checked to net to zero; concurrent direct ships serialize. | `1fda5c9` |
| Inventory | Batch master (production/expiry dates, holds), FEFO, hard reservations incl. auto-allocation of sales-linked purchases, transfers, stock counts, batch traceability. | `cb1b667` |
| Pre-sales & contracts | Inquiries, sales quotations (validity, expiry, conversion), supplier quotations (conversion), sales/purchase contracts (activation, order linking, execution), attachments on all key records. | `c5a1117`, `52bc41c` |
| Logistics & documents | Carriers, vehicles, drivers; 运单 tracking, exceptions, proof of delivery with signed quantities and scans; hazmat-vehicle and expired-permit guards. Chinese print templates (送货单, 销售/采购订单, 报价单, 入库单) and server-side PDF. | `90afb37` |
| Chemical compliance | SDS/TDS (versioned), COA per batch, qualifications (suppliers, customers, own company), compliance alerts, quality complaints with batch hold and affected-customer trace. | `3d26c28` |
| Business intelligence | Sales & purchase trends, profitability by product/customer/salesperson/category with drill-down, supplier price comparison, salesperson performance, inventory turnover & stagnant stock, valuation at any date, collections & DSO, operational risk alerts (also on the dashboard). | `966074d` |
| Demo, tests, docs | Synthetic demo data for every module, Playwright tests for the new workflows, demo guide, this report. | final commit |

## 2. Verification

- Backend: **80 pytest tests pass** (55 → 80), including concurrency (reserve vs ship, concurrent direct ships,
  duplicate submissions), tenant isolation and permission tests for every new module. Every posting test ends with
  `check_invariants`, now also covering charges ↔ open items, cost-adjustment splits ↔ value movements, transfers
  value-neutral, reservations bounded and the virtual warehouse netting to zero.
- Reports are tested to reconcile: trend totals = profit totals, per-row profitability sums = total, valuation at date =
  stock summary, drill-down rows = source documents.
- Frontend: Vitest 5 passed; production build OK; Playwright **11 passed** in local Chrome against the freshly seeded demo
  (5 new V0.3 workflows: quotation → order, delivery dispatch & POD, complaint with batch hold, profitability drill-down
  + delivery-note print/PDF, stock count posting; plus the 6 existing V0.1/V0.2 workflows).
- Migrations: 12 Alembic revisions; `alembic check` in sync; V0.3 migrations upgrade/downgrade round-tripped.
- Demo tenant: seeded data passes the ledger invariants; all new UI routes loaded without console errors.

## 3. Provisional assumptions to confirm with the customer
1. Landed-cost split for late freight (in-stock vs sold) and treating non-traceable consumed share as period cost (D-17).
2. Tolerance defaults: 5% over-delivery; settlement 2% below physical in the demo (100% = no limit by default) (D-17).
3. VAT assumptions in profit: product rate for goods, 9% for freight, input VAT deductible (D-18).
4. Permission matrix: purchasers without sales prices; warehouse without prices; who may release batch holds (D-19, D-23).
5. Linked purchases auto-reserved for their sales order; reservations do not block counts/damage adjustments (D-20).
6. Expired qualifications warn only; hazmat vehicle + valid permits required to dispatch (D-22, D-23).
7. Which certificates are mandatory per party/product; SDS review period.

## 4. Known limitations
See STATUS.md › Known issues. Main ones: Docker/CI unexecuted on this machine; invoices are records only (no e-invoice
platform); attachments on local disk (back up with the DB); reports computed on request (fine for SME volumes);
no login rate limiting / password policy yet.

## 5. Not started (next phase, awaiting go-ahead)
Customer validation session, bank transfers/expenses, e-invoice import, period close, backup tooling, Docker/CI run,
performance work, AI-assisted drafts.
