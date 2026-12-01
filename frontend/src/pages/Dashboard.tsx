import { ArrowRightOutlined, PlusOutlined, WarningOutlined, ExclamationCircleOutlined } from '@ant-design/icons'
import { Button, Card, Col, Empty, Row, Skeleton, Space, Tag, Typography } from 'antd'
import { useQuery } from '@tanstack/react-query'
import ReactECharts from 'echarts-for-react'
import { useNavigate } from 'react-router-dom'
import { http } from '../api/client'
import { Pct } from '../components/common'
import { useCan } from '../store/auth'
import { fmt } from '../utils/decimal'
import { fmtDateTime } from '../utils/date'

function Kpi({ title, value, sub, onClick, tone }: { title: string; value: React.ReactNode; sub?: React.ReactNode; onClick?: () => void; tone?: string }) {
  return (
    <Card size="small" className={`kpi-card ${tone ?? ''}`} hoverable={!!onClick} onClick={onClick}>
      <div className="kpi-title">{title}</div>
      <div className="kpi-value">{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </Card>
  )
}

export default function Dashboard() {
  const nav = useNavigate()
  const can = useCan()
  const { data, isLoading } = useQuery({ queryKey: ['dashboard'], queryFn: async () => (await http.get('/dashboard')).data })
  if (isLoading || !data) return <Skeleton active paragraph={{ rows: 10 }} />
  const k = data.kpi
  const yuan = (v?: string) => (v === undefined ? '-' : <span className="num">¥{fmt(v)}</span>)

  const trendOption = {
    grid: { left: 56, right: 16, top: 32, bottom: 28 },
    tooltip: { trigger: 'axis', valueFormatter: (v: number) => `¥${fmt(String(v))}` },
    legend: { top: 0, right: 0, itemWidth: 12, itemHeight: 8 },
    xAxis: { type: 'category', data: data.trend.map((t: any) => t.date.slice(5)), axisTick: { show: false }, axisLine: { lineStyle: { color: '#d0d7de' } } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef1f4' } }, axisLabel: { formatter: (v: number) => (v >= 10000 ? `${v / 10000}万` : v) } },
    series: [
      { name: '销售额', type: 'bar', data: data.trend.map((t: any) => Number(t.revenue)), itemStyle: { color: '#0b6e75', borderRadius: [3, 3, 0, 0] }, barMaxWidth: 14 },
      ...(data.trend[0]?.profit !== undefined ? [{ name: '确认毛利（不含税）', type: 'line', smooth: true, symbol: 'none', data: data.trend.map((t: any) => Number(t.profit)), itemStyle: { color: '#f59e0b' }, lineStyle: { width: 2 } }] : []),
    ],
  }

  return (
    <div className="dashboard">
      <div className="dash-head">
        <Typography.Title level={4} style={{ margin: 0 }}>经营概览</Typography.Title>
        <Space>
          {can('sales:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav('/sales/orders/new')}>新建销售单</Button>}
          {can('purchase:write') && <Button icon={<PlusOutlined />} onClick={() => nav('/purchase/orders/new')}>新建采购单</Button>}
          {can('finance:write') && <Button onClick={() => nav('/finance/receipts?new=1')}>登记收款</Button>}
        </Space>
      </div>
      <Row gutter={[12, 12]}>
        {k.sales_30d !== undefined && <Col xs={12} lg={6}><Kpi title="近30天销售额" value={yuan(k.sales_30d)} sub={<>本月 ¥{fmt(k.sales_month)} · 按出库确认，含税</>} /></Col>}
        {k.gross_profit_30d !== undefined && <Col xs={12} lg={6}><Kpi title="近30天确认毛利（不含税）" value={yuan(k.gross_profit_30d)} onClick={() => nav('/reports/profit')}
          sub={<>毛利率 <Pct v={k.gross_margin_30d} /> · 含税价差 ¥{fmt(k.spread_30d)} · 运费后 ¥{fmt(k.contribution_30d)}</>} /></Col>}
        {k.receivable !== undefined && <Col xs={12} lg={6}><Kpi title="应收账款" value={yuan(k.receivable)} tone={Number(k.overdue_receivable) > 0 ? 'warn' : ''}
          sub={<>逾期 <span className="neg num">¥{fmt(k.overdue_receivable)}</span>（{k.overdue_count} 笔）· 未开票 ¥{fmt(k.uninvoiced_sales)}</>} onClick={() => nav('/finance/receivables')} /></Col>}
        {k.payable !== undefined && <Col xs={12} lg={6}><Kpi title="应付账款" value={yuan(k.payable)} onClick={() => nav('/finance/payables')} /></Col>}
        {k.inventory_value !== undefined && <Col xs={12} lg={6}><Kpi title="库存金额" value={yuan(k.inventory_value)} sub="按批次成本" onClick={() => nav('/inventory')} /></Col>}
        <Col xs={12} lg={6}><Kpi title="待处理销售订单" value={<span className="num">{k.pending_sales_orders}</span>} sub={`其中待审核 ${k.draft_sales_orders}`} onClick={() => nav('/sales/orders')} /></Col>
        {can('purchase:read') && <Col xs={12} lg={6}><Kpi title="待处理采购订单" value={<span className="num">{k.pending_purchase_orders}</span>} onClick={() => nav('/purchase/orders')} /></Col>}
      </Row>
      <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
        <Col xs={24} xl={16}>
          <Card size="small" title="近30天销售趋势" extra={can('profit:view') && <a onClick={() => nav('/reports/sales')}>经营分析 <ArrowRightOutlined /></a>}>
            <ReactECharts option={trendOption} style={{ height: 280 }} notMerge />
          </Card>
        </Col>
        <Col xs={24} xl={8}>
          <Card size="small" title={<Space><WarningOutlined style={{ color: '#d97706' }} />经营预警</Space>} extra={<a onClick={() => nav('/reports/risks')}>全部 <ArrowRightOutlined /></a>} styles={{ body: { maxHeight: 296, overflow: 'auto' } }}>
            {data.alerts.length === 0 ? <Empty description="暂无预警" image={Empty.PRESENTED_IMAGE_SIMPLE} /> : (
              <div className="simple-list">{data.alerts.map((a: any, i: number) => (
                <div key={i} className="simple-item alert-item" onClick={() => nav(a.link)}>
                  <Space align="start"><ExclamationCircleOutlined style={{ color: a.level === 'error' ? '#dc2626' : a.level === 'warning' ? '#d97706' : '#64748b', marginTop: 4 }} /><span>{a.label && <Tag variant="filled">{a.label}</Tag>}{a.text}</span></Space>
                </div>
              ))}</div>
            )}
          </Card>
        </Col>
        <Col xs={24} xl={10}>
          <Card size="small" title="近90天客户销售 Top 5">
            {data.top_customers.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} /> : (
              <div className="rank-list">
                {data.top_customers.map((c: any, i: number) => {
                  const max = Number(data.top_customers[0].amount) || 1
                  return (
                    <div key={c.name} className="rank-row">
                      <span className={`rank-no r${i}`}>{i + 1}</span>
                      <span className="rank-name">{c.name}</span>
                      <div className="rank-bar"><div style={{ width: `${(Number(c.amount) / max) * 100}%` }} /></div>
                      <span className="num rank-amt">¥{fmt(c.amount, 0)}</span>
                    </div>
                  )
                })}
              </div>
            )}
          </Card>
        </Col>
        {can('audit:view') && (
          <Col xs={24} xl={14}>
            <Card size="small" title="最近动态" extra={<a onClick={() => nav('/system/audit')}>全部 <ArrowRightOutlined /></a>}>
              <div className="simple-list">{data.activities.map((a: any) => (
                <div key={a.id} className="simple-item activity"><span className="muted small">{fmtDateTime(a.created_at)}</span><b>{a.user_name}</b><span>{a.summary}</span>{a.doc_no && <span className="muted mono">{a.doc_no}</span>}</div>
              ))}</div>
            </Card>
          </Col>
        )}
      </Row>
    </div>
  )
}
