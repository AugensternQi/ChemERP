import { PlusOutlined } from '@ant-design/icons'
import { Button, DatePicker, Segmented, Space, Tag } from 'antd'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ListPage } from '../../components/ListPage'
import { Money, PageHeader, StatusTag } from '../../components/common'
import { useCan } from '../../store/auth'
import { toApiDate } from '../../utils/date'
import { KIND, type Kind } from './OrderForm'

const STATUS_FILTERS = [
  { value: '', label: '全部' }, { value: 'draft', label: '草稿' }, { value: 'approved,partial', label: '执行中' },
  { value: 'completed', label: '已完成' }, { value: 'closed,cancelled', label: '已关闭/作废' },
]

export function OrderList({ kind }: { kind: Kind }) {
  const K = KIND[kind]
  const nav = useNavigate()
  const can = useCan()
  const [status, setStatus] = useState('')
  const [range, setRange] = useState<any>(null)
  const isSales = kind === 'sales'
  return (
    <>
      <PageHeader title={K.label} />
      <ListPage tableKey={`${kind}-orders`} url={K.api} searchPlaceholder={`单号 / ${K.partyLabel}名称`}
        params={{ status: status || undefined, date_from: toApiDate(range?.[0]), date_to: toApiDate(range?.[1]) }}
        onRowClick={(r) => nav(`${K.base}/${r.id}`)}
        filters={<Space>
          <Segmented value={status} onChange={(v) => setStatus(v as string)} options={STATUS_FILTERS} />
          <DatePicker.RangePicker value={range} onChange={setRange} style={{ width: 240 }} />
        </Space>}
        toolbar={can(K.write) && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav(`${K.base}/new`)}>新建</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', fixed: 'left', sorter: true, render: (v) => <a className="mono">{v}</a> },
          { title: '日期', dataIndex: 'order_date', key: 'order_date', sorter: true },
          { title: K.partyLabel, dataIndex: isSales ? 'customer_name' : 'supplier_name', key: 'party' },
          ...(isSales ? [{ title: '业务员', dataIndex: 'salesperson_name', key: 'salesperson_name' }] : []),
          { title: '金额', dataIndex: 'total_amount', key: 'total_amount', align: 'right', sorter: true, render: (v) => <Money v={v} /> },
          ...(isSales ? [{ title: '预计毛利', key: 'exp_profit', align: 'right' as const, render: (_: any, r: any) => r.expected_cost !== undefined
            ? <Money v={(Number(r.total_amount) - Number(r.expected_cost)).toFixed(2)} color /> : '-' }] : []),
          { title: isSales ? '交货日期' : '预计到货', dataIndex: isSales ? 'delivery_date' : 'expected_date', key: 'due' },
          { title: '状态', dataIndex: 'status', key: 'status', render: (v, r: any) => <Space size={4}><StatusTag status={v} />{r.direct_ship && <Tag color="purple">直发</Tag>}{r.sales_order_id && !r.direct_ship && <Tag>以销定采</Tag>}</Space> },
          { title: '备注', dataIndex: 'remark', key: 'remark', ellipsis: true },
        ]} />
    </>
  )
}

export function DocList({ kind, type }: { kind: Kind; type: 'fulfil' | 'return' }) {
  const nav = useNavigate()
  const isSales = kind === 'sales'
  const url = isSales ? (type === 'fulfil' ? '/sales-shipments' : '/sales-returns') : (type === 'fulfil' ? '/purchase-receipts' : '/purchase-returns')
  const title = isSales ? (type === 'fulfil' ? '销售出库单' : '销售退货单') : (type === 'fulfil' ? '采购入库单' : '采购退货单')
  const base = isSales ? '/sales/orders' : '/purchase/orders'
  return (
    <>
      <PageHeader title={title} sub={<span className="muted small">已过账单据不可修改，如需更正请做退货或调整</span>} />
      <ListPage tableKey={url} url={url} searchPlaceholder="单号 / 往来单位" onRowClick={(r) => nav(`${base}/${r.order_id}`)}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '日期', dataIndex: 'biz_date', key: 'biz_date' },
          { title: isSales ? '客户' : '供应商', dataIndex: isSales ? 'customer_name' : 'supplier_name', key: 'party' },
          ...(type === 'fulfil' ? [{ title: '源订单', dataIndex: 'order_doc_no', key: 'order_doc_no', render: (v: string) => <span className="mono">{v}</span> },
            { title: '仓库', dataIndex: 'warehouse_name', key: 'warehouse_name' }] : [{ title: '原因', dataIndex: 'reason', key: 'reason' }]),
          { title: '金额', dataIndex: 'total_amount', key: 'total_amount', align: 'right', render: (v) => <Money v={v} /> },
          ...(isSales ? [{ title: '成本', dataIndex: 'cost_amount', key: 'cost_amount', align: 'right' as const, render: (v: string) => (v !== undefined ? <Money v={v} /> : '-') }] : []),
          ...(isSales && type === 'fulfil' ? [{ title: '承运/车牌', key: 'logi', render: (_: any, r: any) => [r.carrier, r.vehicle_no].filter(Boolean).join(' ') || '-' }] : []),
        ]} />
    </>
  )
}

export function CostAdjustments() {
  const nav = useNavigate()
  return (
    <>
      <PageHeader title="费用补录单" sub={<span className="muted small">入库/出库后补录的运费、装卸费等；原单据不变</span>} />
      <ListPage tableKey="cost-adjustments" url="/cost-adjustments" searchPlaceholder="补录单号 / 原单号"
        onRowClick={(r) => r.purchase_order_id ? nav(`/purchase/orders/${r.purchase_order_id}`) : r.sales_order_id && nav(`/sales/orders/${r.sales_order_id}`)}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '日期', dataIndex: 'biz_date', key: 'biz_date' },
          { title: '原单', key: 'src', render: (_, r: any) => <Space><Tag>{r.doc_type === 'purchase_receipt' ? '入库单' : '出库单'}</Tag><span className="mono">{r.source_doc_no}</span></Space> },
          { title: '我方承担', dataIndex: 'total_amount', key: 'total_amount', align: 'right', render: (v) => <Money v={v} /> },
          { title: '计入库存', dataIndex: 'inventory_amount', key: 'inventory_amount', align: 'right', render: (v, r: any) => r.doc_type === 'purchase_receipt' ? <Money v={v} /> : '-' },
          { title: '计入销售成本', dataIndex: 'cogs_amount', key: 'cogs_amount', align: 'right', render: (v, r: any) => r.doc_type === 'purchase_receipt' ? <Money v={v} /> : '-' },
          { title: '向客户收取', dataIndex: 'customer_amount', key: 'customer_amount', align: 'right', render: (v) => <Money v={v} /> },
          { title: '明细', key: 'charges', render: (_, r: any) => r.charges.map((c: any) => <Tag key={c.id}>{c.bill_to === 'customer' ? '收客户' : c.supplier_name} {c.type_label} ¥{c.amount}</Tag>) },
          { title: '备注', dataIndex: 'remark', key: 'remark', ellipsis: true },
        ]} />
    </>
  )
}
