import { ExclamationCircleOutlined } from '@ant-design/icons'
import { Card, Col, DatePicker, Drawer, Empty, Row, Segmented, Select, Skeleton, Space, Statistic, Table, Tag, Tooltip } from 'antd'
import { useQuery } from '@tanstack/react-query'
import ReactECharts from 'echarts-for-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { http } from '../../api/client'
import { EntitySelect } from '../../components/EntitySelect'
import { Money, PageHeader, Pct, Qty } from '../../components/common'
import { useCan } from '../../store/auth'
import { fmt } from '../../utils/decimal'
import { bizToday, dayjs, toApiDate } from '../../utils/date'

type Range = [any, any]
const useRange = (days = 30): [Range, (r: Range) => void] => {
  const t = bizToday()
  return useState<Range>([dayjs(t).subtract(days - 1, 'day'), t])
}
const rp = (r: Range) => ({ date_from: toApiDate(r[0]), date_to: toApiDate(r[1]) })
const RangeBox = ({ v, on }: { v: Range; on: (r: Range) => void }) => (
  <DatePicker.RangePicker value={v} allowClear={false} onChange={(x) => x && on(x as Range)} presets={[
    { label: '近7天', value: [dayjs(bizToday()).subtract(6, 'day'), bizToday()] }, { label: '近30天', value: [dayjs(bizToday()).subtract(29, 'day'), bizToday()] },
    { label: '本月', value: [dayjs(bizToday()).startOf('month'), bizToday()] }, { label: '近90天', value: [dayjs(bizToday()).subtract(89, 'day'), bizToday()] },
    { label: '本年', value: [dayjs(bizToday()).startOf('year'), bizToday()] }]} />)
const K = ({ t, v, sub, pct }: { t: string; v?: string | null; sub?: React.ReactNode; pct?: boolean }) => (
  <Card size="small" className="kpi-card"><div className="kpi-title">{t}</div><div className="kpi-value">{v == null ? '-' : pct ? <Pct v={v} /> : <span className="num">¥{fmt(v)}</span>}</div>{sub && <div className="kpi-sub">{sub}</div>}</Card>)
const yAxis = { type: 'value', splitLine: { lineStyle: { color: '#eef1f4' } }, axisLabel: { formatter: (v: number) => (Math.abs(v) >= 10000 ? `${v / 10000}万` : v) } }
const chartBase = (cats: string[]) => ({ grid: { left: 60, right: 20, top: 36, bottom: 28 }, tooltip: { trigger: 'axis' }, legend: { top: 0 },
  xAxis: { type: 'category', data: cats, axisTick: { show: false } }, yAxis })
function useR(url: string, params: any, enabled = true) {
  return useQuery({ queryKey: [url, params], enabled, queryFn: async () => (await http.get(url, { params })).data })
}

// ================================================================== sales analysis
export function SalesReport() {
  const can = useCan()
  const [r, setR] = useRange()
  const [g, setG] = useState('day')
  const [f, setF] = useState<any>({})
  const { data } = useR('/reports/sales-trend', { ...rp(r), granularity: g, ...f })
  const t = data?.totals
  return (
    <>
      <PageHeader title="销售分析" sub={<span className="muted small">按出库确认收入（含税），确认毛利为不含税口径；数据来自已过账单据</span>} />
      <Card size="small" style={{ marginBottom: 12 }}><Space wrap>
        <RangeBox v={r} on={setR} />
        <Segmented value={g} onChange={(v) => setG(v as string)} options={[{ value: 'day', label: '按日' }, { value: 'week', label: '按周' }, { value: 'month', label: '按月' }]} />
        <EntitySelect kind="customers" allowClear placeholder="客户" style={{ width: 200 }} value={f.customer_id} onChange={(id) => setF({ ...f, customer_id: id })} />
        <EntitySelect kind="products" allowClear placeholder="商品" style={{ width: 220 }} value={f.product_id} onChange={(id) => setF({ ...f, product_id: id })} />
      </Space></Card>
      {!data ? <Skeleton active /> : <>
        <Row gutter={[12, 12]}>
          <Col xs={12} lg={4}><K t="销售收入（含税）" v={t.revenue} sub={`不含税 ¥${fmt(t.revenue_net)}`} /></Col>
          {t.spread !== undefined && <>
            <Col xs={12} lg={4}><K t="含税价差" v={t.spread} /></Col>
            <Col xs={12} lg={4}><K t="确认毛利（不含税）" v={t.gross_profit} sub={<>毛利率 <Pct v={t.margin} /></>} /></Col>
            <Col xs={12} lg={4}><K t="运费后贡献" v={t.contribution} sub={<>运费收入 ¥{fmt(t.freight_income)} · 支出 ¥{fmt(t.freight)}</>} /></Col>
            <Col xs={12} lg={4}><K t="补录成本（期间）" v={t.late_cost} /></Col></>}
          <Col xs={12} lg={4}><Card size="small" className="kpi-card"><div className="kpi-title">出库订单数</div><div className="kpi-value num">{data.series.reduce((s: number, x: any) => s + x.orders, 0)}</div></Card></Col>
        </Row>
        <Card size="small" style={{ marginTop: 12 }} title="收入与毛利趋势">
          <ReactECharts style={{ height: 320 }} notMerge option={{ ...chartBase(data.series.map((x: any) => x.period.slice(g === 'month' ? 0 : 5, g === 'month' ? 7 : 10))),
            series: [{ name: '出库收入', type: 'bar', data: data.series.map((x: any) => Number(x.revenue)), itemStyle: { color: '#0b6e75' }, barMaxWidth: 18 },
              { name: '接单金额', type: 'line', data: data.series.map((x: any) => Number(x.booked)), itemStyle: { color: '#64748b' }, lineStyle: { type: 'dashed' } },
              ...(can('profit:view') ? [{ name: '确认毛利', type: 'line', smooth: true, data: data.series.map((x: any) => Number(x.gross_profit)), itemStyle: { color: '#f59e0b' } }] : [])] }} />
        </Card>
      </>}
    </>
  )
}

// ================================================================== profitability
const DIM = [{ value: 'product', label: '按商品' }, { value: 'customer', label: '按客户' }, { value: 'salesperson', label: '按业务员' }, { value: 'category', label: '按分类' }]
export function ProfitReport() {
  const nav = useNavigate()
  const [r, setR] = useRange(90)
  const [dim, setDim] = useState('product')
  const [drill, setDrill] = useState<any>(null)
  const { data } = useR('/reports/profitability', { ...rp(r), dim })
  const { data: dd } = useR('/reports/drill', { ...rp(r), dim, key: drill?.key ?? undefined }, !!drill)
  const t = data?.totals
  return (
    <>
      <PageHeader title="盈利分析" sub={<span className="muted small">含税价差 / 确认毛利（不含税）/ 运费后贡献分开列示；点击行查看来源单据</span>} />
      <Card size="small" style={{ marginBottom: 12 }}><Space wrap><RangeBox v={r} on={setR} /><Segmented value={dim} onChange={(v) => setDim(v as string)} options={DIM} /></Space></Card>
      {!data ? <Skeleton active /> : <>
        <Row gutter={[12, 12]} style={{ marginBottom: 12 }}>
          <Col xs={12} lg={6}><K t="收入（含税）" v={t.revenue} /></Col><Col xs={12} lg={6}><K t="含税价差" v={t.spread} /></Col>
          <Col xs={12} lg={6}><K t="确认毛利" v={t.gross_profit} sub={<>毛利率 <Pct v={t.margin} /></>} /></Col>
          <Col xs={12} lg={6}><K t="运费后贡献" v={t.contribution} sub={<>贡献率 <Pct v={t.contribution_margin} />{Number(t.late_cost) ? ` · 含补录成本 ¥${fmt(t.late_cost)}` : ''}</>} /></Col>
        </Row>
        <Card size="small">
          <Table<any> size="small" rowKey={(x) => String(x.key)} dataSource={data.items} pagination={{ pageSize: 20 }} scroll={{ x: 'max-content' }}
            onRow={(x) => ({ onClick: () => setDrill(x), style: { cursor: 'pointer' } })}
            columns={[
              { title: DIM.find((d) => d.value === dim)?.label.slice(1), dataIndex: 'name', fixed: 'left' },
              ...(dim === 'product' ? [{ title: '数量', dataIndex: 'qty', align: 'right' as const, render: (v: string) => <Qty v={v} /> }] : []),
              { title: '订单数', dataIndex: 'orders', align: 'right' },
              { title: '收入（含税）', dataIndex: 'revenue', align: 'right', sorter: (a, b) => Number(a.revenue) - Number(b.revenue), render: (v) => <Money v={v} /> },
              { title: '成本', dataIndex: 'cost', align: 'right', render: (v) => <Money v={v} /> },
              { title: '含税价差', dataIndex: 'spread', align: 'right', sorter: (a, b) => Number(a.spread) - Number(b.spread), render: (v) => <Money v={v} color /> },
              { title: '确认毛利', dataIndex: 'gross_profit', align: 'right', sorter: (a, b) => Number(a.gross_profit) - Number(b.gross_profit), render: (v) => <Money v={v} color /> },
              { title: '毛利率', dataIndex: 'margin', align: 'right', sorter: (a, b) => Number(a.margin ?? -9) - Number(b.margin ?? -9), render: (v) => <Pct v={v} /> },
              ...(['customer', 'salesperson'].includes(dim) ? [
                { title: '运费收入', dataIndex: 'freight_income', align: 'right' as const, render: (v: string) => <Money v={v} /> },
                { title: '运费支出', dataIndex: 'freight', align: 'right' as const, render: (v: string) => <Money v={v} /> },
                { title: '运费后贡献', dataIndex: 'contribution', align: 'right' as const, render: (v: string) => <Money v={v} color /> }] : []),
            ]} />
        </Card>
      </>}
      <Drawer open={!!drill} onClose={() => setDrill(null)} size={980} title={drill && `来源单据 · ${drill.name}`}>
        {!dd ? <Skeleton active /> : <>
          <Table<any> size="small" rowKey={(x) => `${x.doc_type}${x.doc_id}${x.product_name}${x.qty}`} dataSource={dd.items} pagination={{ pageSize: 50 }} columns={[
            { title: '日期', dataIndex: 'biz_date' },
            { title: '单号', dataIndex: 'doc_no', render: (v, x) => <a className="mono" onClick={() => nav(`/sales/orders/${x.order_id}`)}>{v}</a> },
            { title: '类型', dataIndex: 'doc_type', render: (v) => v === 'sales_return' ? <Tag color="orange">退货</Tag> : <Tag>出库</Tag> },
            { title: '客户', dataIndex: 'customer_name' }, { title: '商品', dataIndex: 'product_name' },
            { title: '数量', dataIndex: 'qty', align: 'right', render: (v) => <Qty v={v} /> },
            { title: '金额', dataIndex: 'amount', align: 'right', render: (v) => <Money v={v} /> },
            { title: '成本', dataIndex: 'cost', align: 'right', render: (v) => <Money v={v} /> },
            { title: '毛利(不含税)', dataIndex: 'gross_profit', align: 'right', render: (v) => <Money v={v} color /> }]} />
          {dd.charges.length > 0 && <Card size="small" title="运费 / 补录成本" style={{ marginTop: 12 }}>
            <Table<any> size="small" rowKey={(x) => `${x.doc_type}${x.doc_id}${x.kind}`} dataSource={dd.charges} pagination={false} columns={[
              { title: '日期', dataIndex: 'biz_date' }, { title: '单号', dataIndex: 'doc_no', render: (v, x) => <a className="mono" onClick={() => x.order_id && nav(`/sales/orders/${x.order_id}`)}>{v}</a> },
              { title: '类型', dataIndex: 'kind', render: (v) => ({ income: '运费收入', freight: '运费支出', late_cogs: '补录成本' } as any)[v] },
              { title: '金额', dataIndex: 'amount', align: 'right', render: (v) => <Money v={v} /> }]} />
          </Card>}
        </>}
      </Drawer>
    </>
  )
}

// ================================================================== purchase & supplier prices
export function PurchaseReport() {
  const nav = useNavigate()
  const [r, setR] = useRange(90)
  const [pid, setPid] = useState<number>()
  const { data } = useR('/reports/purchase-trend', { ...rp(r), granularity: 'week' })
  const { data: sp } = useR('/reports/supplier-prices', { product_id: pid }, !!pid)
  const suppliers = sp ? [...new Set(sp.points.map((x: any) => x.supplier_name))] as string[] : []
  return (
    <>
      <PageHeader title="采购分析与供应商比价" />
      <Card size="small" style={{ marginBottom: 12 }}><RangeBox v={r} on={setR} /></Card>
      {data && <Row gutter={12}>
        <Col xs={24} xl={16}><Card size="small" title={`采购入库趋势（按周） · 净额 ¥${fmt(data.total)}`}>
          <ReactECharts style={{ height: 280 }} notMerge option={{ ...chartBase(data.series.map((x: any) => x.period.slice(5))),
            series: [{ name: '入库金额', type: 'bar', data: data.series.map((x: any) => Number(x.received)), itemStyle: { color: '#2563eb' }, barMaxWidth: 18 },
              { name: '退货', type: 'bar', data: data.series.map((x: any) => -Number(x.returned)), itemStyle: { color: '#f97316' }, barMaxWidth: 18 },
              { name: '入库费用', type: 'line', data: data.series.map((x: any) => Number(x.charges)), itemStyle: { color: '#64748b' } }] }} />
        </Card></Col>
        <Col xs={24} xl={8}><Card size="small" title="供应商采购额 Top 10">
          {data.top_suppliers.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} /> : data.top_suppliers.map((s: any) => <div key={s.supplier_id} className="rank-row"><span className="rank-name">{s.name}</span><span className="num">¥{fmt(s.amount, 0)}</span></div>)}
        </Card></Col>
      </Row>}
      <Card size="small" title="供应商比价（按基本单位含税价）" style={{ marginTop: 12 }} extra={<EntitySelect kind="products" style={{ width: 280 }} placeholder="选择商品" value={pid} onChange={(id) => setPid(id)} />}>
        {!pid ? <Empty description="选择商品查看各供应商历史成交价与有效报价" /> : !sp ? <Skeleton active /> : <>
          <Table<any> size="small" rowKey="supplier_id" dataSource={sp.items} pagination={false} columns={[
            { title: '供应商', dataIndex: 'supplier_name', render: (v, x) => <Space>{v}{x.supplier_id === sp.best_supplier_id && <Tag color="green">最优</Tag>}</Space> },
            { title: '有效报价', dataIndex: 'quote_price', align: 'right', render: (v, x) => v ? <Tooltip title={`${x.quote_doc_no} 有效期至 ${x.quote_valid_until}`}><a onClick={() => nav(`/purchase/quotes?id=${x.quote_id}`)} className="num">¥{Number(v)}</a></Tooltip> : '-' },
            { title: '报价交期', dataIndex: 'quote_lead_days', render: (v) => (v != null ? `${v}天` : '-') },
            { title: '最近成交价', dataIndex: 'last_price', align: 'right', render: (v, x) => v ? <a className="num" onClick={() => nav(`/purchase/orders/${x.last_order_id}`)}>¥{Number(v)}</a> : '-' },
            { title: '最近日期', dataIndex: 'last_date' },
            { title: '加权均价', dataIndex: 'avg_price', align: 'right', render: (v) => (v ? `¥${Number(v)}` : '-') },
            { title: '最低/最高', render: (_, x) => (x.min_price ? `¥${Number(x.min_price)} / ¥${Number(x.max_price)}` : '-') },
            { title: '采购次数', dataIndex: 'orders', align: 'right' },
            { title: `采购量(${sp.product.base_unit})`, dataIndex: 'qty', align: 'right', render: (v) => <Qty v={v} /> }]} />
          {sp.points.length > 0 && <ReactECharts style={{ height: 260, marginTop: 12 }} notMerge option={{ tooltip: { trigger: 'item' }, legend: { top: 0 }, grid: { left: 50, right: 20, top: 36, bottom: 28 },
            xAxis: { type: 'time' }, yAxis: { type: 'value', scale: true },
            series: suppliers.map((s) => ({ name: s, type: 'line', symbolSize: 8, data: sp.points.filter((x: any) => x.supplier_name === s).map((x: any) => [x.date, Number(x.price)]) })) }} />}
        </>}
      </Card>
    </>
  )
}

// ================================================================== salesperson
export function SalespersonReport() {
  const [r, setR] = useRange(90)
  const { data } = useR('/reports/salesperson', rp(r))
  return (
    <>
      <PageHeader title="业务员绩效" sub={<span className="muted small">出库收入、确认毛利、回款（按收款日期）、逾期应收、报价转化率</span>} />
      <Card size="small" style={{ marginBottom: 12 }}><RangeBox v={r} on={setR} /></Card>
      <Card size="small">
        <Table<any> size="small" rowKey={(x) => String(x.salesperson_id)} dataSource={data?.items} loading={!data} pagination={false} scroll={{ x: 'max-content' }} columns={[
          { title: '业务员', dataIndex: 'name', fixed: 'left' },
          { title: '接单金额', dataIndex: 'booked', align: 'right', render: (v) => <Money v={v} /> }, { title: '订单数', dataIndex: 'orders', align: 'right' },
          { title: '出库收入', dataIndex: 'revenue', align: 'right', render: (v) => <Money v={v} /> },
          { title: '确认毛利', dataIndex: 'gross_profit', align: 'right', render: (v) => <Money v={v} color /> },
          { title: '毛利率', dataIndex: 'margin', align: 'right', render: (v) => <Pct v={v} /> },
          { title: '回款', dataIndex: 'collected', align: 'right', render: (v) => <Money v={v} /> },
          { title: '逾期应收', dataIndex: 'overdue', align: 'right', render: (v) => <span className={Number(v) > 0 ? 'neg' : ''}><Money v={v} /></span> },
          { title: '成交客户', dataIndex: 'customers', align: 'right' },
          { title: '询价/成交', render: (_, x) => `${x.inquiries} / ${x.inquiries_won}` },
          { title: '报价转化', render: (_, x) => <span>{x.quotations_converted}/{x.quotations} <Pct v={x.quote_conversion} /></span> }]} />
      </Card>
    </>
  )
}

// ================================================================== inventory
export function InventoryReport() {
  const nav = useNavigate()
  const [r, setR] = useRange(90)
  const [asOf, setAsOf] = useState<any>(bizToday())
  const [group, setGroup] = useState('category')
  const [onlyStag, setOnlyStag] = useState(false)
  const { data } = useR('/reports/inventory-turnover', rp(r))
  const { data: val } = useR('/reports/inventory-valuation', { as_of: toApiDate(asOf), group })
  return (
    <>
      <PageHeader title="库存分析" sub={<span className="muted small">周转率 = 期间销售成本 ÷ 平均库存金额；库存金额按流水重算，可查任意日期；不含直发虚拟仓</span>} />
      <Row gutter={12}>
        <Col xs={24} xl={9}><Card size="small" title="库存估值" extra={<Space><DatePicker value={asOf} allowClear={false} onChange={(d) => d && setAsOf(d)} />
          <Select value={group} onChange={setGroup} style={{ width: 100 }} options={[{ value: 'category', label: '按分类' }, { value: 'warehouse', label: '按仓库' }, { value: 'product', label: '按商品' }]} /></Space>}>
          {val && <><Statistic title={`${val.as_of} 库存总额`} value={val.total} prefix="¥" />
            <ReactECharts style={{ height: 260 }} notMerge option={{ tooltip: { trigger: 'item', formatter: '{b}: ¥{c} ({d}%)' }, series: [{ type: 'pie', radius: ['40%', '70%'], data: val.items.slice(0, 10).map((x: any) => ({ name: x.name, value: Number(x.amount) })) }] }} /></>}
        </Card></Col>
        <Col xs={24} xl={15}><Card size="small" title="库存周转" extra={<Space><RangeBox v={r} on={setR} /><Segmented value={onlyStag ? 's' : 'a'} onChange={(v) => setOnlyStag(v === 's')} options={[{ value: 'a', label: '全部' }, { value: 's', label: '呆滞' }]} /></Space>}>
          {data && <Row gutter={12} style={{ marginBottom: 8 }}>
            <Col span={6}><Statistic title="期末库存" value={data.totals.closing_value} prefix="¥" /></Col>
            <Col span={6}><Statistic title="期间销售成本" value={data.totals.cogs} prefix="¥" /></Col>
            <Col span={6}><Statistic title="周转率" value={data.totals.turnover ?? '-'} suffix="次" /></Col>
            <Col span={6}><Statistic title="呆滞库存(90天)" value={data.totals.stagnant_value} prefix="¥" styles={{ content: { color: Number(data.totals.stagnant_value) > 0 ? '#d97706' : undefined } }} /></Col></Row>}
          <Table<any> size="small" rowKey="product_id" loading={!data} dataSource={(data?.items ?? []).filter((x: any) => !onlyStag || x.stagnant)} pagination={{ pageSize: 15 }}
            onRow={(x) => ({ onClick: () => nav(`/inventory?q=${x.code}`), style: { cursor: 'pointer' } })} columns={[
              { title: '商品', render: (_, x) => <span>{x.code} {x.name}{x.stagnant && <Tag color="orange" style={{ marginLeft: 4 }}>呆滞</Tag>}</span> },
              { title: '期末数量', dataIndex: 'closing_qty', align: 'right', render: (v, x) => <Qty v={v} unit={x.unit} /> },
              { title: '期末金额', dataIndex: 'closing_value', align: 'right', render: (v) => <Money v={v} /> },
              { title: '销售成本', dataIndex: 'cogs', align: 'right', render: (v) => <Money v={v} /> },
              { title: '周转率', dataIndex: 'turnover', align: 'right', render: (v) => v ?? '-' },
              { title: '周转天数', dataIndex: 'days_on_hand', align: 'right', render: (v) => v ?? '-' },
              { title: '最近出库', dataIndex: 'last_out_date', render: (v, x) => v ? `${v}（${x.idle_days}天前）` : '从未' }]} />
        </Card></Col>
      </Row>
    </>
  )
}

// ================================================================== collections
export function CollectionsReport() {
  const [r, setR] = useRange(90)
  const { data } = useR('/reports/collections', { ...rp(r), granularity: 'week' })
  return (
    <>
      <PageHeader title="回款分析" sub={<span className="muted small">按收付款日期统计（已作废除外）；DSO = 应收余额 ÷ 近90天日均销售</span>} />
      <Card size="small" style={{ marginBottom: 12 }}><RangeBox v={r} on={setR} /></Card>
      {data && <>
        <Row gutter={[12, 12]}>
          <Col xs={12} lg={5}><K t="期间回款" v={data.totals.received} /></Col>
          <Col xs={12} lg={5}><K t="期间销售（含税）" v={data.totals.sales} /></Col>
          <Col xs={12} lg={5}><K t="回款/销售" v={data.totals.collection_ratio} pct /></Col>
          <Col xs={12} lg={5}><K t="当前应收余额" v={data.totals.ar_balance} /></Col>
          <Col xs={12} lg={4}><Card size="small" className="kpi-card"><div className="kpi-title">应收周转天数 DSO</div><div className="kpi-value num">{data.totals.dso_days ?? '-'} 天</div></Card></Col>
        </Row>
        <Row gutter={12} style={{ marginTop: 12 }}>
          <Col xs={24} xl={16}><Card size="small" title="回款与付款（按周）">
            <ReactECharts style={{ height: 300 }} notMerge option={{ ...chartBase(data.series.map((x: any) => x.period.slice(5))),
              series: [{ name: '销售', type: 'line', data: data.series.map((x: any) => Number(x.sales)), itemStyle: { color: '#94a3b8' } },
                { name: '回款', type: 'bar', data: data.series.map((x: any) => Number(x.received)), itemStyle: { color: '#16a34a' }, barMaxWidth: 16 },
                { name: '付款', type: 'bar', data: data.series.map((x: any) => -Number(x.paid)), itemStyle: { color: '#dc2626' }, barMaxWidth: 16 }] }} />
          </Card></Col>
          <Col xs={24} xl={8}><Card size="small" title="回款客户 Top 10">
            {data.top_customers.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} /> : data.top_customers.map((c: any) => <div key={c.customer_id} className="rank-row"><span className="rank-name">{c.name}</span><span className="num">¥{fmt(c.amount, 0)}</span></div>)}
          </Card></Col>
        </Row>
      </>}
    </>
  )
}

// ================================================================== risks
const RL: Record<string, string> = { receivable: '逾期应收', invoice: '未开票', receipt: '未核销收款', credit: '超信用额度', margin: '低毛利', delivery: '交货逾期',
  logistics: '物流异常', purchase: '采购逾期', stagnant: '呆滞库存', batch: '批次效期/冻结', stock: '低库存', quality: '质量', compliance: '资质合规' }
export function RiskReport() {
  const nav = useNavigate()
  const [cat, setCat] = useState('')
  const { data } = useR('/reports/risk-alerts', {})
  const items = data?.items ?? []
  const counts = items.reduce((m: any, a: any) => ({ ...m, [a.category]: (m[a.category] ?? 0) + 1 }), {})
  return (
    <>
      <PageHeader title="经营风险预警" sub={<span className="muted small">应收、信用、毛利、交期、库存、批次与合规风险，按严重程度排序；点击跳转处理</span>} />
      <Card size="small">
        <Space wrap style={{ marginBottom: 10 }}>
          <Tag.CheckableTag checked={!cat} onChange={() => setCat('')}>全部（{items.length}）</Tag.CheckableTag>
          {Object.entries(counts).map(([k, n]) => <Tag.CheckableTag key={k} checked={cat === k} onChange={() => setCat(k)}>{RL[k] ?? k}（{n as number}）</Tag.CheckableTag>)}
        </Space>
        {!data ? <Skeleton active /> : items.length === 0 ? <Empty description="暂无风险" /> : items.filter((a: any) => !cat || a.category === cat).map((a: any, i: number) => (
          <div key={i} className="simple-item alert-item" onClick={() => nav(a.link)}>
            <Space><ExclamationCircleOutlined style={{ color: a.level === 'error' ? '#dc2626' : a.level === 'warning' ? '#d97706' : '#64748b' }} /><Tag>{RL[a.category] ?? a.category}</Tag>{a.text}</Space>
          </div>))}
      </Card>
    </>
  )
}
