import { ArrowLeftOutlined, CopyOutlined, EditOutlined, PrinterOutlined, WarningFilled } from '@ant-design/icons'
import { Alert, Button, Card, Col, Descriptions, Empty, Modal, Progress, Row, Skeleton, Space, Statistic, Table, Tabs, Tag, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { http, notifyError } from '../../api/client'
import { Money, PageHeader, Pct, Qty, StatusTag, packageHint } from '../../components/common'
import { useCan } from '../../store/auth'
import { cmp, div, fmt, fmtQty } from '../../utils/decimal'
import { fmtDate, fmtDateTime } from '../../utils/date'
import { FulfilModal, ReturnModal } from './FulfilModals'
import { DirectShipModal, LinkedPOs, ProcurementModal } from './procurement'
import { CostAdjustModal } from './CostAdjustModal'
import { ReserveModal } from '../inventory/stock'
import { Attachments } from '../../components/Attachments'
import { ShipmentDeliveryLink } from '../logistics'
import { KIND, type Kind } from './OrderForm'

export default function OrderDetail({ kind }: { kind: Kind }) {
  const K = KIND[kind]
  const { id } = useParams()
  const nav = useNavigate()
  const can = useCan()
  const qc = useQueryClient()
  const [fulfil, setFulfil] = useState(false)
  const [procure, setProcure] = useState(false)
  const [directOpen, setDirectOpen] = useState(false)
  const [retDoc, setRetDoc] = useState<any>(null)
  const [adjDoc, setAdjDoc] = useState<any>(null)
  const [resLine, setResLine] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const { data: o, isLoading } = useQuery({ queryKey: [K.api, id], queryFn: async () => (await http.get(`${K.api}/${id}`)).data })
  if (isLoading || !o) return <Skeleton active />

  const isSales = kind === 'sales'
  const done = isSales ? 'shipped_qty' : 'received_qty'
  const docs = isSales ? o.shipments : o.receipts
  const action = async (a: string, label: string) => {
    setBusy(true)
    try { await http.post(`${K.api}/${o.id}/${a}`); message.success(`${label}成功`); qc.invalidateQueries({ queryKey: [K.api] }) } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  const confirm = (a: string, label: string, content?: string) => Modal.confirm({ title: `确认${label}？`, content, onOk: () => action(a, label) })
  const p = o.profit
  const fulfilPerm = isSales ? 'sales:ship' : 'purchase:receive'
  const returnPerm = isSales ? 'sales:return' : 'purchase:return'

  return (
    <div className="order-detail">
      <PageHeader back={<Button type="text" icon={<ArrowLeftOutlined />} onClick={() => nav(K.base)} />}
        title={<Space>{K.label} <span className="mono">{o.doc_no}</span></Space>}
        sub={<Space><StatusTag status={o.status} />{o.direct_ship && <Tag color="purple">供应商直发</Tag>}
          {o.sales_order_id && <a onClick={() => nav(`/sales/orders/${o.sales_order_id}`)}>来源：{o.sales_order_doc_no}（{o.customer_name}）</a>}
          {isSales && <LinkedPOs list={o.linked_purchase_orders} />}</Space>}
        extra={<Space wrap className="no-print">
          {o.status === 'draft' && can(K.write) && <Button icon={<EditOutlined />} onClick={() => nav(`${K.base}/${o.id}/edit`)}>编辑</Button>}
          {o.status === 'draft' && can(K.approve) && <Button type="primary" loading={busy} onClick={() => action('approve', '审核')}>审核</Button>}
          {o.status === 'approved' && can(K.approve) && <Button loading={busy} onClick={() => confirm('unapprove', '反审核')}>反审核</Button>}
          {['approved', 'partial'].includes(o.status) && can(fulfilPerm) && !o.direct_ship && <Button type="primary" onClick={() => setFulfil(true)}>{isSales ? '出库发货' : '收货入库'}</Button>}
          {!isSales && o.direct_ship && ['approved', 'partial'].includes(o.status) && can('purchase:receive') && can('sales:ship') &&
            <Button type="primary" onClick={() => setDirectOpen(true)}>直发确认</Button>}
          {isSales && ['approved', 'partial'].includes(o.status) && can('purchase:write') && <Button onClick={() => setProcure(true)}>以销定采</Button>}
          {o.status === 'partial' && can(K.write) && <Button onClick={() => confirm('close', '关闭订单', '关闭后剩余数量不再执行')}>关闭订单</Button>}
          {['draft', 'approved'].includes(o.status) && can(K.write) && <Button danger onClick={() => confirm('cancel', '作废', '作废后不可恢复')}>作废</Button>}
          {can(K.write) && <Button icon={<CopyOutlined />} onClick={() => nav(`${K.base}/new?copy=${o.id}`)}>复制</Button>}
          <Button icon={<PrinterOutlined />} onClick={() => window.open(`/print/${isSales ? 'sales_order' : 'purchase_order'}/${o.id}`, '_blank')}>打印/PDF</Button>
        </Space>} />

      {isSales && p?.low_margin && (
        <Alert type="warning" showIcon icon={<WarningFilled />} style={{ marginBottom: 12 }}
          title={`低毛利预警：毛利率低于 ${(Number(p.low_margin_threshold) * 100).toFixed(0)}%`} />
      )}

      <Row gutter={12}>
        <Col xs={24} xl={isSales && p?.gross_profit !== undefined ? 16 : 24}>
          <Card size="small">
            <Descriptions size="small" column={{ xs: 1, md: 3 }}>
              <Descriptions.Item label={K.partyLabel}><b>{o.customer_name ?? o.supplier_name}</b></Descriptions.Item>
              <Descriptions.Item label="订单日期">{fmtDate(o.order_date)}</Descriptions.Item>
              {isSales ? <Descriptions.Item label="交货日期">{fmtDate(o.delivery_date)}</Descriptions.Item> : <Descriptions.Item label="预计到货">{fmtDate(o.expected_date)}</Descriptions.Item>}
              {isSales && <Descriptions.Item label="业务员">{o.salesperson_name ?? '-'}</Descriptions.Item>}
              {isSales && <Descriptions.Item label="收货地址" span={2}>{o.delivery_address ?? '-'}</Descriptions.Item>}
              <Descriptions.Item label="订单金额"><Money v={o.total_amount} strong /></Descriptions.Item>
              <Descriptions.Item label="制单">{o.created_by_name} · {fmtDateTime(o.created_at)}</Descriptions.Item>
              <Descriptions.Item label="审核">{o.approved_by_name ? `${o.approved_by_name} · ${fmtDateTime(o.approved_at)}` : '-'}</Descriptions.Item>
              {o.remark && <Descriptions.Item label="备注" span={3}>{o.remark}</Descriptions.Item>}
            </Descriptions>
          </Card>
        </Col>
        {isSales && p?.gross_profit !== undefined && (
          <Col xs={24} xl={8}>
            <Card size="small" title="订单利润" className="profit-card">
              <Row gutter={8}>
                <Col span={8}><Statistic title="含税价差" value={fmt(p.spread)} prefix="¥" styles={{ content: { fontSize: 17 } }} /><div className="muted small">预计 ¥{fmt(p.expected_profit)}</div></Col>
                <Col span={8}><Statistic title="确认毛利（不含税）" value={fmt(p.gross_profit)} prefix="¥" styles={{ content: { fontSize: 17, color: cmp(p.gross_profit, 0) < 0 ? '#dc2626' : '#0b6e75' } }} /><div className="muted small">毛利率 <Pct v={p.margin} /></div></Col>
                <Col span={8}><Statistic title="运费后贡献" value={fmt(p.contribution)} prefix="¥" styles={{ content: { fontSize: 17, color: cmp(p.contribution, 0) < 0 ? '#dc2626' : undefined } }} /><div className="muted small">贡献率 <Pct v={p.contribution_margin} /></div></Col>
              </Row>
              <Descriptions size="small" column={2} style={{ marginTop: 8 }}>
                <Descriptions.Item label="货款收入（含税）"><Money v={p.revenue} /></Descriptions.Item>
                <Descriptions.Item label="销售成本"><Money v={p.cost} /></Descriptions.Item>
                {cmp(p.late_cost ?? '0', 0) !== 0 && <Descriptions.Item label="补录成本"><Money v={p.late_cost} /></Descriptions.Item>}
                <Descriptions.Item label="运费收入"><Money v={p.freight_income} /></Descriptions.Item>
                <Descriptions.Item label="运费支出"><Money v={p.freight} /></Descriptions.Item>
                <Descriptions.Item label="已回款"><Money v={p.received_amount} /> <span className="muted small"><Pct v={p.collection_rate} /></span></Descriptions.Item>
                <Descriptions.Item label="未收款"><Money v={p.outstanding_amount} color /></Descriptions.Item>
                <Descriptions.Item label="已开票"><Money v={p.invoiced_amount} /></Descriptions.Item>
                <Descriptions.Item label="未开票"><Money v={p.uninvoiced_amount} color /></Descriptions.Item>
              </Descriptions>
              <div className="muted small">含税价差 = 含税收入 − 含税成本；确认毛利按商品税率折算为不含税；贡献利润再加减运费（按运费税率折算）。回款不计入利润。</div>
            </Card>
          </Col>
        )}
      </Row>

      <Card size="small" title="商品明细" style={{ marginTop: 12 }}>
        <Table<any> size="small" rowKey="id" dataSource={o.lines} pagination={false} scroll={{ x: 'max-content' }}
          columns={[
            { title: '#', dataIndex: 'line_no', width: 40 },
            { title: '商品', render: (_, l) => <div><b>{l.product_name}</b><div className="muted small">{l.product_code} {l.spec} {l.grade}</div></div> },
            { title: '数量', align: 'right', render: (_, l) => <div><Qty v={l.unit_qty} unit={l.unit} />
              <div className="muted small">{l.unit !== l.base_unit ? `= ${fmtQty(l.qty)} ${l.base_unit}` : packageHint(l.qty, l.package_size, l.package_unit)}</div></div> },
            { title: '含税单价', align: 'right', render: (_, l) => l.entry_price === undefined ? <span className="muted">-</span> : <span className="num">¥{fmt(l.entry_price, 4).replace(/0{1,2}$/, '')}<span className="unit">/{l.unit}</span></span> },
            { title: '金额', dataIndex: 'amount', align: 'right', render: (v) => <Money v={v} /> },
            ...(isSales && o.lines[0]?.ref_unit_cost !== undefined ? [{ title: '参考成本', dataIndex: 'ref_unit_cost', align: 'right' as const, render: (v: string) => <span className="num muted">¥{fmt(v, 4)}</span> }] : []),
            { title: isSales ? '已出库' : '已入库', align: 'right', render: (_, l) => <Qty v={l[done]} unit={l.base_unit} /> },
            { title: '已结算', dataIndex: 'settled_qty', align: 'right', render: (v, l) => <span className={cmp(v, l[done]) !== 0 ? 'warn-text' : ''}><Qty v={v} /></span> },
            { title: '已退货', dataIndex: 'returned_qty', align: 'right', render: (v) => (cmp(v, 0) > 0 ? <span className="warn-text"><Qty v={v} /></span> : <span className="muted">0</span>) },
            { title: '执行进度', width: 140, render: (_, l) => <Progress size="small" percent={Math.min(100, Number(div(l[done], l.qty, 4)) * 100)} format={(n) => `${Math.round(n ?? 0)}%`} /> },
            { title: '备注', dataIndex: 'remark' },
            ...(isSales && ['approved', 'partial'].includes(o.status) && can('inventory:reserve') ? [{ title: '', key: 'resv', className: 'no-print', render: (_: any, l: any) => cmp(l.shipped_qty, l.qty) < 0 && <a onClick={() => setResLine(l)}>锁库</a> }] : []),
          ]}
          summary={() => (
            <Table.Summary.Row>
              <Table.Summary.Cell index={0} colSpan={4}><b>合计</b></Table.Summary.Cell>
              <Table.Summary.Cell index={1} align="right"><Money v={o.total_amount} strong /></Table.Summary.Cell>
            </Table.Summary.Row>
          )} />
      </Card>

      <Card size="small" style={{ marginTop: 12 }} className="no-print">
        <Tabs items={[
          { key: 'docs', label: `${isSales ? '出库单' : '入库单'}（${docs.length}）`, children: docs.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={isSales ? '尚未出库' : '尚未入库'} /> : (
            <Table<any> size="small" rowKey="id" dataSource={docs} pagination={false}
              expandable={{ expandedRowRender: (d) => (
                <Table<any> size="small" rowKey="id" dataSource={d.lines} pagination={false} columns={[
                  { title: '商品', dataIndex: 'product_name' }, { title: '批号', dataIndex: 'batch_no', render: (v) => v || '-' },
                  { title: isSales ? '实发数量' : '实收数量', render: (_, l) => <Qty v={l.qty} unit={l.unit} /> },
                  { title: '结算数量', render: (_, l) => <span className={cmp(l.settle_qty, l.qty) !== 0 ? 'warn-text' : ''}><Qty v={l.settle_qty} unit={l.unit} /></span> },
                  { title: '金额', dataIndex: 'amount', render: (v) => <Money v={v} /> },
                  ...(!isSales ? [{ title: '分摊费用', dataIndex: 'charge_amount', render: (v: string) => (cmp(v, 0) ? <Money v={v} /> : '-') }] : []),
                  ...(l0(d).cost_amount !== undefined ? [{ title: '成本', dataIndex: 'cost_amount', render: (v: string) => <Money v={v} /> }] : []),
                  { title: '已退', dataIndex: 'returned_qty', render: (v) => <Qty v={v} /> },
                ]} />) }}
              columns={[
                { title: '单号', dataIndex: 'doc_no', render: (v, d: any) => <span className="mono">{v}{(d.direct_receipt_id || d.warehouse_name?.includes('直发')) && <Tag color="purple" style={{ marginLeft: 4 }}>直发</Tag>}</span> },
                { title: '日期', dataIndex: 'biz_date' },
                { title: '仓库', dataIndex: 'warehouse_name' },
                { title: '金额', dataIndex: 'total_amount', render: (v) => <Money v={v} /> },
                { title: '费用', key: 'charges', render: (_: any, d: any) => <>
                  {(d.charges ?? []).map((c: any) => (
                    <Tag key={c.id} color={c.bill_to === 'customer' ? 'green' : undefined} title={c.bill_to === 'customer' ? '向客户收取' : `${c.supplier_name}${c.allocate_by !== 'none' ? (c.allocate_by === 'qty' ? ' · 按数量分摊' : ' · 按金额分摊') : ''}`}>
                      {c.bill_to === 'customer' ? '收客户' : ''}{c.type_label} ¥{fmt(c.amount)}</Tag>))}
                  {(d.adjustments ?? []).map((a: any) => (
                    <Tag key={`a${a.id}`} color="orange" title={a.charges.map((c: any) => `${c.bill_to === 'customer' ? '收客户' : c.supplier_name} ${c.type_label} ¥${fmt(c.amount)}`).join('；') + (a.cogs_amount && cmp(a.cogs_amount, 0) ? `（计入库存 ¥${fmt(a.inventory_amount)}，计入成本 ¥${fmt(a.cogs_amount)}）` : '')}>
                      补录 {a.doc_no}{a.total_amount !== undefined && cmp(a.total_amount, 0) ? ` ¥${fmt(a.total_amount)}` : ''}{a.customer_amount && cmp(a.customer_amount, 0) ? ` 收客户 ¥${fmt(a.customer_amount)}` : ''}</Tag>))}
                </> },
                ...(isSales && docs[0]?.cost_amount !== undefined ? [{ title: '成本', dataIndex: 'cost_amount', render: (v: string) => <Money v={v} /> }] : []),
                ...(isSales ? [{ title: '物流', render: (_: any, d: any) => <Space size={4}>{[d.carrier, d.vehicle_no].filter(Boolean).join(' / ')}<ShipmentDeliveryLink shipment={d} /></Space> }] : []),
                { title: '', render: (_, d) => <Space size={10}>
                  <a onClick={() => window.open(`/print/${isSales ? 'delivery_note' : 'purchase_receipt'}/${d.id}`, '_blank')}>{isSales ? '送货单' : '入库单'}</a>
                  {can(returnPerm) && !d.direct_receipt_id && <a onClick={() => setRetDoc(d)}>退货</a>}
                  {can('charge:write') && <a onClick={() => setAdjDoc(d)}>补录费用</a>}
                </Space> },
              ]} />) },
          { key: 'returns', label: `退货单（${o.returns.length}）`, children: o.returns.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无退货" /> : (
            <Table<any> size="small" rowKey="id" dataSource={o.returns} pagination={false} columns={[
              { title: '单号', dataIndex: 'doc_no', render: (v) => <span className="mono">{v}</span> },
              { title: '日期', dataIndex: 'biz_date' },
              { title: '退货金额', dataIndex: 'total_amount', render: (v) => <Money v={v} /> },
              { title: '原因', dataIndex: 'reason' },
              { title: '明细', render: (_, r) => r.lines.map((l: any) => <Tag key={l.id}>{l.product_name} {Number(l.qty)}{l.unit}</Tag>) },
            ]} />) },
          ...(isSales ? [{ key: 'resv', label: '锁库', children: <OrderReservations soId={o.id} /> }] : []),
          { key: 'att', label: '附件', children: <Attachments entityType={isSales ? 'sales_order' : 'purchase_order'} entityId={o.id} canWrite={can(K.write)} /> },
        ]} />
      </Card>
      <FulfilModal kind={kind} order={o} open={fulfil} onClose={() => setFulfil(false)} />
      {isSales && procure && <ProcurementModal so={o} open={procure} onClose={() => setProcure(false)} />}
      {!isSales && o.direct_ship && <DirectShipModal po={o} open={directOpen} onClose={() => setDirectOpen(false)} />}
      <ReturnModal kind={kind} doc={retDoc} open={!!retDoc} onClose={() => setRetDoc(null)} />
      {isSales && <ReserveModal order={o} line={resLine} open={!!resLine} onClose={() => setResLine(null)} />}
      <CostAdjustModal docType={isSales ? 'sales_shipment' : 'purchase_receipt'} doc={adjDoc} open={!!adjDoc} onClose={() => setAdjDoc(null)} />
    </div>
  )
}
const l0 = (d: any) => d.lines?.[0] ?? {}

function OrderReservations({ soId }: { soId: number }) {
  const { data } = useQuery({ queryKey: ['/inventory/reservations', soId], queryFn: async () => (await http.get('/inventory/reservations', { params: { sales_order_id: soId, active: false, page_size: 200 } })).data })
  if (!data?.items?.length) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="未锁库" />
  return <Table<any> size="small" rowKey="id" dataSource={data.items} pagination={false} columns={[
    { title: '商品', dataIndex: 'product_name' }, { title: '仓库', dataIndex: 'warehouse_name' },
    { title: '批号', dataIndex: 'batch_no', render: (v) => v || '任意批次' },
    { title: '锁定', dataIndex: 'qty', render: (v, r) => <Qty v={v} unit={r.unit} /> }, { title: '已出库', dataIndex: 'consumed_qty', render: (v) => <Qty v={v} /> },
    { title: '来源', dataIndex: 'source', render: (v, r) => v === 'po_receipt' ? <Tag color="blue">{r.remark}</Tag> : '手工锁库' },
    { title: '状态', render: (_, r) => r.active ? <Tag color="green">生效</Tag> : <Tag>已释放{r.release_reason ? `：${r.release_reason}` : ''}</Tag> },
  ]} />
}
