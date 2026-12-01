import { Alert, Checkbox, Col, DatePicker, Form, Input, Modal, Row, Space, Table, Tag, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { http, newIdemKey, notifyError } from '../../api/client'
import { EntitySelect } from '../../components/EntitySelect'
import { Money, Qty } from '../../components/common'
import { cmp, div, fmtQty, mul, round, sub } from '../../utils/decimal'
import { bizToday, toApiDate } from '../../utils/date'
import { type ChargeRow, CustomerCharges, PayableCharges, chargesValid, customerPayload, payablePayload } from '../../components/charges'
import { useCan } from '../../store/auth'

const decOk = (v: string) => v === '' || /^\d+(\.\d{1,4})?$/.test(v)
const trim0 = (v: string) => (v.includes('.') ? v.replace(/\.?0+$/, '') : v)

/** 以销定采: create a purchase order (optionally supplier direct-ship) from an approved sales order. */
export function ProcurementModal({ so, open, onClose }: { so: any; open: boolean; onClose: () => void }) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const [rows, setRows] = useState<any[]>([])
  const [supplier, setSupplier] = useState<number>()
  const [direct, setDirect] = useState(false)
  const [busy, setBusy] = useState(false)
  const key = useRef(newIdemKey())
  const { data } = useQuery({ queryKey: ['/procurement', so.id, open], enabled: open, queryFn: async () => (await http.get(`/sales-orders/${so.id}/procurement`)).data })
  useEffect(() => {
    if (!data) return
    key.current = newIdemKey()
    setDirect(false)
    setSupplier(data.lines.find((l: any) => l.last_supplier_id)?.last_supplier_id)
    setRows(data.lines.map((l: any) => {
      const f = l.unit_factor
      const price = l.last_price == null ? '' : l.last_price_unit === l.unit ? l.last_price : l.last_price_unit === l.base_unit ? mul(l.last_price, f, 4) : ''
      return { ...l, input: cmp(l.suggested_qty, 0) > 0 ? trim0(div(l.suggested_qty, f, 4)) : '', price: price ? trim0(round(price, 4)) : '' }
    }))
  }, [data])

  const submit = async () => {
    const lines = rows.filter((r) => r.input && cmp(r.input, 0) > 0)
    if (!supplier) return message.error('请选择供应商')
    if (!lines.length) return message.error('请填写采购数量')
    if (lines.some((r) => !decOk(r.input) || !decOk(r.price) || r.price === '')) return message.error('数量或单价无效')
    setBusy(true)
    try {
      const { data: po } = await http.post(`/sales-orders/${so.id}/purchase-orders`, {
        supplier_id: supplier, direct_ship: direct,
        lines: lines.map((r) => ({ sales_order_line_id: r.sales_order_line_id, unit: r.unit, qty: r.input, unit_price: r.price })),
      }, { headers: { 'Idempotency-Key': key.current } })
      message.success(`已生成采购订单 ${po.doc_no}（草稿）`)
      qc.invalidateQueries()
      onClose()
      nav(`/purchase/orders/${po.id}`)
    } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  return (
    <Modal open={open} onCancel={onClose} onOk={submit} confirmLoading={busy} width={1060} destroyOnHidden okText="生成采购订单"
      title={`以销定采 · ${so.doc_no}`}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title="建议采购 = 未发数量 − 已关联采购 − 可用库存（扣除其他订单预留）。生成的采购订单为草稿，需审核后执行。" />
      <Space style={{ marginBottom: 12 }} wrap>
        <span>供应商</span>
        <EntitySelect kind="suppliers" style={{ width: 300 }} value={supplier} onChange={(id) => setSupplier(id)} />
        <Checkbox checked={direct} onChange={(e) => setDirect(e.target.checked)}>供应商直发客户（货物不入我方仓库）</Checkbox>
        {direct && <span className="muted small">收货地址：{data?.order.delivery_address ?? '-'}</span>}
      </Space>
      <Table<any> size="small" rowKey="sales_order_line_id" pagination={false} dataSource={rows} columns={[
        { title: '商品', render: (_, r) => <div><b>{r.product_name}</b><div className="muted small">{r.product_code} {r.spec}</div></div> },
        { title: '订单数量', render: (_, r) => <Qty v={r.ordered_qty} unit={r.base_unit} /> },
        { title: '未发', render: (_, r) => <Qty v={r.open_qty} /> },
        { title: '已关联采购', render: (_, r) => <Qty v={r.linked_po_qty} /> },
        { title: '可用库存', render: (_, r) => <Qty v={r.free_stock} /> },
        { title: '建议采购', render: (_, r) => <b><Qty v={r.suggested_qty} unit={r.base_unit} /></b> },
        { title: '上次供应商', render: (_, r) => r.last_supplier_name ?? <span className="muted">-</span> },
        { title: '本次采购', width: 150, render: (_, r) => (
          <div>
            <Input size="small" value={r.input} status={!decOk(r.input) ? 'error' : undefined} suffix={<span className="muted small">{r.unit}</span>}
              onChange={(e) => setRows((rs) => rs.map((x) => (x.sales_order_line_id === r.sales_order_line_id ? { ...x, input: e.target.value.trim() } : x)))} />
            {r.unit !== r.base_unit && r.input && decOk(r.input) && <div className="muted small">= {fmtQty(mul(r.input, r.unit_factor, 4))} {r.base_unit}</div>}
          </div>) },
        { title: '采购单价', width: 140, render: (_, r) => (
          <Input size="small" prefix="¥" value={r.price} suffix={<span className="muted small">/{r.unit}</span>} status={!decOk(r.price) ? 'error' : undefined}
            onChange={(e) => setRows((rs) => rs.map((x) => (x.sales_order_line_id === r.sales_order_line_id ? { ...x, price: e.target.value.trim() } : x)))} />) },
        { title: '金额', align: 'right', render: (_, r) => (r.input && r.price && decOk(r.input) && decOk(r.price) ? <Money v={mul(r.input, r.price)} /> : '-') },
      ]} />
    </Modal>
  )
}

/** 直发确认: supplier delivered straight to the customer -> posts purchase receipt + sales shipment together. */
export function DirectShipModal({ po, open, onClose }: { po: any; open: boolean; onClose: () => void }) {
  const [pay, setPay] = useState<ChargeRow[]>([])
  const [cust, setCust] = useState<ChargeRow[]>([])
  const can = useCan()
  const qc = useQueryClient()
  const [form] = Form.useForm()
  const [rows, setRows] = useState<any[]>([])
  const [busy, setBusy] = useState(false)
  const key = useRef(newIdemKey())
  useEffect(() => {
    if (!open) return
    key.current = newIdemKey(); form.resetFields(); form.setFieldsValue({ biz_date: bizToday() }); setPay([]); setCust([])
    setRows(po.lines.map((l: any) => {
      const remain = sub(l.qty, l.received_qty)
      return { ...l, input: cmp(remain, 0) > 0 ? trim0(div(remain, l.unit_factor, 4)) : '', settle: '', ssettle: '', batch: '' }
    }))
  }, [open])
  const upd = (id: number, p: any) => setRows((rs) => rs.map((x) => (x.id === id ? { ...x, ...p } : x)))
  const submit = async () => {
    const v = await form.validateFields()
    const lines = rows.filter((r) => r.input && cmp(r.input, 0) > 0)
    if (!lines.length) return message.error('请填写直发数量')
    if (!chargesValid(pay) || !chargesValid(cust)) return message.error('费用金额无效')
    if (lines.some((r) => !decOk(r.input) || !decOk(r.settle) || !decOk(r.ssettle))) return message.error('数量格式不正确')
    const base = (x: string, f: string) => (x ? mul(x, f, 4) : undefined)
    setBusy(true)
    try {
      const { data } = await http.post(`/purchase-orders/${po.id}/direct-ship`, {
        ...v, biz_date: toApiDate(v.biz_date),
        lines: lines.map((r) => ({ order_line_id: r.id, qty: base(r.input, r.unit_factor), settle_qty: base(r.settle, r.unit_factor),
          sales_settle_qty: base(r.ssettle, r.unit_factor), batch_no: r.batch || undefined })),
        charges: payablePayload(pay), customer_charges: customerPayload(cust),
      }, { headers: { 'Idempotency-Key': key.current } })
      message.success(`直发完成：入库 ${data.receipt.doc_no}，出库 ${data.shipment.doc_no}`)
      qc.invalidateQueries()
      onClose()
    } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  return (
    <Modal open={open} onCancel={onClose} onOk={submit} confirmLoading={busy} width={1060} destroyOnHidden okText="确认直发"
      title={`供应商直发确认 · ${po.doc_no} → ${po.sales_order_doc_no}`}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title={`供应商已将货物直接送达客户 ${po.customer_name ?? ''}。确认后同时生成采购入库（应付）与销售出库（应收），货物经“直发在途”虚拟仓，不占用实际库存。`} />
      <Form form={form} layout="vertical">
        <Row gutter={12}>
          <Col span={5}><Form.Item name="biz_date" label="送达日期" rules={[{ required: true }]}><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={5}><Form.Item name="carrier" label="承运方"><Input /></Form.Item></Col>
          <Col span={4}><Form.Item name="vehicle_no" label="车牌号"><Input /></Form.Item></Col>
          <Col span={4}><Form.Item name="driver" label="司机"><Input /></Form.Item></Col>
          <Col span={6}><Form.Item name="remark" label="备注"><Input /></Form.Item></Col>
        </Row>
      </Form>
      <Table<any> size="small" rowKey="id" pagination={false} dataSource={rows} columns={[
        { title: '商品', render: (_, r) => <b>{r.product_name}</b> },
        { title: '采购数量', render: (_, r) => <Qty v={r.unit_qty} unit={r.unit} /> },
        { title: '已直发', render: (_, r) => <Qty v={div(r.received_qty, r.unit_factor, 4)} unit={r.unit} /> },
        { title: '销售行未发', render: (_, r) => <Qty v={po.sales_line_open?.[r.id] ? div(po.sales_line_open[r.id], r.unit_factor, 4) : undefined} unit={r.unit} /> },
        { title: '本次送达', width: 120, render: (_, r) => <Input size="small" value={r.input} status={!decOk(r.input) ? 'error' : undefined} suffix={<span className="muted small">{r.unit}</span>} onChange={(e) => upd(r.id, { input: e.target.value.trim() })} /> },
        { title: '供应商结算', width: 120, render: (_, r) => <Input size="small" value={r.settle} placeholder={r.input || '同送达'} status={!decOk(r.settle) ? 'error' : undefined} onChange={(e) => upd(r.id, { settle: e.target.value.trim() })} /> },
        { title: '客户结算', width: 120, render: (_, r) => <Input size="small" value={r.ssettle} placeholder={r.input || '同送达'} status={!decOk(r.ssettle) ? 'error' : undefined} onChange={(e) => upd(r.id, { ssettle: e.target.value.trim() })} /> },
        { title: '批号', width: 150, render: (_, r) => <Input size="small" value={r.batch} placeholder="默认按采购单生成" onChange={(e) => upd(r.id, { batch: e.target.value.trim() })} /> },
      ]} />
      <PayableCharges value={pay} onChange={setPay} allocate title="运输费用" payeeLabel="收款方（默认本供应商）" hint="计入本次直发货物成本（即该销售订单的销售成本）" />
      {can('sales:price') && <CustomerCharges value={cust} onChange={setCust} />}
    </Modal>
  )
}

export function LinkedPOs({ list }: { list: any[] }) {
  const nav = useNavigate()
  if (!list?.length) return null
  return (
    <Space wrap>
      <span className="muted">关联采购：</span>
      {list.map((p) => (
        <Tag key={p.id} color={p.direct_ship ? 'purple' : 'blue'} style={{ cursor: 'pointer' }} onClick={() => nav(`/purchase/orders/${p.id}`)}>
          {p.direct_ship ? '直发 ' : ''}{p.doc_no} · {p.supplier_name}
        </Tag>
      ))}
    </Space>
  )
}
