import {
  AppstoreOutlined, AuditOutlined, CarOutlined, LineChartOutlined, SafetyCertificateOutlined, BankOutlined, DashboardOutlined, DatabaseOutlined, LogoutOutlined,
  MenuFoldOutlined, MenuUnfoldOutlined, SearchOutlined, SettingOutlined, ShoppingCartOutlined, ShopOutlined, UserOutlined,
} from '@ant-design/icons'
import { AutoComplete, Avatar, Dropdown, Input, Layout, Menu, Skeleton, Space, Tag } from 'antd'
import { Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { http } from '../api/client'
import { useAuth, useCan, useUi } from '../store/auth'
import { ROLE_COLORS } from '../utils/labels'
import { Logo } from './Logo'

const { Sider, Header, Content } = Layout

interface Item { key: string; label: string; perm?: string; icon?: React.ReactNode; children?: Item[] }

const MENU: Item[] = [
  { key: '/', label: '工作台', icon: <DashboardOutlined />, perm: 'dashboard:view' },
  { key: 'reports', label: '经营分析', icon: <LineChartOutlined />, children: [
    { key: '/reports/risks', label: '风险预警', perm: 'dashboard:view' }, { key: '/reports/sales', label: '销售分析', perm: 'sales:price' },
    { key: '/reports/profit', label: '盈利分析', perm: 'profit:view' }, { key: '/reports/salesperson', label: '业务员绩效', perm: 'sales:price' },
    { key: '/reports/purchase', label: '采购与比价', perm: 'cost:view' }, { key: '/reports/inventory', label: '库存分析', perm: 'cost:view' },
    { key: '/reports/collections', label: '回款分析', perm: 'finance:read' }, { key: '/finance/aging', label: '应收账龄', perm: 'finance:read' }] },
  { key: 'sales', label: '销售管理', icon: <ShopOutlined />, perm: 'sales:read', children: [
    { key: '/sales/inquiries', label: '客户询价' }, { key: '/sales/quotations', label: '销售报价', perm: 'sales:price' },
    { key: '/sales/contracts', label: '销售合同', perm: 'sales:price' },
    { key: '/sales/orders', label: '销售订单' }, { key: '/sales/shipments', label: '销售出库单' },
    { key: '/sales/returns', label: '销售退货单' }] },
  { key: 'purchase', label: '采购管理', icon: <ShoppingCartOutlined />, perm: 'purchase:read', children: [
    { key: '/purchase/demand', label: '采购需求（以销定采）' }, { key: '/purchase/quotes', label: '供应商报价', perm: 'cost:view' },
    { key: '/purchase/contracts', label: '采购合同' },
    { key: '/purchase/orders', label: '采购订单' }, { key: '/purchase/receipts', label: '采购入库单' },
    { key: '/purchase/returns', label: '采购退货单' }, { key: '/purchase/cost-adjustments', label: '费用补录单', perm: 'charge:write' }] },
  { key: 'inventory', label: '库存管理', icon: <DatabaseOutlined />, perm: 'inventory:read', children: [
    { key: '/inventory', label: '库存查询' }, { key: '/inventory/batches', label: '批次管理' },
    { key: '/inventory/trace', label: '批次追溯' }, { key: '/inventory/reservations', label: '锁库记录' },
    { key: '/inventory/transfers', label: '库存调拨' }, { key: '/inventory/counts', label: '库存盘点' },
    { key: '/inventory/movements', label: '库存流水' }, { key: '/inventory/adjustments', label: '库存调整' }] },
  { key: 'quality', label: '质量合规', icon: <SafetyCertificateOutlined />, perm: 'quality:read', children: [
    { key: '/quality/alerts', label: '合规预警' }, { key: '/quality/documents', label: '化学品文件（SDS/TDS/COA）' },
    { key: '/quality/qualifications', label: '资质证照' }, { key: '/quality/complaints', label: '质量投诉' }] },
  { key: 'logistics', label: '物流管理', icon: <CarOutlined />, perm: 'sales:read', children: [
    { key: '/logistics/deliveries', label: '发货跟踪' }, { key: '/logistics/providers', label: '物流商', perm: 'master:read' },
    { key: '/logistics/vehicles', label: '车辆', perm: 'master:read' }, { key: '/logistics/drivers', label: '司机', perm: 'master:read' }] },
  { key: 'finance', label: '财务结算', icon: <BankOutlined />, perm: 'finance:read', children: [
    { key: '/finance/receivables', label: '应收账款' }, { key: '/finance/payables', label: '应付账款' },
    { key: '/finance/receipts', label: '收款单' }, { key: '/finance/payments', label: '付款单' },
    { key: '/finance/invoices/out', label: '销项发票' }, { key: '/finance/invoices/in', label: '进项发票' },
    { key: '/finance/aging', label: '应收账龄' }, { key: '/finance/opening', label: '期初应收应付' }] },
  { key: 'master', label: '基础资料', icon: <AppstoreOutlined />, perm: 'master:read', children: [
    { key: '/products', label: '商品' }, { key: '/customers', label: '客户' }, { key: '/suppliers', label: '供应商' },
    { key: '/warehouses', label: '仓库' }, { key: '/accounts', label: '资金账户' }] },
  { key: 'system', label: '系统管理', icon: <SettingOutlined />, children: [
    { key: '/system/imports', label: '数据导入', perm: 'master:read' },
    { key: '/system/users', label: '用户与权限', perm: 'user:manage' }, { key: '/system/audit', label: '操作日志', perm: 'audit:view' },
    { key: '/system/settings', label: '系统参数', perm: 'user:manage' }] },
]

const TYPE_LABEL: Record<string, string> = { product: '商品', customer: '客户', supplier: '供应商', sales_order: '销售单', purchase_order: '采购单' }
const TYPE_PATH: Record<string, (id: number) => string> = {
  product: (id) => `/products?id=${id}`, customer: (id) => `/customers?id=${id}`, supplier: (id) => `/suppliers?id=${id}`,
  sales_order: (id) => `/sales/orders/${id}`, purchase_order: (id) => `/purchase/orders/${id}`,
}

function GlobalSearch() {
  const nav = useNavigate()
  const [opts, setOpts] = useState<any[]>([])
  const [val, setVal] = useState('')
  const ref = useRef<any>(null)
  const timer = useRef<any>(null)
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); ref.current?.focus() }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [])
  const search = (q: string) => {
    clearTimeout(timer.current)
    if (!q.trim()) return setOpts([])
    timer.current = setTimeout(async () => {
      const { data } = await http.get('/search', { params: { q } })
      setOpts(data.items.map((it: any) => ({
        value: `${it.type}:${it.id}`,
        label: (<div className="search-opt"><Tag variant="filled">{TYPE_LABEL[it.type]}</Tag><b>{it.title}</b><span className="muted small"> {it.sub}</span></div>),
      })))
    }, 200)
  }
  return (
    <AutoComplete value={val} options={opts} style={{ width: 360 }} onSearch={(v) => { setVal(v); search(v) }}
      onSelect={(v: string) => { const [t, id] = v.split(':'); setVal(''); setOpts([]); nav(TYPE_PATH[t](Number(id))) }}>
      <Input ref={ref} prefix={<SearchOutlined className="muted" />} placeholder="搜索商品、CAS号、客户、供应商、单号" suffix={<kbd className="kbd">⌘K</kbd>} allowClear />
    </AutoComplete>
  )
}

export default function AppLayout() {
  const { collapsed, toggle } = useUi()
  const user = useAuth((s) => s.user)!
  const logout = useAuth((s) => s.logout)
  const setUser = useAuth((s) => s.setUser)
  const can = useCan()
  // Refresh role/permissions from the server on load so role changes apply without re-login.
  useEffect(() => { http.get('/auth/me').then((r) => setUser(r.data)).catch(() => undefined) }, [])
  const nav = useNavigate()
  const loc = useLocation()

  const items = useMemo(() => {
    const f = (list: Item[]): any[] => list
      .filter((i) => !i.perm || can(i.perm))
      .map((i) => (i.children ? { ...i, children: f(i.children) } : i))
      .filter((i) => !i.children || i.children.length)
      .map(({ perm, ...rest }) => rest)
    return f(MENU)
  }, [user])

  const selected = useMemo(() => {
    const all = MENU.flatMap((m) => (m.children ? m.children : [m])).map((m) => m.key)
    return all.filter((k) => k === loc.pathname || (k !== '/' && loc.pathname.startsWith(k + '/'))).sort((a, b) => b.length - a.length).slice(0, 1)
  }, [loc.pathname])
  const openKey = MENU.find((m) => m.children?.some((c) => selected.includes(c.key)))?.key

  return (
    <Layout className="app-layout">
      <Sider collapsible collapsed={collapsed} trigger={null} width={216} collapsedWidth={64} className="app-sider">
        <Logo collapsed={collapsed} />
        <Menu theme="dark" mode="inline" items={items} selectedKeys={selected} defaultOpenKeys={openKey ? [openKey] : []}
          onClick={(e) => nav(e.key)} />
      </Sider>
      <Layout>
        <Header className="app-header">
          <Space size={16}>
            <span className="icon-btn" onClick={toggle}>{collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}</span>
            <GlobalSearch />
          </Space>
          <Space size={16}>
            <span className="tenant-name">{user.tenant.name}</span>
            <Dropdown menu={{ items: [
              { key: 'role', label: <span>角色：<Tag color={ROLE_COLORS[user.role]}>{user.role_label}</Tag></span>, disabled: true },
              { type: 'divider' },
              { key: 'logout', icon: <LogoutOutlined />, label: '退出登录', onClick: () => { logout(); nav('/login') } },
            ] }}>
              <Space className="user-chip">
                <Avatar size={28} icon={<UserOutlined />} style={{ background: '#0b6e75' }} />
                <span>{user.display_name}</span>
              </Space>
            </Dropdown>
          </Space>
        </Header>
        <Content className="app-content">
          <Suspense fallback={<Skeleton active />}><Outlet /></Suspense>
        </Content>
      </Layout>
    </Layout>
  )
}
export { AuditOutlined }
