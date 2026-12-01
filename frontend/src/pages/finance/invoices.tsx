import { PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Col, DatePicker, Descriptions, Drawer, Form, Input, Modal, Row, Select, Space, Table, Tag, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { http, newIdemKey, notifyError } from '../../api/client'
import { EntitySelect } from '../../components/EntitySelect'
import { ListPage } from '../../components/ListPage'
import { Money, PageHeader } from '../../components/common'
import { useCan } from '../../store/auth'
import { add, cmp, div, fmt, mul, sub } from '../../utils/decimal'
import { bizToday, fmtDate, fmtDateTime, toApiDate } from '../../utils/date'
import { VoidButton } from './VoidButton'

type Dir = 'out' | 'in'
const D = {
  out: { title: '销项发票', sub: '开给客户的发票登记', party: '客户', partyKind: 'customers' as const, kind: 'AR' },
  in: { title: '进项发票', sub: '供应商开来的发票登记', party: '供应商', partyKind: 'suppliers' as const, kind: 'AP' },
}
export const INVOICE_TYPES = [
  { value: 'digital_special', label: '数电发票（专用）' }, { value: 'digital_normal', label: '数电发票（普通）' },
  { value: 'vat_special', label: '增值税专用发票' }, { value: 'vat_normal', label: '增值税普通发票' }, { value: 'other', label: '其他' },
]
const TAX_RATES = ['0.13', '0.09', '0.06', '0.03', '0.01', '0']

/** 价税分离, same rule as the backend: tax = round(total × rate / (1 + rate), 2) */
export const splitTax = (total: string, rate: string) => {
  const tax = div(mul(total, rate, 6), add('1', rate), 2)
  return { tax, amount: sub(total, tax) }
}

function InvoiceModal({ dir, open, onClose }: { dir: Dir; open: boolean; onClose: () => void }) {
  const K = D[dir]
  const qc = useQueryClient()
  const [form] = Form.useForm()
  const [alloc, setAlloc] = useState<Record<number, string>>({})
  const [saving, setSaving] = useState(false)
  const key = useRef(newIdemKey())
  const pid = Form.useWatch('party_id', form)
  const rate = Form.useWatch('tax_rate', form) ?? '0.13'
  const { data: items } = useQuery({
    queryKey: ['/finance/open-items', K.kind, pid, 'uninvoiced'], enabled: !!pid,
    queryFn: async () => (await http.get('/finance/open-items', { params: { kind: K.kind, party_id: pid, outstanding_only: false, uninvoiced_only: true, page_size: 200 } })).data,
  })
  useEffect(() => {
    if (!open) return
    key.current = newIdemKey(); form.resetFields(); setAlloc({})
    form.setFieldsValue({ invoice_date: bizToday(), invoice_type: 'digital_special', tax_rate: '0.13' })
  }, [open])
  useEffect(() => setAlloc({}), [pid])

  const filled = Object.entries(alloc).filter(([, v]) => v && cmp(v, 0) !== 0)
  const total = add(...filled.map(([, v]) => v))
  const valid = filled.every(([, v]) => /^-?\d+(\.\d{1,2})?$/.test(v))
  const { tax, amount } = splitTax(valid ? total : '0', rate)
  const mixed = filled.some(([, v]) => cmp(v, 0) > 0) && filled.some(([, v]) => cmp(v, 0) < 0)

  const submit = async () => {
    const v = await form.validateFields()
    if (!filled.length) return message.error('请选择要开票的单据并填写金额')
    if (!valid) return message.error('金额格式不正确（最多2位小数）')
    if (mixed) return message.error('蓝字发票与红字发票不能混开，请分别登记')
    setSaving(true)
    try {
      const { data } = await http.post('/finance/invoices', {
        ...v, direction: dir, invoice_date: toApiDate(v.invoice_date),
        lines: filled.map(([item_id, amt]) => ({ item_id: Number(item_id), amount: amt })),
      }, { headers: { 'Idempotency-Key': key.current } })
      message.success(`已登记发票 ${data.invoice_no}（${data.doc_no}）`)
      qc.invalidateQueries()
      onClose()
    } catch (e) { notifyError(e) } finally { setSaving(false) }
  }

  const rows = items?.items ?? []
  return (
    <Modal open={open} onCancel={onClose} onOk={submit} confirmLoading={saving} width={960} destroyOnHidden
      title={`登记${K.title}`} okText="确认登记">
      <Form form={form} layout="vertical">
        <Row gutter={12}>
          <Col span={8}><Form.Item name="party_id" label={K.party} rules={[{ required: true }]}><EntitySelect kind={K.partyKind} /></Form.Item></Col>
          <Col span={6}><Form.Item name="invoice_no" label="发票号码" rules={[{ required: true, whitespace: true, max: 40 }]}><Input placeholder="数电票20位号码" /></Form.Item></Col>
          <Col span={5}><Form.Item name="invoice_type" label="发票类型"><Select options={INVOICE_TYPES} /></Form.Item></Col>
          <Col span={5}><Form.Item name="invoice_date" label="开票日期" rules={[{ required: true }]}><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={5}><Form.Item name="tax_rate" label="税率"><Select options={TAX_RATES.map((r) => ({ value: r, label: `${Number(r) * 100}%` }))} /></Form.Item></Col>
          <Col span={19}><Form.Item name="remark" label="备注"><Input /></Form.Item></Col>
        </Row>
      </Form>
      {pid && (
        <Table<any> size="small" rowKey="id" pagination={false} dataSource={rows} scroll={{ y: 260 }}
          locale={{ emptyText: '该往来单位没有未开票的单据' }}
          title={() => (
            <Space>
              <span className="muted">选择本张发票覆盖的出入库/退货单据（退货单据开红字发票，金额为负）</span>
              <Button size="small" onClick={() => setAlloc(Object.fromEntries(rows.filter((i: any) => cmp(i.uninvoiced, 0) > 0).map((i: any) => [i.id, i.uninvoiced])))}>全部蓝字全额</Button>
              <Button size="small" onClick={() => setAlloc({})}>清空</Button>
            </Space>
          )}
          columns={[
            { title: '单据', dataIndex: 'doc_no', render: (v, i) => <span><span className="mono">{v}</span> {cmp(i.amount, 0) < 0 && <Tag color="red" variant="filled">退货</Tag>}</span> },
            { title: '类型', dataIndex: 'source_label' },
            { title: '订单', dataIndex: 'order_doc_no', render: (v) => <span className="mono">{v}</span> },
            { title: '日期', dataIndex: 'biz_date' },
            { title: '单据金额', dataIndex: 'amount', align: 'right', render: (v) => <Money v={v} color /> },
            { title: '已开票', dataIndex: 'invoiced_amount', align: 'right', render: (v) => <Money v={v} /> },
            { title: '未开票', dataIndex: 'uninvoiced', align: 'right', render: (v) => <Money v={v} strong color /> },
            { title: '本次开票', width: 160, render: (_, i) => (
              <Space.Compact>
                <Input size="small" value={alloc[i.id]} onChange={(e) => setAlloc((a) => ({ ...a, [i.id]: e.target.value.trim() }))} />
                <Button size="small" onClick={() => setAlloc((a) => ({ ...a, [i.id]: i.uninvoiced }))}>全额</Button>
              </Space.Compact>) },
          ]} />
      )}
      {mixed && <Alert type="error" showIcon style={{ marginTop: 8 }} title="蓝字发票与红字发票不能混开" />}
      <div className="invoice-total">
        <span>不含税金额 <Money v={amount} /></span>
        <span>税额 <Money v={tax} /></span>
        <span>价税合计 <b className="num total-amt">¥{fmt(valid ? total : '0')}</b></span>
      </div>
    </Modal>
  )
}

export function Invoices({ dir }: { dir: Dir }) {
  const K = D[dir]
  const can = useCan()
  const [open, setOpen] = useState(false)
  const [detail, setDetail] = useState<any>(null)
  const [range, setRange] = useState<any>(null)
  const [showVoided, setShowVoided] = useState(true)
  const params = { direction: dir, include_voided: showVoided, date_from: toApiDate(range?.[0]), date_to: toApiDate(range?.[1]) }
  const { data: sums } = useQuery({ queryKey: ['/finance/invoices', 'sums', dir], queryFn: async () => (await http.get('/finance/invoices', { params: { direction: dir, page_size: 1 } })).data })
  const { data: d } = useQuery({ queryKey: ['/finance/invoices', detail?.id], enabled: !!detail, queryFn: async () => (await http.get(`/finance/invoices/${detail.id}`)).data })
  return (
    <>
      <PageHeader title={K.title} sub={<span className="muted small">{K.sub}。仅作业务登记与核对，不替代税务开票系统。</span>}
        extra={sums && <Space size={16}><span>有效发票价税合计 <Money v={sums.sum_total} strong /></span><span>税额 <Money v={sums.sum_tax} /></span></Space>} />
      <ListPage key={dir} tableKey={`inv-${dir}`} url="/finance/invoices" params={params} searchPlaceholder={`发票号码 / 登记号 / ${K.party}`}
        onRowClick={setDetail}
        filters={<Space>
          <DatePicker.RangePicker value={range} onChange={setRange} style={{ width: 240 }} />
          <Select style={{ width: 130 }} value={showVoided} onChange={setShowVoided} options={[{ value: true, label: '含已作废' }, { value: false, label: '仅有效' }]} />
        </Space>}
        toolbar={can('finance:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>登记发票</Button>}
        columns={[
          { title: '发票号码', dataIndex: 'invoice_no', key: 'invoice_no', render: (v, r) => <span className={`mono ${r.voided ? 'voided' : ''}`}>{v}</span> },
          { title: '类型', dataIndex: 'type_label', key: 'type' },
          { title: '开票日期', dataIndex: 'invoice_date', key: 'invoice_date' },
          { title: K.party, dataIndex: 'party_name', key: 'party_name' },
          { title: '不含税金额', dataIndex: 'amount', key: 'amount', align: 'right', render: (v) => <Money v={v} color /> },
          { title: '税率', dataIndex: 'tax_rate', key: 'tax_rate', render: (v) => `${(Number(v) * 100).toFixed(0)}%` },
          { title: '税额', dataIndex: 'tax_amount', key: 'tax_amount', align: 'right', render: (v) => <Money v={v} color /> },
          { title: '价税合计', dataIndex: 'total_amount', key: 'total_amount', align: 'right', render: (v, r) => <span className={r.voided ? 'voided' : ''}><Money v={v} strong color /></span> },
          { title: '状态', key: 'status', render: (_, r) => r.voided ? <Tag>已作废</Tag> : cmp(r.total_amount, 0) < 0 ? <Tag color="red">红字</Tag> : <Tag color="blue">有效</Tag> },
          { title: '登记号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <span className="mono muted">{v}</span> },
        ]} />
      <InvoiceModal dir={dir} open={open} onClose={() => setOpen(false)} />
      <Drawer open={!!detail} onClose={() => setDetail(null)} size={760} title={d && `发票 ${d.invoice_no}`}
        extra={d && !d.voided && <VoidButton url={`/finance/invoices/${d.id}/void`} label="作废发票登记" />}>
        {d && (<>
          {d.voided && <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={`已作废：${d.void_reason}`} description={`${d.voided_by_name ?? ''} · ${fmtDateTime(d.voided_at)}`} />}
          <Descriptions size="small" column={2} bordered>
            <Descriptions.Item label={K.party}>{d.party_name}</Descriptions.Item><Descriptions.Item label="发票类型">{d.type_label}</Descriptions.Item>
            <Descriptions.Item label="发票号码"><span className="mono">{d.invoice_no}</span></Descriptions.Item><Descriptions.Item label="开票日期">{fmtDate(d.invoice_date)}</Descriptions.Item>
            <Descriptions.Item label="不含税金额"><Money v={d.amount} /></Descriptions.Item><Descriptions.Item label={`税额（${(Number(d.tax_rate) * 100).toFixed(0)}%）`}><Money v={d.tax_amount} /></Descriptions.Item>
            <Descriptions.Item label="价税合计"><Money v={d.total_amount} strong /></Descriptions.Item><Descriptions.Item label="登记">{d.created_by_name} · {fmtDateTime(d.created_at)}</Descriptions.Item>
            {d.remark && <Descriptions.Item label="备注" span={2}>{d.remark}</Descriptions.Item>}
          </Descriptions>
          <Table<any> size="small" rowKey="id" pagination={false} dataSource={d.lines} style={{ marginTop: 12 }} columns={[
            { title: '单据', dataIndex: 'item_doc_no', render: (v) => <span className="mono">{v}</span> }, { title: '类型', dataIndex: 'source_label' },
            { title: '订单', dataIndex: 'order_doc_no', render: (v) => <span className="mono">{v}</span> }, { title: '单据日期', dataIndex: 'item_date' },
            { title: '单据金额', dataIndex: 'item_amount', align: 'right', render: (v) => <Money v={v} /> },
            { title: '本票金额', dataIndex: 'amount', align: 'right', render: (v) => <Money v={v} strong /> },
          ]} />
        </>)}
      </Drawer>
    </>
  )
}
