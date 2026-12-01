# Product scope

ChemERP targets small/medium chemical materials trading, wholesale and distribution companies in China (first customer currently
on 管家婆云进销存). Goal: a faster, industry-specific operational ERP that can grow into a vertical AI SaaS.

## Implemented in V0.1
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

## Planned (prioritised)
1. Late freight invoices (allocate to already received goods), freight billed to customers, delivery notes with weights.
2. Bank account transfers; expense records; un-allocate without voiding; invoice import from the e-invoice platform.
3. Customer-specific price lists; quotations/inquiries; sales & purchase contracts.
4. Printable templates (delivery note, order, statement) with PDF export; configurable numbering.
5. Warehouse transfers, stock counting workflow, batch hold/quality status, expiry alerts, product documents (SDS/TDS/COA).
6. Hard reservation of stock received for a specific sales order.
7. BI reports: product/customer profitability, salesperson performance, inventory turnover, price trends.
8. Opening stock / customer / supplier Excel import; data backup/restore tooling; period close.
9. AI assistance (drafts only, never auto-posting): WeChat message → order draft, document OCR, payment matching suggestions.
