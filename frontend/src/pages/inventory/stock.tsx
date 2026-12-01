import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Col, DatePicker, Descriptions, Empty, Form, Input, Modal, Row, Select, Skeleton, Space, Statistic, Table, Tag, Timeline, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { http, newIdemKey, notifyError } from '../../api/client'
import { EntitySelect } from '../../components/EntitySelect'
import { ListPage } from '../../components/ListPage'
import { Money, PageHeader, Qty } from '../../components/common'
import { useCan } from '../../store/auth'
import { cmp, sub } from '../../utils/decimal'
import { bizToday, dayjs, fmtDate, fmtDateTime, toApiDate } from '../../utils/date'
import { MOVE_TYPE_COLORS } from '../../utils/labels'

const qtyOk = (v: string) => /^\d+(\.\d{1,4})?$/.test(v)

export function ExpiryTag({ days, status }: { days?: number | null; status?: string }) {
  return <Space size={4}>
    {status === 'hold' && <Tag color="red">冻结</Tag>}
    {days !== null && days !== undefined && (days < 0 ? <Tag color="red">已过期</Tag> : days <= 30 ? <Tag color="orange">{days} 天后到期</Tag> : null)}
  </Space>
}

/** 批次管理: dates, holds and a link to traceability. */
export function Batches() {
  const nav = useNavigate()
  const can = useCan()
  const qc = useQueryClient()
  const [bsp] = useSearchParams()
  const [status, setStatus] = useState<string | undefined>(bsp.get('status') ?? undefined)
  const [exp, setExp] = useState<number>()
  const [edit, setEdit] = useState<any>(null)
  const [hold, setHold] = useState<any>(null)
  const [form] = Form.useForm()
  const [reason, setReason] = useState('')
  const saveDates = async () => {
    const v = await form.validateFields()
    try { await http.put(`/inventory/batches/${edit.id}`, { mfg_date: toApiDate(v.mfg_date), expiry_date: toApiDate(v.expiry_date), remark: v.remark }); message.success('已保存'); setEdit(null); qc.invalidateQueries() } catch (e) { notifyError(e) }
  }
  const doHold = async () => {
    try { await http.post(`/inventory/batches/${hold.id}/hold`, { hold: hold.status !== 'hold', reason }); message.success(hold.status === 'hold' ? '已解冻' : '已冻结'); setHold(null); qc.invalidateQueries() } catch (e) { notifyError(e) }
  }
  return (
    <>
      <PageHeader title="批次管理" sub={<span className="muted small">生产日期、有效期、质量冻结；冻结或过期批次不能销售出库（可调拨、退供应商）</span>} />
      <ListPage tableKey="batches" url="/inventory/batches" searchPlaceholder="批号 / 商品" params={{ status, expiring_days: exp }}
        filters={<Space>
          <Select allowClear placeholder="全部状态" style={{ width: 120 }} value={status} onChange={setStatus} options={[{ value: 'normal', label: '正常' }, { value: 'hold', label: '冻结' }]} />
          <Select allowClear placeholder="效期" style={{ width: 150 }} value={exp} onChange={setExp} options={[{ value: 0, label: '已过期' }, { value: 30, label: '30天内到期' }, { value: 90, label: '90天内到期' }]} />
        </Space>}
        columns={[
          { title: '商品', key: 'p', render: (_, r: any) => <div><b>{r.product_name}</b><div className="muted small">{r.product_code} {r.spec}</div></div> },
          { title: '批号', dataIndex: 'batch_no', key: 'batch_no', render: (v, r: any) => <a className="mono" onClick={() => nav(`/inventory/trace?product_id=${r.product_id}&batch_no=${encodeURIComponent(v)}`)}>{v}</a> },
          { title: '供应商', dataIndex: 'supplier_name', key: 'supplier_name' },
          { title: '生产日期', dataIndex: 'mfg_date', key: 'mfg_date', render: fmtDate },
          { title: '有效期至', dataIndex: 'expiry_date', key: 'expiry_date', render: (v, r: any) => <Space>{fmtDate(v)}<ExpiryTag days={r.days_to_expiry} /></Space> },
          { title: '库存', dataIndex: 'stock_qty', key: 'stock_qty', align: 'right', render: (v, r: any) => <Qty v={v} unit={r.unit} /> },
          { title: '状态', dataIndex: 'status', key: 'status', render: (v, r: any) => v === 'hold' ? <Tag color="red" title={r.hold_reason}>冻结：{r.hold_reason}</Tag> : <Tag color="green">正常</Tag> },
          { title: '', key: 'op', render: (_, r: any) => can('quality:write') && <Space>
            <a onClick={() => { setEdit(r); form.setFieldsValue({ mfg_date: r.mfg_date && dayjs(r.mfg_date), expiry_date: r.expiry_date && dayjs(r.expiry_date), remark: r.remark }) }}>日期</a>
            {(r.status !== 'hold' || can('quality:release')) && <a className={r.status === 'hold' ? '' : 'neg'} onClick={() => { setHold(r); setReason('') }}>{r.status === 'hold' ? '解冻' : '冻结'}</a>}</Space> },
        ]} />
      <Modal open={!!edit} title={`批次日期 · ${edit?.batch_no}`} onCancel={() => setEdit(null)} onOk={saveDates} destroyOnHidden>
        <Form form={form} layout="vertical">
          <Form.Item name="mfg_date" label="生产日期"><DatePicker style={{ width: '100%' }} /></Form.Item>
          <Form.Item name="expiry_date" label="有效期至"><DatePicker style={{ width: '100%' }} /></Form.Item>
          <Form.Item name="remark" label="备注"><Input /></Form.Item>
        </Form>
      </Modal>
      <Modal open={!!hold} title={`${hold?.status === 'hold' ? '解冻' : '冻结'}批次 · ${hold?.product_name} [${hold?.batch_no}]`} onCancel={() => setHold(null)} onOk={doHold}
        okButtonProps={{ danger: hold?.status !== 'hold' }} destroyOnHidden>
        <Input.TextArea rows={3} placeholder={hold?.status === 'hold' ? '解冻说明（如：复检合格）' : '冻结原因（必填，如：客户投诉待复检）'} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Modal>
    </>
  )
}

/** 调拨单 */
export function Transfers() {
  const can = useCan()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const [lines, setLines] = useState<any[]>([])
  const [busy, setBusy] = useState(false)
  const key = useRef(newIdemKey())
  const from = Form.useWatch('from_warehouse_id', form)
  const start = () => { key.current = newIdemKey(); form.resetFields(); form.setFieldsValue({ biz_date: bizToday() }); setLines([{ k: newIdemKey(), qty: '' }]); setOpen(true) }
  const upd = (k: string, p: any) => setLines((ls) => ls.map((l) => (l.k === k ? { ...l, ...p } : l)))
  const submit = async () => {
    const v = await form.validateFields()
    const ls = lines.filter((l) => l.product_id && l.qty)
    if (!ls.length || ls.some((l) => !qtyOk(l.qty))) return message.error('请填写有效的调拨数量')
    setBusy(true)
    try {
      const { data } = await http.post('/inventory/transfers', { ...v, biz_date: toApiDate(v.biz_date), lines: ls.map((l) => ({ product_id: l.product_id, batch_no: l.batch_no === undefined ? null : l.batch_no, qty: l.qty })) },
        { headers: { 'Idempotency-Key': key.current } })
      message.success(`调拨完成 ${data.doc_no}`); setOpen(false); qc.invalidateQueries()
    } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  return (
    <>
      <PageHeader title="库存调拨" sub={<span className="muted small">按批次在仓库间移库，成本随批次转移；已锁定库存不能调出</span>} />
      <ListPage tableKey="transfers" url="/inventory/transfers" searchPlaceholder="调拨单号"
        toolbar={can('inventory:adjust') && <Button type="primary" icon={<PlusOutlined />} onClick={start}>新建调拨</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <span className="mono">{v}</span> },
          { title: '日期', dataIndex: 'biz_date', key: 'biz_date' },
          { title: '调出', dataIndex: 'from_warehouse_name', key: 'f' },
          { title: '调入', dataIndex: 'to_warehouse_name', key: 't' },
          { title: '明细', key: 'lines', render: (_, r: any) => r.lines.map((l: any) => <Tag key={l.id}>{l.product_name} {l.batch_no && `[${l.batch_no}]`} {Number(l.qty)}{l.unit}</Tag>) },
          ...(can('cost:view') ? [{ title: '金额', dataIndex: 'total_amount', key: 'total_amount', align: 'right' as const, render: (v: string) => <Money v={v} /> }] : []),
          { title: '备注', dataIndex: 'remark', key: 'remark' },
        ]} />
      <Modal open={open} onCancel={() => setOpen(false)} onOk={submit} confirmLoading={busy} width={860} title="新建调拨" okText="确认调拨" destroyOnHidden>
        <Form form={form} layout="inline" style={{ marginBottom: 12 }}>
          <Form.Item name="from_warehouse_id" label="调出" rules={[{ required: true }]}><EntitySelect kind="warehouses" style={{ width: 150 }} /></Form.Item>
          <Form.Item name="to_warehouse_id" label="调入" rules={[{ required: true }]}><EntitySelect kind="warehouses" style={{ width: 150 }} /></Form.Item>
          <Form.Item name="biz_date" label="日期"><DatePicker /></Form.Item>
          <Form.Item name="remark" label="备注"><Input /></Form.Item>
        </Form>
        <Table<any> size="small" rowKey="k" dataSource={lines} pagination={false} columns={[
          { title: '商品', width: 280, render: (_, l) => <EntitySelect kind="products" style={{ width: '100%' }} value={l.product_id} onChange={(id) => upd(l.k, { product_id: id, batch_no: undefined })} /> },
          { title: '批次', render: (_, l) => <BatchPick productId={l.product_id} warehouseId={from} value={l.batch_no} onChange={(b) => upd(l.k, { batch_no: b })} /> },
          { title: '数量', width: 140, render: (_, l) => <Input value={l.qty} status={l.qty && !qtyOk(l.qty) ? 'error' : undefined} onChange={(e) => upd(l.k, { qty: e.target.value.trim() })} /> },
          { title: '', width: 40, render: (_, l) => <Button type="text" danger icon={<DeleteOutlined />} onClick={() => setLines((ls) => ls.filter((x) => x.k !== l.k))} /> },
        ]} />
        <Button type="dashed" block style={{ marginTop: 8 }} icon={<PlusOutlined />} onClick={() => setLines((ls) => [...ls, { k: newIdemKey(), qty: '' }])}>添加行</Button>
      </Modal>
    </>
  )
}

function BatchPick({ productId, warehouseId, value, onChange }: { productId?: number; warehouseId?: number; value?: string; onChange: (v?: string) => void }) {
  const { data } = useQuery({ queryKey: ['/inventory/balances', productId, warehouseId], enabled: !!productId && !!warehouseId,
    queryFn: async () => (await http.get('/inventory/balances', { params: { product_id: productId, warehouse_id: warehouseId, page_size: 100 } })).data })
  return <Select style={{ width: 220 }} value={value === undefined ? '__fifo' : value} onChange={(v) => onChange(v === '__fifo' ? undefined : v)}
    options={[{ value: '__fifo', label: '自动（先进先出）' }, ...(data?.items ?? []).map((b: any) => ({ value: b.batch_no, label: `${b.batch_no || '(无批号)'} · ${Number(b.qty)}` }))]} />
}

/** 盘点单列表 */
export function Counts() {
  const can = useCan()
  const nav = useNavigate()
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const key = useRef(newIdemKey())
  const create = async () => {
    const v = await form.validateFields()
    try {
      const { data } = await http.post('/inventory/counts', { ...v, count_date: toApiDate(v.count_date) }, { headers: { 'Idempotency-Key': key.current } })
      setOpen(false); nav(`/inventory/counts/${data.id}`)
    } catch (e) { notifyError(e) }
  }
  return (
    <>
      <PageHeader title="库存盘点" sub={<span className="muted small">生成盘点表（账面快照）→ 录入实盘 → 过账生成盘盈盘亏；差异按过账时账面数计算</span>} />
      <ListPage tableKey="counts" url="/inventory/counts" onRowClick={(r: any) => nav(`/inventory/counts/${r.id}`)}
        toolbar={can('inventory:adjust') && <Button type="primary" icon={<PlusOutlined />} onClick={() => { key.current = newIdemKey(); form.resetFields(); form.setFieldsValue({ count_date: bizToday() }); setOpen(true) }}>新建盘点</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '盘点日期', dataIndex: 'count_date', key: 'count_date' },
          { title: '仓库', dataIndex: 'warehouse_name', key: 'warehouse_name' },
          { title: '状态', dataIndex: 'status', key: 'status', render: (v) => <Tag color={v === 'posted' ? 'green' : v === 'draft' ? 'blue' : 'default'}>{{ draft: '盘点中', posted: '已过账', cancelled: '已作废' }[v as string]}</Tag> },
          { title: '进度', key: 'prog', render: (_, r: any) => `${r.counted_count} / ${r.line_count}` },
          ...(can('cost:view') ? [{ title: '盘盈', dataIndex: 'gain_amount', key: 'g', align: 'right' as const, render: (v: string) => <Money v={v} /> },
            { title: '盘亏', dataIndex: 'loss_amount', key: 'l', align: 'right' as const, render: (v: string) => <Money v={v} /> }] : []),
          { title: '制单', dataIndex: 'created_by_name', key: 'cb' },
        ]} />
      <Modal open={open} onCancel={() => setOpen(false)} onOk={create} title="新建盘点" okText="生成盘点表" destroyOnHidden>
        <Form form={form} layout="vertical">
          <Form.Item name="warehouse_id" label="仓库" rules={[{ required: true }]}><EntitySelect kind="warehouses" /></Form.Item>
          <Form.Item name="count_date" label="盘点日期"><DatePicker style={{ width: '100%' }} /></Form.Item>
          <Form.Item name="remark" label="备注"><Input /></Form.Item>
        </Form>
      </Modal>
    </>
  )
}

export function CountDetail() {
  const { id } = useParams()
  const can = useCan()
  const qc = useQueryClient()
  const [rows, setRows] = useState<any[]>([])
  const [busy, setBusy] = useState(false)
  const [add, setAdd] = useState<any>({})
  const { data: c, isLoading } = useQuery({ queryKey: ['/inventory/counts', id], queryFn: async () => (await http.get(`/inventory/counts/${id}`)).data })
  useEffect(() => { if (c) setRows(c.lines.map((l: any) => ({ ...l, input: l.counted_qty == null ? '' : String(Number(l.counted_qty)) }))) }, [c])
  if (isLoading || !c) return <Skeleton active />
  const draft = c.status === 'draft' && can('inventory:adjust')
  const payload = () => rows.filter((r) => r.input !== '' || r.counted_qty != null).map((r) => ({ product_id: r.product_id, batch_no: r.batch_no, counted_qty: r.input === '' ? null : r.input, remark: r.remark }))
  const save = async (silent = false) => {
    if (rows.some((r) => r.input !== '' && !qtyOk(r.input))) { message.error('实盘数量格式不正确'); return false }
    try { await http.put(`/inventory/counts/${c.id}`, { lines: payload() }); if (!silent) message.success('已保存'); qc.invalidateQueries({ queryKey: ['/inventory/counts'] }); return true } catch (e) { notifyError(e); return false }
  }
  const post = () => Modal.confirm({ title: '确认盘点过账？', content: '只处理已录入实盘数的行；差异按过账时的账面数量计算并立即调整库存。', onOk: async () => {
    setBusy(true)
    try { if (await save(true)) { await http.post(`/inventory/counts/${c.id}/post`); message.success('已过账'); qc.invalidateQueries() } } catch (e) { notifyError(e) } finally { setBusy(false) }
  } })
  const fillBook = () => setRows((rs) => rs.map((r) => (r.input === '' ? { ...r, input: String(Number(r.book_qty)) } : r)))
  return (
    <>
      <PageHeader title={<Space>盘点单 <span className="mono">{c.doc_no}</span></Space>}
        sub={<Space><Tag>{c.warehouse_name}</Tag>{fmtDate(c.count_date)}<Tag color={c.status === 'posted' ? 'green' : 'blue'}>{{ draft: '盘点中', posted: '已过账', cancelled: '已作废' }[c.status as string]}</Tag></Space>}
        extra={draft && <Space>
          <Button onClick={fillBook}>未录入行按账面填充</Button>
          <Button onClick={() => save()}>保存</Button>
          <Button danger onClick={() => Modal.confirm({ title: '作废盘点单？', onOk: async () => { await http.post(`/inventory/counts/${c.id}/cancel`); qc.invalidateQueries() } })}>作废</Button>
          <Button type="primary" loading={busy} onClick={post}>过账</Button>
        </Space>} />
      {c.status === 'posted' && can('cost:view') && <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={6}><Card size="small"><Statistic title="盘盈金额" value={c.gain_amount} prefix="¥" /></Card></Col>
        <Col span={6}><Card size="small"><Statistic title="盘亏金额" value={c.loss_amount} prefix="¥" /></Card></Col>
      </Row>}
      <Card size="small">
        <Table<any> size="small" rowKey={(r) => `${r.product_id}|${r.batch_no}`} dataSource={rows} pagination={false} scroll={{ y: 560 }} columns={[
          { title: '商品', render: (_, r) => <div><b>{r.product_name}</b><div className="muted small">{r.product_code} {r.spec}</div></div> },
          { title: '批号', dataIndex: 'batch_no', render: (v) => v || <span className="muted">(无批号)</span> },
          { title: '账面（快照）', dataIndex: 'book_qty', align: 'right', render: (v, r) => <Qty v={v} unit={r.unit} /> },
          { title: '实盘数量', width: 150, render: (_, r) => draft ? <Input size="small" value={r.input} status={r.input && !qtyOk(r.input) ? 'error' : undefined}
            onChange={(e) => setRows((rs) => rs.map((x) => (x === r ? { ...x, input: e.target.value.trim() } : x)))} /> : <Qty v={r.counted_qty} /> },
          { title: '差异', align: 'right', render: (_, r) => {
            const d = c.status === 'posted' ? r.diff_qty : (r.input && qtyOk(r.input) ? sub(r.input, r.book_qty) : null)
            return d == null ? '-' : <span className={cmp(d, 0) < 0 ? 'neg' : cmp(d, 0) > 0 ? 'pos' : 'muted'}><Qty v={d} /></span>
          } },
          ...(c.status === 'posted' ? [{ title: '过账时账面', dataIndex: 'posted_book_qty', align: 'right' as const, render: (v: string, r: any) => <span className={v != null && cmp(v, r.book_qty) !== 0 ? 'warn-text' : ''}><Qty v={v} /></span> },
            ...(can('cost:view') ? [{ title: '差异金额', dataIndex: 'amount', align: 'right' as const, render: (v: string) => <Money v={v} color /> }] : [])] : []),
          { title: '备注', render: (_, r) => draft ? <Input size="small" value={r.remark} onChange={(e) => setRows((rs) => rs.map((x) => (x === r ? { ...x, remark: e.target.value } : x)))} /> : r.remark },
        ]} />
        {draft && <Space style={{ marginTop: 10 }}>
          <span className="muted">盘点表外发现的货物：</span>
          <EntitySelect kind="products" style={{ width: 240 }} value={add.product_id} onChange={(pid, it) => setAdd({ ...add, product_id: pid, item: it })} />
          <Input placeholder="批号" style={{ width: 140 }} value={add.batch_no} onChange={(e) => setAdd({ ...add, batch_no: e.target.value.trim() })} />
          <Button icon={<PlusOutlined />} onClick={() => {
            if (!add.product_id) return
            if (rows.some((r) => r.product_id === add.product_id && r.batch_no === (add.batch_no ?? ''))) return message.warning('该行已存在')
            setRows((rs) => [...rs, { product_id: add.product_id, product_name: add.item?.name, product_code: add.item?.code, unit: add.item?.base_unit, batch_no: add.batch_no ?? '', book_qty: '0', input: '' }])
            setAdd({})
          }}>添加行</Button>
        </Space>}
      </Card>
    </>
  )
}

/** 锁库记录 */
export function Reservations() {
  const can = useCan()
  const qc = useQueryClient()
  const [active, setActive] = useState(true)
  const release = (r: any) => {
    let reason = ''
    Modal.confirm({ title: `释放锁库 · ${r.doc_no} ${r.product_name}`, content: <Input placeholder="释放原因" onChange={(e) => { reason = e.target.value }} />, onOk: async () => {
      if (!reason.trim()) { message.error('请填写原因'); throw new Error('reason') }
      try { await http.post(`/inventory/reservations/${r.id}/release`, { reason }); qc.invalidateQueries() } catch (e) { notifyError(e) }
    } })
  }
  return (
    <>
      <PageHeader title="锁库记录" sub={<span className="muted small">为销售订单锁定的库存，其他订单不能出库或调出；出库时自动核销，订单关闭/作废时自动释放</span>} />
      <ListPage tableKey="reservations" url="/inventory/reservations" params={{ active }}
        filters={<Select value={active} onChange={setActive} style={{ width: 130 }} options={[{ value: true, label: '生效中' }, { value: false, label: '全部' }]} />}
        columns={[
          { title: '销售订单', dataIndex: 'doc_no', key: 'doc_no', render: (v, r: any) => <a className="mono" href={`/sales/orders/${r.sales_order_id}`}>{v}</a> },
          { title: '客户', dataIndex: 'customer_name', key: 'customer_name' },
          { title: '商品', dataIndex: 'product_name', key: 'product_name' },
          { title: '仓库', dataIndex: 'warehouse_name', key: 'warehouse_name' },
          { title: '批号', dataIndex: 'batch_no', key: 'batch_no', render: (v) => v || <span className="muted">任意批次</span> },
          { title: '锁定', dataIndex: 'qty', key: 'qty', align: 'right', render: (v, r: any) => <Qty v={v} unit={r.unit} /> },
          { title: '已出库', dataIndex: 'consumed_qty', key: 'consumed_qty', align: 'right', render: (v) => <Qty v={v} /> },
          { title: '来源', dataIndex: 'source', key: 'source', render: (v, r: any) => v === 'po_receipt' ? <Tag color="blue" title={r.remark}>以销定采到货</Tag> : <Tag>手工锁库</Tag> },
          { title: '状态', key: 'st', render: (_, r: any) => r.active ? <Tag color="green">生效</Tag> : <Tag title={r.release_reason}>已释放</Tag> },
          { title: '时间', dataIndex: 'created_at', key: 'created_at', render: fmtDateTime },
          { title: '', key: 'op', render: (_, r: any) => r.active && can('inventory:reserve') && <a onClick={() => release(r)}>释放</a> },
        ]} />
    </>
  )
}

/** 锁库 for one sales order line. */
export function ReserveModal({ order, line, open, onClose }: { order: any; line: any; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const [wh, setWh] = useState<number>()
  const [batch, setBatch] = useState('')
  const [qty, setQty] = useState('')
  useEffect(() => { if (open && line) { setQty(String(Number(sub(line.qty, line.shipped_qty)))); setBatch('') } }, [open])
  const { data } = useQuery({ queryKey: ['/inventory/balances', line?.product_id, wh], enabled: !!line && !!wh,
    queryFn: async () => (await http.get('/inventory/balances', { params: { product_id: line.product_id, warehouse_id: wh, page_size: 100 } })).data })
  const submit = async () => {
    if (!wh || !qtyOk(qty)) return message.error('请选择仓库并填写数量')
    try { await http.post('/inventory/reservations', { sales_order_line_id: line.id, warehouse_id: wh, batch_no: batch, qty }); message.success('已锁库'); qc.invalidateQueries(); onClose() } catch (e) { notifyError(e) }
  }
  if (!line) return null
  return (
    <Modal open={open} onCancel={onClose} onOk={submit} title={`锁库 · ${order.doc_no} 第${line.line_no}行 ${line.product_name}`} okText="锁定" destroyOnHidden>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title="锁定后其他订单不能出库或调出这部分库存。数量按基本单位。" />
      <Form layout="vertical">
        <Form.Item label="仓库"><EntitySelect kind="warehouses" value={wh} onChange={(id) => setWh(id)} /></Form.Item>
        <Form.Item label="批次"><Select value={batch} onChange={setBatch} options={[{ value: '', label: '任意批次' }, ...(data?.items ?? []).map((b: any) => ({ value: b.batch_no, label: `${b.batch_no || '(无批号)'} · ${Number(b.qty)}` }))]} /></Form.Item>
        <Form.Item label={`数量（${line.base_unit}）`}><Input value={qty} onChange={(e) => setQty(e.target.value.trim())} /></Form.Item>
      </Form>
    </Modal>
  )
}

/** 批次追溯 */
export function Trace() {
  const [sp, setSp] = useSearchParams()
  const nav = useNavigate()
  const pid = sp.get('product_id') ? Number(sp.get('product_id')) : undefined
  const bn = sp.get('batch_no') ?? ''
  const [p, setP] = useState<number | undefined>(pid)
  const [b, setB] = useState(bn)
  const { data, isFetching, error } = useQuery({ queryKey: ['/inventory/trace', pid, bn], enabled: !!pid && !!bn,
    queryFn: async () => (await http.get('/inventory/trace', { params: { product_id: pid, batch_no: bn } })).data })
  return (
    <>
      <PageHeader title="批次追溯" sub={<span className="muted small">向上追溯供应商与入库，向下追溯客户与出库；含质检文件与质量投诉</span>} />
      <Card size="small" style={{ marginBottom: 12 }}>
        <Space wrap>
          <EntitySelect kind="products" style={{ width: 280 }} value={p} onChange={(id) => setP(id)} />
          <Input placeholder="批号" style={{ width: 200 }} value={b} onChange={(e) => setB(e.target.value.trim())} onPressEnter={() => p && b && setSp({ product_id: String(p), batch_no: b })} />
          <Button type="primary" onClick={() => p && b && setSp({ product_id: String(p), batch_no: b })}>追溯</Button>
        </Space>
      </Card>
      {isFetching && <Skeleton active />}
      {error && <Alert type="error" title="查询失败" />}
      {data && !isFetching && (
        <Row gutter={12}>
          <Col xs={24} xl={8}>
            <Card size="small" title="批次信息">
              <Descriptions size="small" column={1}>
                <Descriptions.Item label="商品">{data.product.name}（{data.product.code}）</Descriptions.Item>
                <Descriptions.Item label="CAS">{data.product.cas_no ?? '-'}</Descriptions.Item>
                <Descriptions.Item label="批号"><span className="mono">{bn}</span></Descriptions.Item>
                <Descriptions.Item label="供应商">{data.batch?.supplier_name ?? '-'}</Descriptions.Item>
                <Descriptions.Item label="生产日期">{fmtDate(data.batch?.mfg_date)}</Descriptions.Item>
                <Descriptions.Item label="有效期至">{fmtDate(data.batch?.expiry_date)}</Descriptions.Item>
                <Descriptions.Item label="状态">{data.batch?.status === 'hold' ? <Tag color="red">冻结：{data.batch.hold_reason}</Tag> : <Tag color="green">正常</Tag>}</Descriptions.Item>
                <Descriptions.Item label="当前库存">{data.balances.length ? data.balances.map((x: any) => <Tag key={x.id}>{x.warehouse_name} {Number(x.qty)}</Tag>) : '0'}</Descriptions.Item>
                <Descriptions.Item label="涉及客户">{data.customers.length ? data.customers.map((c: string) => <Tag key={c} color="blue">{c}</Tag>) : '-'}</Descriptions.Item>
              </Descriptions>
            </Card>
            <Card size="small" title={`质检与合规文件（${data.documents.length}）`} style={{ marginTop: 12 }}>
              {data.documents.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无批次文件（如 COA）" /> :
                data.documents.map((d: any) => <div key={d.id}><Tag>{d.doc_type_label}</Tag><a href={`/quality/documents?id=${d.id}`}>{d.title}</a></div>)}
            </Card>
            <Card size="small" title={`质量投诉（${data.complaints.length}）`} style={{ marginTop: 12 }}>
              {data.complaints.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无" /> :
                data.complaints.map((c: any) => <div key={c.id}><a onClick={() => nav(`/quality/complaints/${c.id}`)} className="mono">{c.doc_no}</a> {c.customer_name} <Tag>{c.status_label}</Tag></div>)}
            </Card>
          </Col>
          <Col xs={24} xl={16}>
            <Card size="small" title="来源（入库）">
              <Table<any> size="small" rowKey="doc_no" dataSource={data.inbound} pagination={false} columns={[
                { title: '入库单', dataIndex: 'doc_no', render: (v, r) => <a className="mono" onClick={() => nav(`/purchase/orders/${r.order_id}`)}>{v}</a> },
                { title: '日期', dataIndex: 'biz_date' }, { title: '供应商', dataIndex: 'supplier_name' },
                { title: '采购单', dataIndex: 'order_doc_no', render: (v) => <span className="mono">{v}</span> },
                { title: '数量', dataIndex: 'qty', render: (v) => <Qty v={v} /> }, { title: '已退', dataIndex: 'returned_qty', render: (v) => <Qty v={v} /> },
              ]} />
            </Card>
            <Card size="small" title="去向（出库）" style={{ marginTop: 12 }}>
              <Table<any> size="small" rowKey="doc_no" dataSource={data.outbound} pagination={false} columns={[
                { title: '出库单', dataIndex: 'doc_no', render: (v, r) => <a className="mono" onClick={() => nav(`/sales/orders/${r.order_id}`)}>{v}</a> },
                { title: '日期', dataIndex: 'biz_date' }, { title: '客户', dataIndex: 'customer_name', render: (v, r) => <Space>{v}{r.direct && <Tag color="purple">直发</Tag>}</Space> },
                { title: '销售单', dataIndex: 'order_doc_no', render: (v) => <span className="mono">{v}</span> },
                { title: '数量', dataIndex: 'qty', render: (v) => <Qty v={v} /> }, { title: '已退', dataIndex: 'returned_qty', render: (v) => <Qty v={v} /> },
              ]} />
            </Card>
            <Card size="small" title="批次流水" style={{ marginTop: 12 }}>
              <Timeline items={data.movements.map((m: any) => ({ color: cmp(m.qty, 0) < 0 ? 'red' : cmp(m.qty, 0) > 0 ? 'green' : 'gray',
                content: <Space wrap><span>{m.biz_date}</span><Tag color={MOVE_TYPE_COLORS[m.move_type]}>{m.move_label}</Tag><span className="mono">{m.doc_no}</span>
                  <span>{m.warehouse_name}</span><Qty v={m.qty} /><span className="muted">{m.partner_name}</span></Space> }))} />
            </Card>
          </Col>
        </Row>
      )}
      {!pid && <Empty description="选择商品并输入批号" />}
    </>
  )
}
