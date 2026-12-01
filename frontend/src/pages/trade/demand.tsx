import { Button, Card, Input, Space, Switch, Table, Tag } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { http } from '../../api/client'
import { PageHeader, Qty } from '../../components/common'
import { fmtDate } from '../../utils/date'
import { div } from '../../utils/decimal'
import { ProcurementModal } from './procurement'

/** 采购需求（以销定采）: open sales demand for buyers — quantities only, no selling prices. */
export default function Demand() {
  const [q, setQ] = useState('')
  const [all, setAll] = useState(false)
  const [so, setSo] = useState<any>(null)
  const { data, isFetching } = useQuery({ queryKey: ['/procurement/demand', q, all], queryFn: async () => (await http.get('/procurement/demand', { params: { q: q || undefined, only_uncovered: !all } })).data })
  return (
    <>
      <PageHeader title="采购需求（以销定采）" sub={<span className="muted small">已审核销售订单的未发货需求；不显示销售价格</span>} />
      <Card size="small">
        <Space style={{ marginBottom: 10 }} wrap>
          <Input.Search placeholder="销售单号 / 客户" allowClear onSearch={setQ} style={{ width: 260 }} />
          <Switch checked={all} onChange={setAll} /> <span>显示已全部安排采购的行</span>
        </Space>
        <Table<any> size="small" rowKey="line_id" loading={isFetching} dataSource={data?.items ?? []} pagination={{ pageSize: 50 }}
          columns={[
            { title: '销售单号', dataIndex: 'doc_no', render: (v) => <span className="mono">{v}</span> },
            { title: '客户', dataIndex: 'customer_name' },
            { title: '交货日期', dataIndex: 'delivery_date', render: fmtDate },
            { title: '商品', render: (_, r) => <div><b>{r.product_name}</b><div className="muted small">{r.product_code} {r.spec}</div></div> },
            { title: '订单数量', render: (_, r) => <Qty v={div(r.ordered_qty, r.unit_factor, 4)} unit={r.unit} /> },
            { title: '未发数量', render: (_, r) => <Qty v={div(r.open_qty, r.unit_factor, 4)} unit={r.unit} /> },
            { title: '已安排采购', render: (_, r) => <Qty v={div(r.linked_po_qty, r.unit_factor, 4)} unit={r.unit} /> },
            { title: '待采购', render: (_, r) => Number(r.uncovered_qty) > 0 ? <Tag color="orange"><Qty v={div(r.uncovered_qty, r.unit_factor, 4)} unit={r.unit} /></Tag> : <Tag color="green">已安排</Tag> },
            { title: '', render: (_, r) => <Button size="small" type="link" onClick={() => setSo({ id: r.sales_order_id, doc_no: r.doc_no })}>生成采购单</Button> },
          ]} />
      </Card>
      {so && <ProcurementModal so={so} open={!!so} onClose={() => setSo(null)} />}
    </>
  )
}
