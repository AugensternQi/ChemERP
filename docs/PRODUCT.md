# Product scope

ChemERP targets small/medium chemical materials trading, wholesale and distribution companies in China (first customer currently
on 管家婆云进销存). Goal: a faster, industry-specific operational ERP that can grow into a vertical AI SaaS.

## Implemented in V0.1–V0.2
- **Platform**: tenant-aware data model, JWT login (企业编码 + 用户名), 6 preset roles, backend permission checks,
  cost/profit visibility, sales record-level visibility, audit log, system settings (tolerance, margin threshold).
- **Master data**: products (CAS, aliases, brand/manufacturer, grade, spec, purity, base & package units, reference prices,
  safety stock, hazardous flag), categories, customers (terms, credit limit, salesperson, invoicing/bank info), suppliers
  (terms, licence & expiry), warehouses, bank/cash accounts. Search, sort, column settings, batch enable/disable, Excel export,
  product Excel import.
- **Purchasing**: purchase orders (draft → approve → partial/complete → close/cancel), partial receipts with batch numbers,
  purchase returns, AP creation, price history.
- **Sales**: sales orders with credit-limit check, expected profit, historical price lookup, copy order, partial shipments
  (FIFO or chosen batch), logistics fields, sales returns, AR creation, order profitability & low-margin alert.
- **Inventory**: on hand / reserved / available / in-transit, batch balances, immutable movement ledger with Excel export,
  adjustments (opening, count, damage), low-stock alerts.
- **Finance**: AR/AP balances, open items, receipts & payments with automatic or manual allocation, advances, statements
  (对账单, printable), receivable aging, account balances, payment void with reason (allocations reversed, audit kept),
  sales/purchase invoice registration (数电/专票/普票) with partial & red-letter invoices, 已开票/未开票 tracking per
  document, party and order. Opening AR/AP import from Excel (template, validation preview, auto-create parties,
  carried-over advances, void & re-import) and “冲抵贷项” to apply unused credits.
- **Dashboard**: 30-day & month sales and gross profit, AR/AP, overdue, inventory value, pending orders, trend chart,
  top customers, alerts (low stock, overdue, supplier licence expiry), recent activity.
- **UX**: Simplified Chinese, collapsible sidebar, global search (⌘K) incl. CAS numbers, `/` to focus table search,
  Alt+N add line / Ctrl+Enter save in order forms, print styles for orders/statements.

- **Data migration**: Excel import with preview for customers, suppliers, opening stock (warehouse/batch/qty/cost or
  amount, total valuation) and opening bank/cash balances; 数据导入 hub with history of every import.
- **Chemical trading**: multi-unit entry (吨/桶/kg …) with exact per-unit pricing, delivered vs settlement quantities on
  receipts/shipments, freight & handling (landed cost allocation; outbound freight in order profit), sales-linked purchasing
  with shortage suggestions, supplier direct shipment (one confirmation posts both sides).

## Added in V0.3
- **Costs & profit**: late freight/handling after posting (费用补录: in-stock share revalues the batch, sold share → COGS),
  freight billed to customers (separate receivable), profit shown as 含税价差 / 确认毛利（不含税）/ 运费后贡献 / 回款,
  configurable quantity tolerances, purchasers see sales demand without prices (采购需求).
- **Inventory control**: batch master (production/expiry dates, quality hold), FEFO picking, hard reservations (锁库) incl.
  automatic allocation of sales-linked purchases, warehouse transfers, stock counts (snapshot → count → post 盘盈/盘亏),
  batch traceability (supplier ← batch → customers, documents, complaints).
- **Pre-sales & agreements**: customer inquiries (incl. prospects, lost reasons), sales quotations with validity/expiry and
  conversion to orders, supplier quotations with conversion to purchase orders, sales/purchase contracts (framework or
  with lines, activation, execution tracking, order linking), file attachments on all key records.
- **Logistics**: carriers, vehicles (hazmat flag, permits), drivers (qualifications), 运单 per shipment with tracking events,
  exceptions and proof of delivery (signed quantities, POD scans); dispatch blocked for non-hazmat vehicles carrying
  hazardous goods or expired permits. Chinese print templates (送货单 with ordered/delivered/settled quantities, 销售订单,
  采购订单, 报价单, 入库单) and server-side PDF.
- **Chemical compliance**: SDS/TDS (versioned) and COA (per batch) library, qualifications for suppliers/customers/own
  company, compliance alerts (expiring certificates & permits, SDS review, missing SDS/COA, batch expiry/holds), quality
  complaints with batch hold, affected-customer trace, root cause and corrective action.
- **Business intelligence**: sales trend (booked vs shipped, ex-VAT gross profit), profitability by product / customer /
  salesperson / category with drill-down to documents, purchase trend, supplier price comparison (history + valid quotes),
  salesperson performance (revenue, margin, collections, overdue, quote conversion), inventory turnover / stagnant stock,
  valuation at any date, cash collection & DSO, consolidated operational risk alerts (also on the dashboard).

## Planned (prioritised, next phase — not started)
1. Customer validation of provisional rules (DECISIONS.md) with real (anonymised) workflows.
2. Bank transfers, expense records, un-allocate without voiding, e-invoice platform import, period close.
3. Customer price lists; configurable document numbering and print layouts; e-signature of POD.
4. Data backup/restore tooling; Docker/CI verification; performance work for large tenants.
5. AI assistance (drafts only, never auto-posting).
