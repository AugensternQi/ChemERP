import { Navigate, Route, Routes } from 'react-router-dom'
import AppLayout from './components/AppLayout'
import { useAuth } from './store/auth'
import Login from './pages/Login'
import { lazy, Suspense } from 'react'
import { Skeleton } from 'antd'

const L = (loader: () => Promise<any>, name = 'default') => lazy<React.ComponentType<any>>(() => loader().then((m) => ({ default: m[name] })))
const Dashboard = L(() => import('./pages/Dashboard'))
const Products = L(() => import('./pages/master'), 'Products')
const Customers = L(() => import('./pages/master'), 'Customers')
const Suppliers = L(() => import('./pages/master'), 'Suppliers')
const Warehouses = L(() => import('./pages/master'), 'Warehouses')
const Accounts = L(() => import('./pages/master'), 'Accounts')
const OrderForm = L(() => import('./pages/trade/OrderForm'))
const OrderDetail = L(() => import('./pages/trade/OrderDetail'))
const OrderList = L(() => import('./pages/trade/lists'), 'OrderList')
const DocList = L(() => import('./pages/trade/lists'), 'DocList')
const Stock = L(() => import('./pages/inventory'), 'Stock')
const Movements = L(() => import('./pages/inventory'), 'Movements')
const Adjustments = L(() => import('./pages/inventory'), 'Adjustments')
const PartyBalances = L(() => import('./pages/finance'), 'PartyBalances')
const Payments = L(() => import('./pages/finance'), 'Payments')
const Aging = L(() => import('./pages/finance'), 'Aging')
const Invoices = L(() => import('./pages/finance/invoices'), 'Invoices')
const OpeningBalances = L(() => import('./pages/finance/opening'), 'OpeningBalances')
const Users = L(() => import('./pages/system'), 'Users')
const AuditLogs = L(() => import('./pages/system'), 'AuditLogs')
const Settings = L(() => import('./pages/system'), 'Settings')
const DataImports = L(() => import('./pages/system/imports'))
const Demand = L(() => import('./pages/trade/demand'))
const PrintPage = L(() => import('./pages/Print'))
const SalesReport = L(() => import('./pages/reports'), 'SalesReport')
const ProfitReport = L(() => import('./pages/reports'), 'ProfitReport')
const PurchaseReport = L(() => import('./pages/reports'), 'PurchaseReport')
const SalespersonReport = L(() => import('./pages/reports'), 'SalespersonReport')
const InventoryReport = L(() => import('./pages/reports'), 'InventoryReport')
const CollectionsReport = L(() => import('./pages/reports'), 'CollectionsReport')
const RiskReport = L(() => import('./pages/reports'), 'RiskReport')
const QualityDocuments = L(() => import('./pages/quality'), 'QualityDocuments')
const Qualifications = L(() => import('./pages/quality'), 'Qualifications')
const Complaints = L(() => import('./pages/quality'), 'Complaints')
const ComplianceAlerts = L(() => import('./pages/quality'), 'ComplianceAlerts')
const Providers = L(() => import('./pages/logistics'), 'Providers')
const Vehicles = L(() => import('./pages/logistics'), 'Vehicles')
const Drivers = L(() => import('./pages/logistics'), 'Drivers')
const Deliveries = L(() => import('./pages/logistics'), 'Deliveries')
const Inquiries = L(() => import('./pages/commercial'), 'Inquiries')
const Quotations = L(() => import('./pages/commercial'), 'Quotations')
const SupplierQuotes = L(() => import('./pages/commercial'), 'SupplierQuotes')
const Contracts = L(() => import('./pages/commercial'), 'Contracts')
const Batches = L(() => import('./pages/inventory/stock'), 'Batches')
const Transfers = L(() => import('./pages/inventory/stock'), 'Transfers')
const Counts = L(() => import('./pages/inventory/stock'), 'Counts')
const CountDetail = L(() => import('./pages/inventory/stock'), 'CountDetail')
const Reservations = L(() => import('./pages/inventory/stock'), 'Reservations')
const Trace = L(() => import('./pages/inventory/stock'), 'Trace')
const CostAdjustments = L(() => import('./pages/trade/lists'), 'CostAdjustments')

function RequireAuth({ children }: { children: React.ReactNode }) {
  const token = useAuth((s) => s.token)
  return token ? <>{children}</> : <Navigate to="/login" replace />
}

function Home() {
  const perms = useAuth((s) => s.user?.permissions ?? [])
  return perms.includes('dashboard:view') ? <Dashboard /> : <Navigate to="/inventory" replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/print/:type/:id" element={<RequireAuth><Suspense fallback={<Skeleton active />}><PrintPage /></Suspense></RequireAuth>} />
      <Route element={<RequireAuth><Suspense fallback={<Skeleton active style={{ padding: 24 }} />}><AppLayout /></Suspense></RequireAuth>}>
        <Route index element={<Home />} />
        <Route path="products" element={<Products />} />
        <Route path="customers" element={<Customers />} />
        <Route path="suppliers" element={<Suppliers />} />
        <Route path="warehouses" element={<Warehouses />} />
        <Route path="accounts" element={<Accounts />} />
        <Route path="sales/orders" element={<OrderList kind="sales" key="so" />} />
        <Route path="sales/orders/new" element={<OrderForm kind="sales" key="so-new" />} />
        <Route path="sales/orders/:id" element={<OrderDetail kind="sales" key="so-d" />} />
        <Route path="sales/orders/:id/edit" element={<OrderForm kind="sales" key="so-e" />} />
        <Route path="sales/inquiries" element={<Inquiries />} />
        <Route path="sales/quotations" element={<Quotations />} />
        <Route path="sales/contracts" element={<Contracts kind="sales" key="ctr-s" />} />
        <Route path="purchase/quotes" element={<SupplierQuotes />} />
        <Route path="purchase/contracts" element={<Contracts kind="purchase" key="ctr-p" />} />
        <Route path="reports/sales" element={<SalesReport />} />
        <Route path="reports/profit" element={<ProfitReport />} />
        <Route path="reports/purchase" element={<PurchaseReport />} />
        <Route path="reports/salesperson" element={<SalespersonReport />} />
        <Route path="reports/inventory" element={<InventoryReport />} />
        <Route path="reports/collections" element={<CollectionsReport />} />
        <Route path="reports/risks" element={<RiskReport />} />
        <Route path="quality/documents" element={<QualityDocuments />} />
        <Route path="quality/qualifications" element={<Qualifications />} />
        <Route path="quality/complaints" element={<Complaints />} />
        <Route path="quality/alerts" element={<ComplianceAlerts />} />
        <Route path="logistics/deliveries" element={<Deliveries />} />
        <Route path="logistics/providers" element={<Providers />} />
        <Route path="logistics/vehicles" element={<Vehicles />} />
        <Route path="logistics/drivers" element={<Drivers />} />
        <Route path="sales/shipments" element={<DocList kind="sales" type="fulfil" key="ssh" />} />
        <Route path="sales/returns" element={<DocList kind="sales" type="return" key="srt" />} />
        <Route path="purchase/orders" element={<OrderList kind="purchase" key="po" />} />
        <Route path="purchase/orders/new" element={<OrderForm kind="purchase" key="po-new" />} />
        <Route path="purchase/orders/:id" element={<OrderDetail kind="purchase" key="po-d" />} />
        <Route path="purchase/orders/:id/edit" element={<OrderForm kind="purchase" key="po-e" />} />
        <Route path="purchase/receipts" element={<DocList kind="purchase" type="fulfil" key="prc" />} />
 <Route path="purchase/demand" element={<Demand />} />
        <Route path="purchase/cost-adjustments" element={<CostAdjustments />} />
        <Route path="purchase/returns" element={<DocList kind="purchase" type="return" key="prt" />} />
        <Route path="inventory" element={<Stock />} />
        <Route path="inventory/movements" element={<Movements />} />
        <Route path="inventory/adjustments" element={<Adjustments />} />
        <Route path="inventory/batches" element={<Batches />} />
        <Route path="inventory/transfers" element={<Transfers />} />
        <Route path="inventory/counts" element={<Counts />} />
        <Route path="inventory/counts/:id" element={<CountDetail />} />
        <Route path="inventory/reservations" element={<Reservations />} />
        <Route path="inventory/trace" element={<Trace />} />
        <Route path="finance/receivables" element={<PartyBalances kind="AR" key="ar" />} />
        <Route path="finance/payables" element={<PartyBalances kind="AP" key="ap" />} />
        <Route path="finance/receipts" element={<Payments kind="AR" key="rec" />} />
        <Route path="finance/payments" element={<Payments kind="AP" key="pay" />} />
        <Route path="finance/aging" element={<Aging />} />
        <Route path="finance/opening" element={<OpeningBalances />} />
        <Route path="finance/invoices/out" element={<Invoices dir="out" key="inv-out" />} />
        <Route path="finance/invoices/in" element={<Invoices dir="in" key="inv-in" />} />
        <Route path="system/users" element={<Users />} />
        <Route path="system/audit" element={<AuditLogs />} />
        <Route path="system/settings" element={<Settings />} />
        <Route path="system/imports" element={<DataImports />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
