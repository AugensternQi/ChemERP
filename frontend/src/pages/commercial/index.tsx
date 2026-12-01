import { PlusOutlined } from '@ant-design/icons'
import { Button, Card, Col, DatePicker, Descriptions, Drawer, Form, Input, InputNumber, Modal, Row, Segmented, Select, Space, Table, Tag, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { http, newIdemKey, notifyError } from '../../api/client'
import { Attachments } from '../../components/Attachments'
import { EntitySelect } from '../../components/EntitySelect'
import { blankLine, type DocLine, LineEditor, linesFrom, linesPayload } from '../../components/LineEditor'
import { ListPage } from '../../components/ListPage'
import { Money, PageHeader, Qty } from '../../components/common'
import { useCan } from '../../store/auth'
import { dayjs, fmtDate, toApiDate } from '../../utils/date'

type S = Record<string, [string, string]>
export const INQ_STATUS: S = { open: ['待报价', 'blue'], quoted: ['已报价', 'cyan'], won: ['成交', 'green'], lost: ['丢单', 'red'], closed: ['已关闭', 'default'] }
export const QUO_STATUS: S = { draft: ['草稿', 'default'], sent: ['已发送', 'blue'], accepted: ['客户接受', 'cyan'], rejected: ['客户拒绝', 'red'], cancelled: ['已作废', 'default'], converted: ['已转订单', 'green'], expired: ['已过期', 'orange'] }
export const SQ_STATUS: S = { valid: ['有效', 'green'], expired: ['已过期', 'orange'], void: ['已作废', 'default'], converted: ['已转采购', 'blue'] }
export const CTR_STATUS: S = { draft: ['草稿', 'default'], active: ['生效中', 'green'], completed: ['已完成', 'blue'], terminated: ['已终止', 'red'] }
const ST = ({ map, v }: { map: S; v: string }) => <Tag color={map[v]?.[1]}>{map[v]?.[0] ?? v}</Tag>

function useIdParam(): [number | null, (id: number | null) => void] {
  const [sp, setSp] = useSearchParams()
  const id = sp.get('id') ? Number(sp.get('id')) : null
  return [id, (v) => { const n = new URLSearchParams(sp); if (v) n.set('id', String(v)); else n.delete('id'); setSp(n, { replace: true }) }]
}

function LinesView({ lines, price = true, lead = false }: { lines: any[]; price?: boolean; lead?: boolean }) {
  return <Table<any> size="small" rowKey="id" dataSource={lines} pagination={false} columns={[
    { title: '#', dataIndex: 'line_no', width: 40 },
    { title: '商品', render: (_, l) => <div><b>{l.product_name}</b><div className="muted small">{l.product_code} {l.cas_no && `CAS ${l.cas_no}`} {l.spec}</div></div> },
    { title: '数量', render: (_, l) => <Qty v={l.qty} unit={l.unit} /> },
    ...(price ? [{ title: '含税单价', render: (_: any, l: any) => l.unit_price === undefined ? '-' : <span className="num">¥{Number(l.unit_price)}/{l.unit}</span> },
      { title: '金额', dataIndex: 'amount', align: 'right' as const, render: (v: string) => <Money v={v} /> }] : []),
    ...(lead ? [{ title: '交期', dataIndex: 'lead_days', render: (v: number) => (v != null ? `${v} 天` : '-') }] : []),
    { title: '备注', dataIndex: 'remark' },
  ]} />
}

/** Generic editor drawer for inquiry / quotation / supplier quote / contract headers + lines. */
function Editor({ open, onClose, title, url, src, fields, toBody, linesOpt, onSaved }: {
  open: boolean; onClose: () => void; title: string; url: string; src?: any; fields: React.ReactNode
  toBody: (v: any) => any; linesOpt?: { showPrice?: boolean; withLead?: boolean; optional?: boolean; priceLabel?: string }; onSaved: (d: any) => void
}) {
  const [form] = Form.useForm()
  const [lines, setLines] = useState<DocLine[]>([blankLine()])
  const [busy, setBusy] = useState(false)
  const key = useRef(newIdemKey())
  useEffect(() => {
    if (!open) return
    key.current = newIdemKey()
    form.resetFields()
    if (src) {
      const v: any = { ...src }
      for (const k of Object.keys(v)) if (/_date$|valid_until/.test(k) && v[k]) v[k] = dayjs(v[k])
      form.setFieldsValue(v)
      setLines(src.lines?.length ? linesFrom(src.lines) : [blankLine()])
    } else setLines([blankLine()])
  }, [open])
  const save = async () => {
    const v = await form.validateFields()
    for (const k of Object.keys(v)) if (v[k] && dayjs.isDayjs(v[k])) v[k] = toApiDate(v[k])
    let ls: any = linesPayload(lines, linesOpt?.withLead)
    if (typeof ls === 'string') {
      if (linesOpt?.optional && !lines.some((l) => l.product_id)) ls = []
      else return message.error(ls)
    }
    setBusy(true)
    try {
      const body = { ...toBody(v), lines: ls }
      const { data } = src?.id ? await http.put(`${url}/${src.id}`, body) : await http.post(url, body, { headers: { 'Idempotency-Key': key.current } })
      message.success(src?.id ? '已保存' : `已创建 ${data.doc_no}`)
      onSaved(data)
    } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  return (
    <Drawer open={open} onClose={onClose} size={1080} title={title} destroyOnHidden
      extra={<Space><Button onClick={onClose}>取消</Button><Button type="primary" loading={busy} onClick={save}>保存</Button></Space>}>
      <Form form={form} layout="vertical"><Row gutter={12}>{fields}</Row></Form>
      <LineEditor value={lines} onChange={setLines} showPrice={linesOpt?.showPrice ?? true} withLead={linesOpt?.withLead} priceLabel={linesOpt?.priceLabel} />
    </Drawer>
  )
}

const C = (span: number, node: React.ReactNode) => <Col xs={24} md={span}>{node}</Col>

// ===================================================================== inquiries
export function Inquiries() {
  const can = useCan()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [id, setId] = useIdParam()
  const [edit, setEdit] = useState<any>(null)
  const [status, setStatus] = useState('')
  const { data: d } = useQuery({ queryKey: ['/inquiries', id], enabled: !!id, queryFn: async () => (await http.get(`/inquiries/${id}`)).data })
  const act = async (a: string, reason?: string) => { try { await http.post(`/inquiries/${id}/${a}`, { reason }); qc.invalidateQueries() } catch (e) { notifyError(e) } }
  const lost = () => { let r = ''; Modal.confirm({ title: '标记丢单', content: <Input placeholder="丢单原因（价格/交期/质量…）" onChange={(e) => { r = e.target.value }} />, onOk: () => act('lost', r) }) }
  return (
    <>
      <PageHeader title="客户询价" sub={<span className="muted small">记录客户询盘 → 报价 → 成交/丢单，统计转化率</span>} />
      <ListPage tableKey="inquiries" url="/inquiries" searchPlaceholder="单号 / 客户" params={{ status: status || undefined }} onRowClick={(r: any) => setId(r.id)}
        filters={<Segmented value={status} onChange={(v) => setStatus(v as string)} options={[{ value: '', label: '全部' }, ...Object.entries(INQ_STATUS).map(([value, [label]]) => ({ value, label }))]} />}
        toolbar={can('sales:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit({})}>新建询价</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '日期', dataIndex: 'inquiry_date', key: 'inquiry_date' },
          { title: '客户', dataIndex: 'customer_name', key: 'c', render: (v, r: any) => <Space>{v}{!r.customer_id && <Tag>潜在客户</Tag>}</Space> },
          { title: '联系人', dataIndex: 'contact', key: 'contact' },
          { title: '来源', dataIndex: 'source', key: 'source' },
          { title: '需求日期', dataIndex: 'required_date', key: 'rd' },
          { title: '业务员', dataIndex: 'salesperson_name', key: 'sp' },
          { title: '状态', dataIndex: 'status', key: 'status', render: (v) => <ST map={INQ_STATUS} v={v} /> },
        ]} />
      <Drawer open={!!id && !!d} onClose={() => setId(null)} size={900} title={d && <Space>询价单 <span className="mono">{d.doc_no}</span><ST map={INQ_STATUS} v={d.status} /></Space>}
        extra={d && can('sales:write') && <Space>
          {d.status === 'open' && <Button onClick={() => setEdit(d)}>编辑</Button>}
          {['open', 'quoted'].includes(d.status) && <Button type="primary" onClick={() => nav(`/sales/quotations?new=1&inquiry=${d.id}`)}>生成报价</Button>}
          {['open', 'quoted'].includes(d.status) && <Button danger onClick={lost}>丢单</Button>}
          {['open', 'quoted'].includes(d.status) && <Button onClick={() => act('close')}>关闭</Button>}
          {['lost', 'closed'].includes(d.status) && <Button onClick={() => act('reopen')}>重新打开</Button>}
        </Space>}>
        {d && <>
          <Descriptions size="small" column={2}>
            <Descriptions.Item label="客户">{d.customer_name}</Descriptions.Item><Descriptions.Item label="联系人">{d.contact ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="询价日期">{fmtDate(d.inquiry_date)}</Descriptions.Item><Descriptions.Item label="需求日期">{fmtDate(d.required_date)}</Descriptions.Item>
            <Descriptions.Item label="来源">{d.source ?? '-'}</Descriptions.Item><Descriptions.Item label="业务员">{d.salesperson_name}</Descriptions.Item>
            {d.lost_reason && <Descriptions.Item label="丢单原因" span={2}>{d.lost_reason}</Descriptions.Item>}
            {d.remark && <Descriptions.Item label="备注" span={2}>{d.remark}</Descriptions.Item>}
          </Descriptions>
          <LinesView lines={d.lines} />
          <Card size="small" title="报价记录" style={{ marginTop: 12 }}>
            {d.quotations.length ? d.quotations.map((q: any) => <div key={q.id}><a className="mono" onClick={() => nav(`/sales/quotations?id=${q.id}`)}>{q.doc_no}</a> <Money v={q.total_amount} /> <ST map={QUO_STATUS} v={q.effective_status} /></div>) : <span className="muted">尚未报价</span>}
          </Card>
          <Card size="small" style={{ marginTop: 12 }}><Attachments entityType="inquiry" entityId={d.id} canWrite={can('sales:write')} /></Card>
        </>}
      </Drawer>
      <Editor open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? `编辑询价 ${edit.doc_no}` : '新建询价'} url="/inquiries" src={edit?.id ? edit : undefined}
        linesOpt={{ priceLabel: '目标价' }} onSaved={(x) => { setEdit(null); qc.invalidateQueries(); setId(x.id) }}
        toBody={(v) => v}
        fields={<>
          {C(8, <Form.Item name="customer_id" label="客户（老客户）"><EntitySelect kind="customers" allowClear initialItem={edit?.customer_id ? { id: edit.customer_id, name: edit.customer_name } : undefined} /></Form.Item>)}
          {C(8, <Form.Item name="prospect_name" label="潜在客户名称（新客户）"><Input /></Form.Item>)}
          {C(8, <Form.Item name="contact" label="联系人/电话"><Input /></Form.Item>)}
          {C(6, <Form.Item name="inquiry_date" label="询价日期"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(6, <Form.Item name="required_date" label="需求日期"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(6, <Form.Item name="source" label="来源"><Select allowClear options={['电话', '微信', '邮件', '展会', '老客户转介绍', '网站'].map((x) => ({ value: x, label: x }))} /></Form.Item>)}
          {C(6, <Form.Item name="remark" label="备注"><Input /></Form.Item>)}
        </>} />
    </>
  )
}

// ===================================================================== sales quotations
export function Quotations() {
  const can = useCan()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [sp] = useSearchParams()
  const [id, setId] = useIdParam()
  const [edit, setEdit] = useState<any>(null)
  const [status, setStatus] = useState('')
  const { data: d } = useQuery({ queryKey: ['/quotations', id], enabled: !!id, queryFn: async () => (await http.get(`/quotations/${id}`)).data })
  useEffect(() => {
    const inq = sp.get('inquiry')
    if (sp.get('new') && inq) http.get(`/inquiries/${inq}`).then((r) => setEdit({ inquiry_id: r.data.id, customer_id: r.data.customer_id, customer_name: r.data.customer_name, lines: r.data.lines }))
  }, [])
  const act = async (a: string, reason?: string) => { try { await http.post(`/quotations/${id}/${a}`, { reason }); message.success('已更新'); qc.invalidateQueries() } catch (e) { notifyError(e) } }
  const convert = () => Modal.confirm({ title: '转为销售订单？', content: '将按报价明细生成草稿销售订单，报价标记为“已转订单”。', onOk: async () => {
    try { const { data } = await http.post(`/quotations/${id}/convert`, {}, { headers: { 'Idempotency-Key': newIdemKey() } }); message.success(`已生成 ${data.doc_no}`); qc.invalidateQueries(); nav(`/sales/orders/${data.id}`) } catch (e) { notifyError(e) }
  } })
  const es = d?.effective_status
  return (
    <>
      <PageHeader title="销售报价" sub={<span className="muted small">报价有效期到期后自动标记为“已过期”，不能再转订单；可修改有效期后重新报价</span>} />
      <ListPage tableKey="quotations" url="/quotations" searchPlaceholder="单号 / 客户" params={{ status: status || undefined }} onRowClick={(r: any) => setId(r.id)}
        filters={<Segmented value={status} onChange={(v) => setStatus(v as string)} options={[{ value: '', label: '全部' }, { value: 'draft,sent', label: '有效' }, { value: 'expired', label: '已过期' }, { value: 'converted', label: '已转订单' }, { value: 'rejected,cancelled', label: '拒绝/作废' }]} />}
        toolbar={can('sales:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit({})}>新建报价</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '报价日期', dataIndex: 'quote_date', key: 'quote_date' },
          { title: '客户', dataIndex: 'customer_name', key: 'c' },
          { title: '金额', dataIndex: 'total_amount', key: 'total_amount', align: 'right', render: (v) => <Money v={v} /> },
          { title: '有效期至', dataIndex: 'valid_until', key: 'valid_until', render: (v, r: any) => <Space>{v}{['draft', 'sent'].includes(r.status) && r.days_left >= 0 && r.days_left <= 3 && <Tag color="orange">{r.days_left}天后到期</Tag>}</Space> },
          { title: '业务员', dataIndex: 'salesperson_name', key: 'sp' },
          { title: '状态', dataIndex: 'effective_status', key: 'status', render: (v) => <ST map={QUO_STATUS} v={v} /> },
        ]} />
      <Drawer open={!!id && !!d} onClose={() => setId(null)} size={980} title={d && <Space>报价单 <span className="mono">{d.doc_no}</span><ST map={QUO_STATUS} v={es} /></Space>}
        extra={d && <Space>
          <Button onClick={() => window.open(`/print/quotation/${d.id}`, '_blank')}>打印/PDF</Button>
          {can('sales:write') && ['draft', 'sent'].includes(d.status) && <Button onClick={() => setEdit(d)}>编辑</Button>}
          {can('sales:write') && d.status === 'draft' && es !== 'expired' && <Button onClick={() => act('send')}>标记已发送</Button>}
          {can('sales:write') && d.status === 'sent' && es !== 'expired' && <Button onClick={() => act('accept')}>客户接受</Button>}
          {can('sales:write') && ['draft', 'sent'].includes(d.status) && <Button danger onClick={() => act('reject', '客户拒绝')}>客户拒绝</Button>}
          {can('sales:write') && ['draft', 'sent', 'accepted'].includes(d.status) && es !== 'expired' && <Button type="primary" onClick={convert}>转销售订单</Button>}
        </Space>}>
        {d && <>
          <Descriptions size="small" column={3}>
            <Descriptions.Item label="客户">{d.customer_name}</Descriptions.Item>
            <Descriptions.Item label="报价日期">{fmtDate(d.quote_date)}</Descriptions.Item>
            <Descriptions.Item label="有效期至">{fmtDate(d.valid_until)}</Descriptions.Item>
            <Descriptions.Item label="业务员">{d.salesperson_name}</Descriptions.Item>
            <Descriptions.Item label="交货条款">{d.delivery_terms ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="付款条款">{d.payment_terms ?? '-'}</Descriptions.Item>
            {d.inquiry_doc_no && <Descriptions.Item label="来源询价"><a onClick={() => nav(`/sales/inquiries?id=${d.inquiry_id}`)}>{d.inquiry_doc_no}</a></Descriptions.Item>}
            {d.sales_order_doc_no && <Descriptions.Item label="销售订单"><a onClick={() => nav(`/sales/orders/${d.sales_order_id}`)}>{d.sales_order_doc_no}</a></Descriptions.Item>}
            <Descriptions.Item label="合计"><Money v={d.total_amount} strong /></Descriptions.Item>
          </Descriptions>
          <LinesView lines={d.lines} />
          <Card size="small" style={{ marginTop: 12 }}><Attachments entityType="quotation" entityId={d.id} canWrite={can('sales:write')} /></Card>
        </>}
      </Drawer>
      <Editor open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? `编辑报价 ${edit.doc_no}` : '新建报价'} url="/quotations" src={edit && (edit.id || edit.lines) ? edit : undefined}
        onSaved={(x) => { setEdit(null); qc.invalidateQueries(); setId(x.id) }} toBody={(v) => ({ ...v, inquiry_id: edit?.inquiry_id })}
        fields={<>
          {C(8, <Form.Item name="customer_id" label="客户" rules={[{ required: true }]}><EntitySelect kind="customers" initialItem={edit?.customer_id ? { id: edit.customer_id, name: edit.customer_name } : undefined} /></Form.Item>)}
          {C(5, <Form.Item name="quote_date" label="报价日期"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(5, <Form.Item name="valid_until" label="有效期至" extra="留空按系统默认天数"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(6, <Form.Item name="remark" label="备注"><Input /></Form.Item>)}
          {C(12, <Form.Item name="delivery_terms" label="交货条款"><Input placeholder="如：送货上门，含运费" /></Form.Item>)}
          {C(12, <Form.Item name="payment_terms" label="付款条款"><Input placeholder="如：月结30天，承兑" /></Form.Item>)}
        </>} />
    </>
  )
}

// ===================================================================== supplier quotations
export function SupplierQuotes() {
  const can = useCan()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [id, setId] = useIdParam()
  const [edit, setEdit] = useState<any>(null)
  const [status, setStatus] = useState('valid')
  const [pid, setPid] = useState<number>()
  const { data: d } = useQuery({ queryKey: ['/supplier-quotes', id], enabled: !!id, queryFn: async () => (await http.get(`/supplier-quotes/${id}`)).data })
  const convert = () => Modal.confirm({ title: '生成采购订单？', onOk: async () => {
    try { const { data } = await http.post(`/supplier-quotes/${id}/convert`, {}, { headers: { 'Idempotency-Key': newIdemKey() } }); qc.invalidateQueries(); nav(`/purchase/orders/${data.id}`) } catch (e) { notifyError(e) }
  } })
  return (
    <>
      <PageHeader title="供应商报价" sub={<span className="muted small">登记各供应商报价，用于比价（经营分析 → 供应商比价）并一键转采购订单</span>} />
      <ListPage tableKey="supplier-quotes" url="/supplier-quotes" searchPlaceholder="单号 / 供应商" params={{ status: status || undefined, product_id: pid }} onRowClick={(r: any) => setId(r.id)}
        filters={<Space><Segmented value={status} onChange={(v) => setStatus(v as string)} options={[{ value: 'valid', label: '有效' }, { value: 'expired', label: '已过期' }, { value: 'converted', label: '已转采购' }, { value: '', label: '全部' }]} />
          <EntitySelect kind="products" allowClear placeholder="按商品筛选" style={{ width: 220 }} value={pid} onChange={(x) => setPid(x)} /></Space>}
        toolbar={can('purchase:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit({})}>登记报价</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '供应商', dataIndex: 'supplier_name', key: 's' },
          { title: '报价日期', dataIndex: 'quote_date', key: 'quote_date' },
          { title: '有效期至', dataIndex: 'valid_until', key: 'valid_until' },
          { title: '商品与价格', key: 'lines', render: (_, r: any) => r.lines.map((l: any) => <Tag key={l.id}>{l.product_name} ¥{Number(l.unit_price)}/{l.unit}{l.lead_days != null ? ` · ${l.lead_days}天` : ''}</Tag>) },
          { title: '状态', dataIndex: 'effective_status', key: 'st', render: (v) => <ST map={SQ_STATUS} v={v} /> },
        ]} />
      <Drawer open={!!id && !!d} onClose={() => setId(null)} size={900} title={d && <Space>供应商报价 <span className="mono">{d.doc_no}</span><ST map={SQ_STATUS} v={d.effective_status} /></Space>}
        extra={d && can('purchase:write') && d.status === 'valid' && <Space>
          <Button onClick={() => setEdit(d)}>编辑</Button>
          <Button danger onClick={async () => { await http.post(`/supplier-quotes/${d.id}/void`, {}); qc.invalidateQueries() }}>作废</Button>
          {d.effective_status === 'valid' && <Button type="primary" onClick={convert}>转采购订单</Button>}</Space>}>
        {d && <>
          <Descriptions size="small" column={3}>
            <Descriptions.Item label="供应商">{d.supplier_name}</Descriptions.Item>
            <Descriptions.Item label="报价日期">{fmtDate(d.quote_date)}</Descriptions.Item>
            <Descriptions.Item label="有效期至">{fmtDate(d.valid_until)}</Descriptions.Item>
            <Descriptions.Item label="供应商单号">{d.supplier_ref ?? '-'}</Descriptions.Item>
            {d.purchase_order_doc_no && <Descriptions.Item label="采购订单"><a onClick={() => nav(`/purchase/orders/${d.purchase_order_id}`)}>{d.purchase_order_doc_no}</a></Descriptions.Item>}
          </Descriptions>
          <LinesView lines={d.lines} lead />
          <Card size="small" style={{ marginTop: 12 }}><Attachments entityType="supplier_quote" entityId={d.id} canWrite={can('purchase:write')} /></Card>
        </>}
      </Drawer>
      <Editor open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? `编辑 ${edit.doc_no}` : '登记供应商报价'} url="/supplier-quotes" src={edit?.id ? edit : undefined}
        linesOpt={{ withLead: true }} onSaved={(x) => { setEdit(null); qc.invalidateQueries(); setId(x.id) }} toBody={(v) => v}
        fields={<>
          {C(8, <Form.Item name="supplier_id" label="供应商" rules={[{ required: true }]}><EntitySelect kind="suppliers" initialItem={edit?.supplier_id ? { id: edit.supplier_id, name: edit.supplier_name } : undefined} /></Form.Item>)}
          {C(5, <Form.Item name="quote_date" label="报价日期"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(5, <Form.Item name="valid_until" label="有效期至"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(6, <Form.Item name="supplier_ref" label="供应商报价单号"><Input /></Form.Item>)}
          {C(24, <Form.Item name="remark" label="备注"><Input /></Form.Item>)}
        </>} />
    </>
  )
}

// ===================================================================== contracts
export function Contracts({ kind }: { kind: 'sales' | 'purchase' }) {
  const can = useCan()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [id, setId] = useIdParam()
  const [edit, setEdit] = useState<any>(null)
  const [status, setStatus] = useState('')
  const isS = kind === 'sales'
  const write = can(isS ? 'sales:write' : 'purchase:write')
  const approve = can(isS ? 'sales:approve' : 'purchase:approve')
  const { data: d } = useQuery({ queryKey: ['/contracts', id], enabled: !!id, queryFn: async () => (await http.get(`/contracts/${id}`)).data })
  const act = async (a: string, reason?: string) => { try { await http.post(`/contracts/${id}/${a}`, { reason }); message.success('已更新'); qc.invalidateQueries() } catch (e) { notifyError(e) } }
  const terminate = () => { let r = ''; Modal.confirm({ title: '终止合同', content: <Input placeholder="终止原因（必填）" onChange={(e) => { r = e.target.value }} />, onOk: () => act('terminate', r) }) }
  const toOrder = () => Modal.confirm({ title: `按合同明细生成${isS ? '销售' : '采购'}订单（草稿）？`, onOk: async () => {
    try { const { data } = await http.post(`/contracts/${id}/orders`, {}, { headers: { 'Idempotency-Key': newIdemKey() } }); qc.invalidateQueries(); nav(`/${isS ? 'sales' : 'purchase'}/orders/${data.id}`) } catch (e) { notifyError(e) }
  } })
  return (
    <>
      <PageHeader title={isS ? '销售合同' : '采购合同'} sub={<span className="muted small">合同生效后订单才能引用；执行金额按已审核订单汇总；扫描件作为附件保存</span>} />
      <ListPage tableKey={`contracts-${kind}`} url="/contracts" searchPlaceholder="合同号 / 标题 / 往来单位" params={{ kind, status: status || undefined }} onRowClick={(r: any) => setId(r.id)}
        filters={<Segmented value={status} onChange={(v) => setStatus(v as string)} options={[{ value: '', label: '全部' }, ...Object.entries(CTR_STATUS).map(([value, [label]]) => ({ value, label }))]} />}
        toolbar={write && <Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit({})}>新建合同</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '合同编号', dataIndex: 'contract_no', key: 'contract_no' },
          { title: '标题', dataIndex: 'title', key: 'title' },
          { title: isS ? '客户' : '供应商', dataIndex: 'party_name', key: 'p' },
          { title: '期限', key: 'term', render: (_, r: any) => <Space>{r.start_date ?? '-'} ~ {r.end_date ?? '-'}{r.status === 'active' && r.days_to_end != null && r.days_to_end <= 30 && <Tag color={r.days_to_end < 0 ? 'red' : 'orange'}>{r.days_to_end < 0 ? '已到期' : `${r.days_to_end}天到期`}</Tag>}</Space> },
          { title: '合同金额', dataIndex: 'total_amount', key: 'total_amount', align: 'right', render: (v) => (Number(v) ? <Money v={v} /> : <span className="muted">框架合同</span>) },
          { title: '已下单', dataIndex: 'ordered_amount', key: 'ordered_amount', align: 'right', render: (v) => <Money v={v} /> },
          { title: '状态', dataIndex: 'status', key: 'status', render: (v) => <ST map={CTR_STATUS} v={v} /> },
        ]} />
      <Drawer open={!!id && !!d} onClose={() => setId(null)} size={980} title={d && <Space>{d.title} <span className="mono muted">{d.doc_no}</span><ST map={CTR_STATUS} v={d.status} /></Space>}
        extra={d && <Space>
          {write && d.status === 'draft' && <Button onClick={() => setEdit({ ...d })}>编辑</Button>}
          {approve && d.status === 'draft' && <Button type="primary" onClick={() => act('activate')}>生效</Button>}
          {write && d.status === 'active' && d.lines.length > 0 && <Button type="primary" onClick={toOrder}>生成订单</Button>}
          {write && d.status === 'active' && <Button onClick={() => act('complete')}>执行完毕</Button>}
          {approve && ['draft', 'active'].includes(d.status) && <Button danger onClick={terminate}>终止</Button>}
        </Space>}>
        {d && <>
          <Descriptions size="small" column={3}>
            <Descriptions.Item label={isS ? '客户' : '供应商'}>{d.party_name}</Descriptions.Item>
            <Descriptions.Item label="合同编号">{d.contract_no ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="签订日期">{fmtDate(d.sign_date)}</Descriptions.Item>
            <Descriptions.Item label="期限">{fmtDate(d.start_date)} ~ {fmtDate(d.end_date)}</Descriptions.Item>
            <Descriptions.Item label="合同金额">{Number(d.total_amount) ? <Money v={d.total_amount} /> : '框架合同'}</Descriptions.Item>
            <Descriptions.Item label="已下单"><Money v={d.ordered_amount} />（{d.order_count} 单）{d.remaining_amount && <span className="muted"> 余 ¥{d.remaining_amount}</span>}</Descriptions.Item>
            <Descriptions.Item label="付款条款" span={3}>{d.payment_terms ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="交货条款" span={3}>{d.delivery_terms ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="质量条款" span={3}>{d.quality_terms ?? '-'}</Descriptions.Item>
          </Descriptions>
          {d.lines.length > 0 && <LinesView lines={d.lines} />}
          <Card size="small" title="执行订单" style={{ marginTop: 12 }}>
            {d.orders.length ? d.orders.map((o: any) => <Tag key={o.id} style={{ cursor: 'pointer' }} onClick={() => nav(`/${isS ? 'sales' : 'purchase'}/orders/${o.id}`)}>{o.doc_no} ¥{o.total_amount} · {o.status}</Tag>) : <span className="muted">暂无</span>}
          </Card>
          <Card size="small" style={{ marginTop: 12 }}><Attachments entityType="contract" entityId={d.id} category="contract_scan" canWrite={write} title="合同扫描件/附件" /></Card>
        </>}
      </Drawer>
      <Editor open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? `编辑合同 ${edit.doc_no}` : `新建${isS ? '销售' : '采购'}合同`} url="/contracts" src={edit?.id ? edit : undefined}
        linesOpt={{ optional: true }} onSaved={(x) => { setEdit(null); qc.invalidateQueries(); setId(x.id) }}
        toBody={(v) => ({ ...v, kind, total_amount: v.total_amount == null || v.total_amount === '' ? null : String(v.total_amount) })}
        fields={<>
          {C(8, <Form.Item name="party_id" label={isS ? '客户' : '供应商'} rules={[{ required: true }]}><EntitySelect kind={isS ? 'customers' : 'suppliers'} initialItem={edit?.party_id ? { id: edit.party_id, name: edit.party_name } : undefined} /></Form.Item>)}
          {C(10, <Form.Item name="title" label="合同标题" rules={[{ required: true }]}><Input placeholder="如：2027年度冰醋酸供货合同" /></Form.Item>)}
          {C(6, <Form.Item name="contract_no" label="合同编号"><Input /></Form.Item>)}
          {C(6, <Form.Item name="sign_date" label="签订日期"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(6, <Form.Item name="start_date" label="开始日期"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(6, <Form.Item name="end_date" label="结束日期"><DatePicker style={{ width: '100%' }} /></Form.Item>)}
          {C(6, <Form.Item name="total_amount" label="合同金额" extra="留空=按明细合计；0=框架合同"><InputNumber min={0} precision={2} style={{ width: '100%' }} /></Form.Item>)}
          {C(8, <Form.Item name="payment_terms" label="付款条款"><Input /></Form.Item>)}
          {C(8, <Form.Item name="delivery_terms" label="交货条款"><Input /></Form.Item>)}
          {C(8, <Form.Item name="quality_terms" label="质量条款"><Input placeholder="如：随货附COA，含量≥99.5%" /></Form.Item>)}
        </>} />
    </>
  )
}
