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

## Data migration (D-13)
- **Decided — One import framework** (`services/imports.py`): template → parse → validate all rows → dry-run preview or
  post everything in ONE transaction. Any error = nothing written. Imports of the same type are serialized per tenant with
  a Postgres advisory lock; `Idempotency-Key` per import; every posted import is recorded in `import_batches` (also opening
  AR/AP). Excel numbers/dates are parsed strictly (no float rounding; too many decimals = error).
- **Provisional — Customers/suppliers:** matched by code; mode 报错/更新/跳过; on update blank cells never overwrite.
- **Provisional — Opening stock:** one row per warehouse + product + batch; value = 金额 if given, else qty × 单位成本, else
  qty × product reference purchase price; both given must agree within ¥0.01. Posted as “期初库存” adjustments (one per
  warehouse and date). A (warehouse, product, batch) cannot get opening stock twice, nor once it has stock from business.
- **Provisional — Opening bank/cash:** accounts matched by name; opening balance is locked (import and manual edit) once the
  account has any receipt/payment.

## Units & settlement (D-14)
- **Decided — Stock in base unit, prices as entered.** Extra units per product (`product_units`, e.g. 1 吨 = 1000 kg) plus
  the package unit. Order lines store unit, factor, unit qty and entry price; base qty = unit qty × factor (4 dp). Every value
  is `round(base_qty × entry_price / factor, 2)`, so per-ton/per-drum pricing bills exactly (¥100/桶 × 1000 桶 = ¥100,000).
- **Decided — Delivered vs settled.** Receipt/shipment `qty` moves stock; `settle_qty` (default = qty) drives AP/AR and
  purchase inventory value (weight gains/losses change unit cost). Settled qty may not exceed delivered qty by more than the
  over-delivery tolerance. FIFO splits divide settled qty and value across batches exactly. Returns are physical quantities
  credited proportionally to the original document's settled value.

## Freight & charges (D-15)
- **Decided — Charges are payables.** Each charge on a receipt/shipment posts an AP open item to its payee (receipt default:
  the goods supplier; shipments must name a carrier supplier).
- **Provisional — Landed cost:** receipt charges are allocated to lines by amount (default) or quantity and added to
  inventory value. Shipment freight paid by us is a cost of sale on the order (reduces gross profit), not inventory.
- Purchase-return freight is not refunded: returned goods leave at current batch cost incl. allocated freight.
  Late charges and customer-billed freight: see D-17.

## Sales-linked purchasing & direct shipment (D-16)
- **Decided — Linking:** purchase order lines may reference sales order lines; POs reference their sales order. Suggestion =
  open sales qty − qty on active linked POs − free stock (on hand minus other orders’ reservations, non-virtual warehouses).
- **Decided — Direct shipment:** a direct-ship PO is fulfilled by one action that posts a purchase receipt and a sales
  shipment in one transaction through a system virtual warehouse (`DIRECT`, hidden from pickers), with the same batch, so
  cost, payables, receivables and the movement ledger stay complete and stock nets to zero. Supplier and customer settlement
  quantities are separate. Direct PO quantity is capped by the open sales quantity (+ tolerance).
- **Provisional:** direct-ship confirmation requires `purchase:receive` + `sales:ship` (仓管/总经理/管理员).
  Purchasers no longer read sales orders (D-19); they work from `/api/procurement/demand`.
- **Decided — Virtual warehouse isolation:** the `DIRECT` warehouse is rejected by normal receipts, shipments and
  adjustments, excluded from stock summary / batch balances / dashboard inventory value, and an invariant checks it always
  nets to zero qty and value. Concurrent direct ships serialize on the purchase-order then sales-order row lock.

## Late costs & customer freight (D-17)
- **Decided — 费用补录 (cost adjustment, prefix FY)** is a separate posted, immutable document against a posted receipt or
  shipment; the original document is never modified. Each payable charge creates an AP open item (default payee = goods
  supplier for receipts; carrier required for shipments).
- **Provisional — Receipt allocation:** charges are allocated to receipt lines (amount/qty). Per line, the share for goods
  still in stock (min(batch balance, received − returned) ÷ received) revalues the batch through a value-only inventory
  movement (`cost_adjust`, qty 0); the remainder is recognised immediately as cost of goods sold on the adjustment date.
  It is attributed to a sales order only when traceable (direct shipments); otherwise it is a period cost in reports.
  Batch stock is not tracked per receipt, so for batches fed by several receipts the in-stock share is approximate.
- **Decided — Freight billed to customers** (on shipment, direct ship or later adjustment) creates separate AR open items
  (`customer_charge`, invoiceable) and counts as freight income, not goods revenue. Requires `sales:price`.
- **Provisional — Tolerances** are tenant settings: receipt over-qty, shipment over-qty, settlement above physical,
  settlement below physical (100% = no limit). Unset values fall back to the legacy single tolerance (5%).

## Profit measures (D-18)
- **Decided:** documents and stock are tax-inclusive. Reports separate:
  含税价差 spread = revenue − cost of goods (incl. late landed cost), tax-inclusive;
  确认毛利 gross profit = the same ex-VAT (÷ (1 + product VAT rate));
  运费后贡献 contribution = gross profit + freight income − freight cost, freight ex-VAT at `freight_tax_rate` (default 9%);
  回款 cash collection = receipts allocated to the order's AR items (not profit).
- **Provisional:** input VAT on purchases is assumed deductible at the product's rate; late landed cost is stated ex-VAT at
  the freight rate. This is management reporting, not tax accounting.

## Inventory control (D-20)
- **Decided — Batch master** (`inventory_batches`) per product + batch number, created automatically on the first inbound
  posting of the batch; receipts may set production/expiry dates (expiry defaults to production date + product shelf life).
- **Decided — Holds & expiry:** held (冻结) or expired batches cannot be sales-shipped (explicitly or by auto-pick); they can
  be transferred, counted, adjusted or returned to the supplier. Hold/release requires a reason and is audited.
- **Decided — Auto-pick is FEFO:** this line's reserved batches first, then earliest expiry, then first-in date.
- **Decided — Hard reservations (锁库)** per sales line, warehouse and optional batch. Other lines' shipments, transfers and
  purchase returns may not reduce stock below active reservations (checked under the balance-row locks). Shipments of the
  line consume its reservations; order completion/close/cancel/unapprove releases them. Counts and damage adjustments may
  still reduce stock below reservations (physical reality wins); the reservation then shows as uncovered.
- **Provisional — Sales-linked purchase allocation:** receiving a PO linked to a sales order (non-direct) automatically
  reserves the received batch for the linked sales line, capped at the line's open quantity.
- **Decided — Transfers (DB)** post out/in at the batch's current cost (value preserved; invariant checked); the virtual
  warehouse is excluded. **Counts (PD)** snapshot book quantities on creation; on posting, differences are computed
  against the book quantity at posting time (movements during counting are not lost) and posted as 盘盈/盘亏 at the batch
  cost (fallback: average cost, then reference purchase price).
- **Decided — Multi-row balance locks are taken in id order** (deadlock avoidance); purchase receipts of sales-linked POs
  lock PO → sales order → balances.

## Logistics & printing (D-22)
- **Decided — 运单 (delivery)** is a tracking record attached 1:1 to a posted sales shipment (prefix YD): pending →
  in_transit → delivered, plus exception; events are append-only. Proof of delivery records the signer and signed quantity
  per shipment line (default = settled qty) and photos/scans as attachments (`delivery`, category `pod`). A signed quantity
  that differs from the settled quantity only **flags** the delivery — the posted shipment is never changed; corrections
  go through sales returns.
- **Provisional — Compliance checks on dispatch:** shipments containing products flagged hazardous require a vehicle marked
  as a hazmat vehicle; providers/vehicles/drivers with an expired licence/permit/qualification cannot be assigned. These
  are operational guards, not a claim of regulatory compliance.
- **Decided — Print/PDF:** one server-side data builder (`services/printing.py`) feeds the browser print page and the PDF
  (reportlab, built-in CID font STSong-Light, no font files). Delivery notes show ordered (entry unit + base), delivered
  (physical) and settlement quantities, batch and package count; prices only with `sales:price` and when requested
  (warehouse copy has none). Amounts in words (大写) on orders and quotations.

## Chemical documents & quality (D-23)
- **Decided — Document library:** SDS/TDS per product, versioned (a new active version in the same language marks older
  ones 已替代); COA per product **batch** (batch required; source supplier defaulted from the batch master). Files are
  attachments; metadata (version, dates, key test results) is structured. The batch trace shows the batch's COA, the
  product's current SDS/TDS and complaints.
- **Decided — Qualifications (资质证照)** for suppliers, customers and our own company, with expiry. Alerts (合规预警) cover:
  qualifications and the legacy supplier licence field, logistics provider/vehicle/driver permits, SDS review dates,
  hazardous products without an active SDS, batches in stock without COA, batch expiry/holds, open complaints. Lead time =
  tenant setting `cert_alert_days` (default 60).
- **Provisional — Hold rights:** anyone with `quality:write` (incl. sales registering a complaint) may freeze a batch;
  releasing a hold needs `quality:release` (仓管/总经理/管理员).
- **Provisional:** expired qualifications **warn only** (they do not block orders); dispatch is blocked only for expired
  logistics permits (D-22). Which certificates are mandatory per product/party needs customer confirmation.
- **Decided — Complaints (TS):** open → investigating → resolved (requires root cause + resolution) → closed. Registering a
  complaint can freeze the batch at once (audited hold). The impact view lists every customer that received the batch
  (net of returns) and remaining stock, as the basis for a recall/notification. Financial remedies use the existing
  return documents; complaints never post anything themselves.

## Business intelligence (D-24)
- **Decided:** all reports are computed on request from posted documents and the movement ledger (no stored aggregates),
  so they always reconcile with documents; every row drills down to its source documents. Revenue is recognised on
  shipment (net of returns, by document date). Profit columns follow D-18.
- **Decided — Inventory valuation at a date** is rebuilt from movements (sum up to the date, physical warehouses only).
  Turnover = period COGS (sales out − sales returns at cost) ÷ average of opening and closing value; "stagnant" = stock
  on hand with no sales shipment for 90 days (parameter).
- **Decided — Supplier price comparison** uses base-unit tax-inclusive prices (entry price ÷ unit factor) from approved
  purchase orders plus currently valid supplier quotations; the cheapest valid quote/last price is marked 最优.
- **Decided — Collections** count non-voided receipts by receipt date; DSO = AR balance ÷ (90-day sales ÷ 90).
- **Decided — Risk alerts** (also the dashboard's 经营预警) combine overdue AR, credit-limit breaches, low/negative-margin
  orders (30 days), late deliveries/purchases, delivery exceptions and POD variances, stagnant/low stock, batch expiry and
  holds, uninvoiced AR > 30 days, unallocated receipts, and compliance alerts (D-23) — each section only for users with
  the matching permission. Salespeople without `sales:read_all` see only their own figures.

## Sales controls
- **Provisional — Credit limit** (0 = unlimited). On approval, exposure = AR balance + unshipped approved orders + this order.
  Exceeding requires `credit:override` (总经理/管理员) and is written to the audit log.
- **Provisional — Low-margin alert threshold 5%** (tenant setting), on expected or actual margin.
- **Provisional — Expected cost** snapshot at order save = current weighted average stock cost, falling back to the product's
  reference purchase price.

## Permissions (D-09 Provisional)
Roles: admin, manager(总经理), sales, purchaser, warehouse, finance — mapping in `app/permissions.py`.
Sales users see only orders where they are salesperson or creator (`sales:read_all` lifts this). Cost fields are removed
from API responses without `cost:view`. Role matrix needs customer review.

## Sensitive commercial data (D-19, Provisional)
- `sales:price` (sales, finance, manager, admin): customer selling prices/amounts on sales documents, sales price history,
  sales KPIs. Warehouse staff can ship orders but see quantities only.
- `profit:view` (finance, manager, admin): profit figures on orders, dashboard and BI reports.
- Purchasers: no sales-order access; `/api/procurement/demand` gives open sales quantities, customer and dates only.
  They keep `cost:view` (purchase/inventory cost) and `charge:write` (late freight on receipts).

## Compliance
- Hazardous flag and supplier licence/expiry are recorded and alerted on. **No regulatory compliance is claimed.** Hazardous
  chemical catalogue rules, 易制毒/易制爆 controls, and purchase permits require customer validation before implementation.
