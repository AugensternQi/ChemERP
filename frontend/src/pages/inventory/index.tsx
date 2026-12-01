import { PlusOutlined, DeleteOutlined } from '@ant-design/icons'
import { Button, Checkbox, DatePicker, Drawer, Form, Input, Modal, Select, Space, Table, Tag, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { http, newIdemKey, notifyError } from '../../api/client'
import { EntitySelect } from '../../components/EntitySelect'
import { ListPage } from '../../components/ListPage'
import { Money, PageHeader, Qty, packageHint } from '../../components/common'
import { useCan } from '../../store/auth'
import { cmp } from '../../utils/decimal'
import { bizToday, dayjs, fmtDate, fmtDateTime, toApiDate } from '../../utils/date'
import { ADJ_REASONS, MOVE_TYPE_COLORS } from '../../utils/labels'
import { ImportButton } from '../../components/ImportWizard'

function WarehouseFilter({ value, onChange }: { value?: number; onChange: (v?: number) => void }) {
  const { data } = useQuery({ queryKey: ['/warehouses', 'all'], queryFn: async () => (await http.get('/warehouses')).data })
  return <Select allowClear placeholder="全部仓库" style={{ width: 150 }} value={value} onChange={onChange}
    options={data?.items.map((w: any) => ({ value: w.id, label: w.name }))} />
}

export function Stock() {
  const [sp] = useSearchParams()
  const [wh, setWh] = useState<number>()
  const [inStock, setInStock] = useState(false)
  const [low, setLow] = useState(sp.get('low') === '1')
  const [detail, setDetail] = useState<any>(null)
  const can = useCan()
  const { data: batches } = useQuery({
    queryKey: ['/inventory/balances', detail?.product_id], enabled: !!detail,
    queryFn: async () => (await http.get('/inventory/balances', { params: { product_id: detail.product_id, page_size: 200 } })).data,
  })
  const cost = can('cost:view')
  return (
    <>
      <PageHeader title="库存查询" sub={<span className="muted small">可用 = 现存 − 已审核未出库（预留，含锁库）− 冻结批次；在途 = 已审核未入库采购；不含直发虚拟仓</span>}
        extra={<ImportButton type="opening_stock" />} />
      <ListPage tableKey="stock" url="/inventory/summary" searchPlaceholder="商品名称 / 编码 / CAS"
        params={{ warehouse_id: wh, only_in_stock: inStock || undefined, low_stock: low || undefined }} rowKey="product_id"
        onRowClick={setDetail}
        filters={<Space>
          <WarehouseFilter value={wh} onChange={setWh} />
          <Checkbox checked={inStock} onChange={(e) => setInStock(e.target.checked)}>仅有库存</Checkbox>
          <Checkbox checked={low} onChange={(e) => setLow(e.target.checked)}>低于安全库存</Checkbox>
        </Space>}
        columns={[
          { title: '编码', dataIndex: 'code', key: 'code', fixed: 'left' },
          { title: '商品', dataIndex: 'name', key: 'name', render: (v, r) => <Space size={4}>{v}{r.low && <Tag color="red" variant="filled">低库存</Tag>}</Space> },
          { title: 'CAS', dataIndex: 'cas_no', key: 'cas_no', render: (v) => v && <span className="mono">{v}</span> },
          { title: '规格', key: 'spec', render: (_, r) => [r.spec, r.grade, r.brand].filter(Boolean).join(' / ') },
          { title: '现存', dataIndex: 'qty', key: 'qty', align: 'right', render: (v, r) => <div><Qty v={v} unit={r.unit} /><div className="muted small">{packageHint(v, r.package_size, r.package_unit)}</div></div> },
          { title: '预留', dataIndex: 'reserved', key: 'reserved', align: 'right', render: (v) => <Qty v={v} /> },
          { title: '其中锁库', dataIndex: 'locked', key: 'locked', align: 'right', render: (v) => (cmp(v ?? '0', 0) ? <Qty v={v} /> : <span className="muted">0</span>) },
          { title: '冻结', dataIndex: 'held', key: 'held', align: 'right', render: (v) => (cmp(v ?? '0', 0) ? <span className="neg"><Qty v={v} /></span> : <span className="muted">0</span>) },
          { title: '可用', dataIndex: 'available', key: 'available', align: 'right', render: (v) => <span className={cmp(v, 0) < 0 ? 'neg' : 'strong'}><Qty v={v} /></span> },
          { title: '在途', dataIndex: 'in_transit', key: 'in_transit', align: 'right', render: (v) => <Qty v={v} /> },
          { title: '安全库存', dataIndex: 'min_stock', key: 'min_stock', align: 'right', render: (v) => <Qty v={v} /> },
          ...(cost ? [
            { title: '平均成本', dataIndex: 'avg_cost', key: 'avg_cost', align: 'right' as const, render: (v: string) => (v ? <span className="num">¥{Number(v).toFixed(4)}</span> : '-') },
            { title: '库存金额', dataIndex: 'amount', key: 'amount', align: 'right' as const, render: (v: string) => <Money v={v} /> },
          ] : []),
        ]} />
      <Drawer open={!!detail} onClose={() => setDetail(null)} size={760} title={detail && `批次库存 · ${detail.name}`}>
        <Table<any> size="small" rowKey="id" dataSource={batches?.items} pagination={false} columns={[
          { title: '仓库', dataIndex: 'warehouse_name' },
          { title: '批号', dataIndex: 'batch_no', render: (v) => v ? <a className="mono" href={`/inventory/trace?product_id=${detail?.product_id}&batch_no=${encodeURIComponent(v)}`}>{v}</a> : <span className="muted">(无批号)</span> },
          { title: '首次入库', dataIndex: 'first_in_date', render: fmtDate },
          { title: '数量', dataIndex: 'qty', align: 'right', render: (v, r) => <Qty v={v} unit={r.unit} /> },
          ...(cost ? [{ title: '金额', dataIndex: 'amount', align: 'right' as const, render: (v: string) => <Money v={v} /> }] : []),
        ]} />
        {detail && <div style={{ marginTop: 16 }}><MovementTable productId={detail.product_id} /></div>}
      </Drawer>
    </>
  )
}

function MovementTable({ productId }: { productId?: number }) {
  const can = useCan()
  const [wh, setWh] = useState<number>()
  const [type, setType] = useState<string>()
  const [range, setRange] = useState<any>(null)
  return (
    <ListPage tableKey="movements" url="/inventory/movements" searchPlaceholder="单号 / 商品 / 往来单位" pageSize={50}
      exportUrl={productId ? undefined : '/inventory/movements/export'} exportName="库存流水.xlsx"
      params={{ product_id: productId, warehouse_id: wh, move_type: type, date_from: toApiDate(range?.[0]), date_to: toApiDate(range?.[1]) }}
      filters={!productId && <Space>
        <WarehouseFilter value={wh} onChange={setWh} />
        <Select allowClear placeholder="全部类型" style={{ width: 130 }} value={type} onChange={setType}
          options={[['purchase_in', '采购入库'], ['sales_out', '销售出库'], ['purchase_return_out', '采购退货'], ['sales_return_in', '销售退货'], ['adjust_in,adjust_out', '库存调整'], ['transfer_in,transfer_out', '调拨'], ['count_in,count_out', '盘点'], ['cost_adjust', '费用补录']].map(([value, label]) => ({ value, label }))} />
        <DatePicker.RangePicker value={range} onChange={setRange} style={{ width: 240 }} />
      </Space>}
      columns={[
        { title: '日期', dataIndex: 'biz_date', key: 'biz_date' },
        { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <span className="mono">{v}</span> },
        { title: '类型', dataIndex: 'move_label', key: 'move_type', render: (v, r) => <Tag color={MOVE_TYPE_COLORS[r.move_type]} variant="filled">{v}</Tag> },
        ...(productId ? [] : [{ title: '商品', dataIndex: 'product_name', key: 'product_name' }]),
        { title: '仓库', dataIndex: 'warehouse_name', key: 'warehouse_name' },
        { title: '批号', dataIndex: 'batch_no', key: 'batch_no' },
        { title: '数量', dataIndex: 'qty', key: 'qty', align: 'right', render: (v, r) => <span className={cmp(v, 0) < 0 ? 'neg' : 'pos'}><Qty v={v} unit={r.unit} /></span> },
        { title: '批次结存', dataIndex: 'balance_qty', key: 'balance_qty', align: 'right', render: (v) => <Qty v={v} /> },
        ...(can('cost:view') ? [{ title: '金额', dataIndex: 'amount', key: 'amount', align: 'right' as const, render: (v: string) => <Money v={v} /> }] : []),
        { title: '往来单位', dataIndex: 'partner_name', key: 'partner_name' },
        { title: '时间', dataIndex: 'created_at', key: 'created_at', render: fmtDateTime },
      ]} />
  )
}

export function Movements() {
  return (<><PageHeader title="库存流水" sub={<span className="muted small">所有库存变动的不可变记录</span>} /><MovementTable /></>)
}

export function Adjustments() {
  const can = useCan()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const [lines, setLines] = useState<any[]>([])
  const [saving, setSaving] = useState(false)
  const key = useRef(newIdemKey())
  const start = () => { key.current = newIdemKey(); form.resetFields(); form.setFieldsValue({ biz_date: bizToday(), reason: 'count' }); setLines([{ k: newIdemKey(), qty: '' }]); setOpen(true) }
  const submit = async () => {
    const v = await form.validateFields()
    const ls = lines.filter((l) => l.product_id && l.qty)
    if (!ls.length || ls.some((l) => !/^-?\d+(\.\d{1,4})?$/.test(l.qty) || Number(l.qty) === 0)) return message.error('请填写有效的调整数量（正数增加，负数减少）')
    setSaving(true)
    try {
      const { data } = await http.post('/inventory/adjustments', { ...v, biz_date: toApiDate(v.biz_date), lines: ls.map((l) => ({ product_id: l.product_id, batch_no: l.batch_no ?? '', qty: l.qty, unit_cost: l.unit_cost || undefined })) },
        { headers: { 'Idempotency-Key': key.current } })
      message.success(`已过账 ${data.doc_no}`)
      setOpen(false)
      qc.invalidateQueries()
    } catch (e) { notifyError(e) } finally { setSaving(false) }
  }
  const upd = (k: string, p: any) => setLines((ls) => ls.map((l) => (l.k === k ? { ...l, ...p } : l)))
  return (
    <>
      <PageHeader title="库存调整" sub={<span className="muted small">期初、盘点差异、报损等。调整立即过账，不可修改。</span>} />
      <ListPage tableKey="adjustments" url="/inventory/adjustments"
        toolbar={can('inventory:adjust') && <Button type="primary" icon={<PlusOutlined />} onClick={start}>新建调整</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <span className="mono">{v}</span> },
          { title: '日期', dataIndex: 'biz_date', key: 'biz_date' },
          { title: '仓库', dataIndex: 'warehouse_name', key: 'warehouse_name' },
          { title: '类型', dataIndex: 'reason', key: 'reason', render: (v) => ADJ_REASONS[v] },
          { title: '备注', dataIndex: 'remark', key: 'remark' },
          { title: '时间', dataIndex: 'created_at', key: 'created_at', render: fmtDateTime },
        ]} />
      <Modal open={open} onCancel={() => setOpen(false)} onOk={submit} confirmLoading={saving} width={900} title="新建库存调整" okText="确认过账" destroyOnHidden>
        <Form form={form} layout="inline" style={{ marginBottom: 12 }}>
          <Form.Item name="warehouse_id" label="仓库" rules={[{ required: true }]}><EntitySelect kind="warehouses" style={{ width: 160 }} /></Form.Item>
          <Form.Item name="reason" label="类型"><Select style={{ width: 120 }} options={Object.entries(ADJ_REASONS).map(([value, label]) => ({ value, label }))} /></Form.Item>
          <Form.Item name="biz_date" label="日期"><DatePicker /></Form.Item>
          <Form.Item name="remark" label="备注"><Input /></Form.Item>
        </Form>
        <Table<any> size="small" rowKey="k" dataSource={lines} pagination={false} columns={[
          { title: '商品', width: 280, render: (_, l) => <EntitySelect kind="products" style={{ width: '100%' }} value={l.product_id} onChange={(id) => upd(l.k, { product_id: id })} /> },
          { title: '批号', render: (_, l) => <Input value={l.batch_no} onChange={(e) => upd(l.k, { batch_no: e.target.value.trim() })} /> },
          { title: '调整数量（±）', render: (_, l) => <Input value={l.qty} placeholder="+100 / -20" onChange={(e) => upd(l.k, { qty: e.target.value.trim().replace(/^\+/, '') })} /> },
          ...(can('cost:view') ? [{ title: '单位成本（增加时）', render: (_: any, l: any) => <Input value={l.unit_cost} placeholder="默认当前均价" onChange={(e) => upd(l.k, { unit_cost: e.target.value.trim() })} /> }] : []),
          { title: '', width: 40, render: (_, l) => <Button type="text" danger icon={<DeleteOutlined />} onClick={() => setLines((ls) => ls.filter((x) => x.k !== l.k))} /> },
        ]} />
        <Button type="dashed" block style={{ marginTop: 8 }} icon={<PlusOutlined />} onClick={() => setLines((ls) => [...ls, { k: newIdemKey(), qty: '' }])}>添加行</Button>
      </Modal>
    </>
  )
}
