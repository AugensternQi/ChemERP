import { Alert, Button, DatePicker, Form, Input, Modal, Select, Space, Table, Tooltip, message, Row, Col } from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { http, newIdemKey, notifyError } from '../../api/client'
import { EntitySelect } from '../../components/EntitySelect'
import { Qty, packageHint } from '../../components/common'
import { type ChargeRow, CustomerCharges, chargesValid, customerPayload } from '../../components/charges'
import { useCan } from '../../store/auth'
import { cmp, div, fmtQty, mul, sub } from '../../utils/decimal'
import { bizToday, dayjs, toApiDate } from '../../utils/date'
import type { Kind } from './OrderForm'

const decOk = (v: string) => v === '' || /^\d+(\.\d{1,4})?$/.test(v)

function BatchSelect({ productId, warehouseId, value, onChange }: { productId: number; warehouseId?: number; value?: string; onChange: (v?: string) => void }) {
  const { data } = useQuery({
    queryKey: ['/inventory/balances', productId, warehouseId], enabled: !!warehouseId,
    queryFn: async () => (await http.get('/inventory/balances', { params: { product_id: productId, warehouse_id: warehouseId, page_size: 100 } })).data,
  })
  const total = (data?.items ?? []).reduce((s: number, b: any) => s + Number(b.qty), 0)
  return (
    <Select style={{ width: 210 }} value={value ?? ''} onChange={(v) => onChange(v || undefined)}
      options={[{ value: '', label: `自动（先进先出）· 可用 ${fmtQty(String(total))}` },
        ...(data?.items ?? []).map((b: any) => ({ value: b.batch_no, label: `${b.batch_no || '(无批号)'} · ${fmtQty(b.qty)}` }))]} />
  )
}

/** Receive (purchase) or ship (sales) goods against an approved order. Posts inventory + AR/AP. */
export function FulfilModal({ kind, order, open, onClose }: { kind: Kind; order: any; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const [form] = Form.useForm()
  const [rows, setRows] = useState<any[]>([])
  const [charges, setCharges] = useState<any[]>([])
  const [custCharges, setCustCharges] = useState<ChargeRow[]>([])
  const can = useCan()
  const [saving, setSaving] = useState(false)
  const key = useRef(newIdemKey())
  const wh = Form.useWatch('warehouse_id', form)
  const doneField = kind === 'sales' ? 'shipped_qty' : 'received_qty'
  const { data: whs } = useQuery({ queryKey: ['/warehouses', 'active'], queryFn: async () => (await http.get('/warehouses', { params: { active: true } })).data })

  useEffect(() => {
    if (!open) return
    key.current = newIdemKey()
    form.resetFields()
    setCharges([])
    setCustCharges([])
    form.setFieldsValue({ biz_date: bizToday(), delivery_address: order.delivery_address })
    setRows(order.lines.map((l: any) => {
      const remain = sub(l.qty, l[doneField])
      const remainUnit = div(remain, l.unit_factor, 4)  // in the order's entry unit
      return { ...l, remain, input: cmp(remain, 0) > 0 ? fmtQty(remainUnit).replace(/,/g, '') : '', settle: '', batch_no: undefined }
    }))
  }, [open])
  useEffect(() => { if (open && whs?.items?.length && !form.getFieldValue('warehouse_id')) form.setFieldValue('warehouse_id', whs.items[0].id) }, [open, whs])

  const upc = (k: string, patch: any) => setCharges((cs) => cs.map((c) => (c.k === k ? { ...c, ...patch } : c)))
  const submit = async () => {
    const v = await form.validateFields()
    const lines = rows.filter((r) => r.input && cmp(r.input, 0) > 0)
    if (!lines.length) return message.error('请填写本次数量')
    if (lines.some((r) => !decOk(r.input) || !decOk(r.settle) || (r.settle && cmp(r.settle, 0) <= 0))) return message.error('数量格式不正确')
    if (kind === 'purchase' && lines.some((r) => !r.batch_no)) {
      const ok = await new Promise((res) => Modal.confirm({ title: '部分明细未填写批号', content: '化工品建议按批号入库以便追溯，是否继续？', onOk: () => res(true), onCancel: () => res(false) }))
      if (!ok) return
    }
    const chg = charges.filter((c) => c.amount)
    if (chg.some((c) => !/^\d+(\.\d{1,2})?$/.test(c.amount) || Number(c.amount) <= 0)) return message.error('费用金额无效')
    if (kind === 'sales' && chg.some((c) => !c.supplier_id)) return message.error('出库运费请选择承运商')
    if (!chargesValid(custCharges)) return message.error('向客户收取的金额无效')
    setSaving(true)
    try {
      // inputs are in the order line's unit; the API takes base-unit quantities
      const body = { ...v, biz_date: toApiDate(v.biz_date), lines: lines.map((r) => ({
        order_line_id: r.id, qty: mul(r.input, r.unit_factor, 4), settle_qty: r.settle ? mul(r.settle, r.unit_factor, 4) : undefined, batch_no: r.batch_no,
        mfg_date: toApiDate(r.mfg_date), expiry_date: toApiDate(r.expiry_date) })),
        charges: chg.map((c) => ({ charge_type: c.charge_type, amount: c.amount, supplier_id: c.supplier_id, allocate_by: c.allocate_by })),
        ...(kind === 'sales' ? { customer_charges: customerPayload(custCharges) } : {}) }
      const url = kind === 'sales' ? `/sales-orders/${order.id}/shipments` : `/purchase-orders/${order.id}/receipts`
      const { data } = await http.post(url, body, { headers: { 'Idempotency-Key': key.current } })
      message.success(`${kind === 'sales' ? '出库' : '入库'}成功：${data.doc_no}`)
      qc.invalidateQueries()
      onClose()
    } catch (e) { notifyError(e) } finally { setSaving(false) }
  }

  return (
    <Modal open={open} onCancel={onClose} onOk={submit} confirmLoading={saving} width={1000} destroyOnHidden
      title={kind === 'sales' ? `销售出库 · ${order.doc_no}` : `采购入库 · ${order.doc_no}`} okText={kind === 'sales' ? '确认出库' : '确认入库'}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title={kind === 'sales'
        ? '确认后立即扣减库存并生成应收账款。按实际发货数量填写（允许小幅超出订单数量）。'
        : '确认后立即增加库存并生成应付账款。按实际到货（过磅）数量填写。'} />
      <Form form={form} layout="vertical">
        <Row gutter={12}>
          <Col span={8}><Form.Item name="warehouse_id" label="仓库" rules={[{ required: true }]}><EntitySelect kind="warehouses" /></Form.Item></Col>
          <Col span={6}><Form.Item name="biz_date" label="业务日期" rules={[{ required: true }]}><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          {kind === 'sales' && <>
            <Col span={10}><Form.Item name="delivery_address" label="收货地址"><Input /></Form.Item></Col>
            <Col span={8}><Form.Item name="carrier" label="承运商"><Input /></Form.Item></Col>
            <Col span={6}><Form.Item name="vehicle_no" label="车牌号"><Input /></Form.Item></Col>
            <Col span={4}><Form.Item name="driver" label="司机"><Input /></Form.Item></Col>
          </>}
          <Col span={kind === 'sales' ? 6 : 10}><Form.Item name="remark" label="备注"><Input /></Form.Item></Col>
        </Row>
      </Form>
      <Table<any> size="small" rowKey="id" dataSource={rows} pagination={false}
        columns={[
          { title: '商品', render: (_, r) => <div><b>{r.product_name}</b><div className="muted small">{r.product_code} {r.spec}</div></div> },
          { title: '订单数量', render: (_, r) => <Qty v={r.unit_qty} unit={r.unit} /> },
          { title: kind === 'sales' ? '已出库' : '已入库', render: (_, r) => <Qty v={div(r[doneField], r.unit_factor, 4)} unit={r.unit} /> },
          { title: kind === 'sales' ? '本次实发' : '本次实收', width: 140, render: (_, r) => (
            <div>
              <Input size="small" value={r.input} status={!decOk(r.input) ? 'error' : undefined} suffix={<span className="muted small">{r.unit}</span>}
                onChange={(e) => setRows((rs) => rs.map((x) => (x.id === r.id ? { ...x, input: e.target.value.trim() } : x)))} />
              <div className="muted small">{r.unit !== r.base_unit && r.input && decOk(r.input) ? `= ${fmtQty(mul(r.input, r.unit_factor, 4))} ${r.base_unit}` : packageHint(r.input, r.package_size, r.package_unit)}</div>
            </div>) },
          { title: <Tooltip title={kind === 'sales' ? '客户签收/过磅数量，按此开票收款；留空 = 实发数量' : '供应商结算/开票数量，按此计应付；留空 = 实收数量'}>结算数量 ⓘ</Tooltip>, width: 130, render: (_, r) => (
            <Input size="small" value={r.settle} placeholder={r.input || '同实发'} status={!decOk(r.settle) ? 'error' : undefined} suffix={<span className="muted small">{r.unit}</span>}
              onChange={(e) => setRows((rs) => rs.map((x) => (x.id === r.id ? { ...x, settle: e.target.value.trim() } : x)))} />) },
          { title: '批号', width: 230, render: (_, r) => kind === 'purchase'
            ? <div>
                <Input size="small" placeholder="供应商批号/入库批号" value={r.batch_no} onChange={(e) => setRows((rs) => rs.map((x) => (x.id === r.id ? { ...x, batch_no: e.target.value.trim() || undefined } : x)))} />
                {r.batch_no && <Space size={4} style={{ marginTop: 4 }}>
                  <DatePicker size="small" placeholder="生产日期" style={{ width: 110 }} value={r.mfg_date} onChange={(d) => setRows((rs) => rs.map((x) => (x.id === r.id ? { ...x, mfg_date: d } : x)))} />
                  <DatePicker size="small" placeholder="有效期至" style={{ width: 110 }} value={r.expiry_date} onChange={(d) => setRows((rs) => rs.map((x) => (x.id === r.id ? { ...x, expiry_date: d } : x)))} />
                </Space>}
              </div>
            : <BatchSelect productId={r.product_id} warehouseId={wh} value={r.batch_no} onChange={(b) => setRows((rs) => rs.map((x) => (x.id === r.id ? { ...x, batch_no: b } : x)))} /> },
        ]} />
      <div className="charges-box">
        <Space style={{ marginBottom: 6 }}>
          <b>{kind === 'sales' ? '出库费用' : '入库费用'}</b>
          <span className="muted small">{kind === 'sales' ? '我方承担的运费等，计入订单成本（减少毛利），并生成对承运商的应付' : '运费/装卸费按金额或数量分摊进库存成本，并生成应付（默认给本供应商，可选承运商）'}</span>
          <Button size="small" icon={<PlusOutlined />} onClick={() => setCharges((cs) => [...cs, { k: newIdemKey(), charge_type: 'freight', amount: '', allocate_by: 'amount', supplier_id: undefined }])}>添加费用</Button>
        </Space>
        {charges.length > 0 && (
          <Table<any> size="small" rowKey="k" pagination={false} dataSource={charges} columns={[
            { title: '类型', width: 110, render: (_, c) => <Select size="small" style={{ width: 100 }} value={c.charge_type} onChange={(v) => upc(c.k, { charge_type: v })}
              options={[{ value: 'freight', label: '运费' }, { value: 'handling', label: '装卸费' }, { value: 'other', label: '其他' }]} /> },
            { title: '金额', width: 130, render: (_, c) => <Input size="small" prefix="¥" value={c.amount} onChange={(e) => upc(c.k, { amount: e.target.value.trim() })} /> },
            { title: kind === 'sales' ? '承运商（供应商）' : '收款方（默认本供应商）', render: (_, c) => <EntitySelect kind="suppliers" size="small" allowClear style={{ width: 240 }} value={c.supplier_id} onChange={(id) => upc(c.k, { supplier_id: id })} /> },
            ...(kind === 'purchase' ? [{ title: '分摊方式', width: 130, render: (_: any, c: any) => <Select size="small" style={{ width: 110 }} value={c.allocate_by} onChange={(v) => upc(c.k, { allocate_by: v })}
              options={[{ value: 'amount', label: '按金额' }, { value: 'qty', label: '按数量' }]} /> }] : []),
            { title: '', width: 40, render: (_, c) => <Button type="text" size="small" danger icon={<DeleteOutlined />} onClick={() => setCharges((cs) => cs.filter((x) => x.k !== c.k))} /> },
          ]} />
        )}
      </div>
      {kind === 'sales' && can('sales:price') && <CustomerCharges value={custCharges} onChange={setCustCharges} />}
    </Modal>
  )
}

/** Return goods against a posted receipt (purchase return) or shipment (sales return). */
export function ReturnModal({ kind, doc, open, onClose }: { kind: Kind; doc: any; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const [rows, setRows] = useState<any[]>([])
  const [reason, setReason] = useState('')
  const [date, setDate] = useState(bizToday())
  const [saving, setSaving] = useState(false)
  const key = useRef(newIdemKey())
  useEffect(() => {
    if (!open || !doc) return
    key.current = newIdemKey()
    setReason('')
    setRows(doc.lines.map((l: any) => ({ ...l, returnable: sub(l.qty, l.returned_qty), input: '' })))
  }, [open])

  const submit = async () => {
    const lines = rows.filter((r) => r.input && cmp(r.input, 0) > 0)
    if (!lines.length) return message.error('请填写退货数量')
    if (lines.some((r) => !decOk(r.input) || cmp(r.input, r.returnable) > 0)) return message.error('退货数量无效或超过可退数量')
    setSaving(true)
    try {
      const url = kind === 'sales' ? `/sales-shipments/${doc.id}/returns` : `/purchase-receipts/${doc.id}/returns`
      const { data } = await http.post(url, { reason, biz_date: toApiDate(date), lines: lines.map((r) => ({ source_line_id: r.id, qty: r.input })) },
        { headers: { 'Idempotency-Key': key.current } })
      message.success(`退货成功：${data.doc_no}`)
      qc.invalidateQueries()
      onClose()
    } catch (e) { notifyError(e) } finally { setSaving(false) }
  }

  if (!doc) return null
  return (
    <Modal open={open} onCancel={onClose} onOk={submit} confirmLoading={saving} width={820} destroyOnHidden okButtonProps={{ danger: true }}
      title={`${kind === 'sales' ? '销售退货' : '采购退货'} · 原单 ${doc.doc_no}`} okText="确认退货">
      <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={kind === 'sales'
        ? '退货商品按原出库批次与成本退回原仓库，并冲减客户应收。'
        : '退货商品从原入库批次出库，并冲减供应商应付。'} />
      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={8}><DatePicker value={date} onChange={(d) => d && setDate(d)} style={{ width: '100%' }} /></Col>
        <Col span={16}><Input placeholder="退货原因（如：含量不达标、包装破损）" value={reason} onChange={(e) => setReason(e.target.value)} /></Col>
      </Row>
      <Table<any> size="small" rowKey="id" dataSource={rows} pagination={false}
        columns={[
          { title: '商品', render: (_, r) => <b>{r.product_name}</b> },
          { title: '批号', dataIndex: 'batch_no', render: (v) => v || <span className="muted">-</span> },
          { title: '原数量', render: (_, r) => <Qty v={r.qty} unit={r.unit} /> },
          { title: '已退', render: (_, r) => <Qty v={r.returned_qty} /> },
          { title: '可退', render: (_, r) => <Qty v={r.returnable} /> },
          { title: '本次退货', width: 140, render: (_, r) => (
            <Input size="small" value={r.input} disabled={cmp(r.returnable, 0) <= 0}
              status={r.input && (!decOk(r.input) || cmp(r.input, r.returnable) > 0) ? 'error' : undefined}
              onChange={(e) => setRows((rs) => rs.map((x) => (x.id === r.id ? { ...x, input: e.target.value.trim() } : x)))} />) },
        ]} />
    </Modal>
  )
}
