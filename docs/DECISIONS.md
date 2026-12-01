# Decisions & provisional business assumptions

Status legend: **Decided** = engineering decision; **Provisional** = business assumption awaiting customer confirmation.

## Architecture
- **D-01 Decided — Modular monolith.** One FastAPI app, domain modules under `services/` and `routers/`. No queues/Redis/microservices.
- **D-02 Decided — Shared-schema multi-tenancy.** `tenant_id` column on every business table; tenant comes from the JWT,
  never from the request body. Id lookups go through `get_owned` (cross-tenant ids return 404). Postgres RLS is a possible
  hardening step later.
- **D-03 Decided — Integer ids, per-tenant document numbers** `PREFIX + YYYYMMDD + -NNNN` from an atomic
  `INSERT … ON CONFLICT DO UPDATE` counter (`doc_sequences`). Prefixes: PO 采购订单, RK 采购入库, CT 采购退货,
  SO 销售订单, CK 销售出库, XT 销售退货, SK 收款, FK 付款, TZ 库存调整. Gaps are possible if a transaction rolls back.
- **D-04 Decided — JWT bearer auth** (HS256, 12h). Secret from env; prod startup refuses the dev default.
- **D-05 Decided — Precision.** Money NUMERIC(18,2), quantity NUMERIC(18,4), unit price/cost NUMERIC(18,4);
  ROUND_HALF_UP; line amount = round(qty × price, 2). Decimals travel as JSON strings.

## Inventory
- **D-06 Provisional — Batch-level costing.** Stock is kept per (warehouse, product, batch_no). Each batch row carries its own
  value (moving average within the batch). Outbound cost = proportional share of the batch value; full depletion takes the exact
  remaining value (no rounding residue). This is effectively specific identification by batch; confirm with the customer whether
  they expect 移动加权平均 across batches instead.
- **Provisional — Batch selection.** If a shipment line has no batch, FIFO by first-in date is applied and the line is split per batch.
- **Provisional — No negative stock.** Enforced by service check and DB CHECK constraint.
- **Provisional — Base-unit transactions.** All quantities are in the product's base unit (usually kg). Package unit/size is used
  for display hints (≈ N 桶). Multi-unit entry (e.g. ordering in 吨 or 桶) is not yet supported.
- **Provisional — Over-delivery tolerance 5%** (tenant setting). Chemical goods are weighed; actual delivered quantity may exceed
  ordered quantity slightly. Settlement uses actual posted quantity × order unit price.
- **Provisional — Reserved = approved-but-unshipped sales quantity; in transit = approved-but-unreceived purchase quantity.**
  Reservation is informational only (does not block shipment of other orders).
- **Provisional — Returns.** Sales returns go back into the original shipment's warehouse and batch at the original cost.
  Purchase returns leave the original receipt batch at the batch's current average cost; the payable credit uses the original
  purchase price. Returns do not reopen order fulfilment (re-delivery = new order).

## Finance (operational settlement, not statutory accounting)
- **D-07 Decided — Open-item AR/AP.** Each posted receipt/shipment creates one open item (positive). Returns create a negative
  (credit) item that is automatically offset against the same order's open items first, then the party's oldest items.
  Payments are allocated to open items (manual or automatic oldest-due-first); unallocated amount is an advance (预收/预付).
  Party balance = Σ open item amounts − Σ payments. Invariant tested: balance = Σ outstanding − Σ unallocated.
- **Provisional — Prices are tax-inclusive (含税)**; tax_rate stored on product for later invoice work. Profit is computed on
  tax-inclusive amounts (assumes the same VAT rate on both sides). Confirm before using profit figures for tax purposes.
- **Provisional — Due date = document date + party payment terms (days).**
- **Provisional — Revenue recognised at shipment** (出库确认收入) for dashboard and order profit.
- **D-10 Decided — Payment void (作废) keeps the record.** Voiding sets `voided_at/void_date/void_reason`, reverses the
  payment's allocations (`allocations.reversed_at`, items re-opened) and excludes the payment from all balances (party,
  account, dashboard). Statements keep the original line (marked 已作废) and add a reversing line on the void date, so a
  statement printed before the void can still be reproduced. Return-credit offsets are not affected.
- **Provisional — Who may void:** permission `finance:void` = 系统管理员 + 总经理 only; finance clerks must ask.
  A reason is mandatory and the action is audited. No partial "un-allocate" yet: void and re-enter instead.
- **D-11 Provisional — Invoices are operational records, not a tax system.** 销项 (out, to customers) and 进项 (in, from
  suppliers) invoices are registered against AR/AP open items (shipments/receipts). Partial invoicing allowed; returns are
  covered by red-letter invoices (negative amounts) against the return's credit item; blue and red cannot be mixed on one
  invoice. Tax split per invoice: tax = round(total × rate / (1 + rate), 2), amount = total − tax (per-line tax on the real
  fapiao may differ by cents). Invoice numbers are unique per tenant (out) or per supplier (in) among non-voided records.
  Invoicing does not change AR/AP balances; it tracks 已开票/未开票. Integration with the national e-invoice platform,
  invoice verification (查验) and input-VAT certification (勾选认证) are out of scope until requested.
- **D-12 Decided — Opening AR/AP are ordinary open items.** Each imported row (one original document from the old system,
  or one "期初余额" line per party) becomes an `opening_balances` row plus an open item with source_type `opening`, so it is
  paid, allocated, aged, invoiced and shown on statements like any receivable/payable. Imports are all-or-nothing with a
  dry-run preview; the same (party, 原单号) cannot be imported twice while valid. Corrections: void (a reversing
  `opening_void` item fully offset against the original, only while the original has no settlement/invoice), then re-import.
- **Provisional — Opening conventions:** negative amount = carried-over advance (预收/预付), offset automatically against the
  party's open items (and later via “冲抵贷项”); blank due date = document date + party terms; blank 已开票金额 = not yet
  invoiced (so it counts in 应开未开). Document dates cannot be in the future. Auto-creating missing parties during import
  requires customer/supplier write permission. Permission `finance:opening`: admin, 总经理, 财务.
- Opening stock already exists as inventory adjustments with reason “期初库存”; there is no separate Excel import for it yet.

## Sales controls
- **Provisional — Credit limit** (0 = unlimited). On approval, exposure = AR balance + unshipped approved orders + this order.
  Exceeding requires `credit:override` (总经理/管理员) and is written to the audit log.
- **Provisional — Low-margin alert threshold 5%** (tenant setting), on expected or actual margin.
- **Provisional — Expected cost** snapshot at order save = current weighted average stock cost, falling back to the product's
  reference purchase price.

## Permissions (D-09 Provisional)
Roles: admin, manager(总经理), sales, purchaser, warehouse, finance — mapping in `app/permissions.py`.
Sales users see only orders where they are salesperson or creator (`sales:read_all` lifts this). Cost/profit fields are removed
from API responses without `cost:view`. Role matrix needs customer review.

## Compliance
- Hazardous flag and supplier licence/expiry are recorded and alerted on. **No regulatory compliance is claimed.** Hazardous
  chemical catalogue rules, 易制毒/易制爆 controls, and purchase permits require customer validation before implementation.
