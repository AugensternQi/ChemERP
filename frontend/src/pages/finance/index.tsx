import { PlusOutlined, PrinterOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Col, DatePicker, Descriptions, Drawer, Form, Input, Modal, Radio, Row, Select, Space, Statistic, Table, Tabs, Tag, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { http, newIdemKey, notifyError } from '../../api/client'
import { EntitySelect } from '../../components/EntitySelect'
import { ListPage } from '../../components/ListPage'
import { Money, PageHeader } from '../../components/common'
import { useCan } from '../../store/auth'
import { add, cmp, fmt, sub } from '../../utils/decimal'
import { bizToday, dayjs, fmtDate, fmtDateTime, toApiDate } from '../../utils/date'
import { PAY_METHODS } from '../../utils/labels'
import { VoidButton } from './VoidButton'

type Kind = 'AR' | 'AP'
const T = {
  AR: { title: '应收账款', party: '客户', partyKind: 'customers' as const, pay: 'receipt', payLabel: '收款', payUrl: '/finance/receipts', payPage: '/finance/receipts' },
  AP: { title: '应付账款', party: '供应商', partyKind: 'suppliers' as const, pay: 'payment', payLabel: '付款', payUrl: '/finance/payments', payPage: '/finance/payments' },
}

function Statement({ kind, partyId }: { kind: Kind; partyId: number }) {
  const [range, setRange] = useState<any>([bizToday().subtract(3, 'month').startOf('month'), bizToday()])
  const { data } = useQuery({
    queryKey: ['/finance/statement', kind, partyId, range?.[0]?.valueOf(), range?.[1]?.valueOf()],
    queryFn: async () => (await http.get('/finance/statement', { params: { kind, party_id: partyId, date_from: toApiDate(range?.[0]), date_to: toApiDate(range?.[1]) } })).data,
  })
  return (
    <div className="statement">
      <Space className="no-print" style={{ marginBottom: 12 }}>
        <DatePicker.RangePicker value={range} onChange={setRange} />
        <Button icon={<PrinterOutlined />} onClick={() => window.print()}>打印对账单</Button>
      </Space>
      {data && (<>
        <div className="print-only statement-title">{data.party.name} 对账单（{data.date_from} 至 {data.date_to}）</div>
        <Table<any> size="small" rowKey={(r: any, i) => `${r.doc_no}-${i}`} pagination={false} dataSource={data.lines}
          columns={[
            { title: '日期', dataIndex: 'date' }, { title: '单号', dataIndex: 'doc_no', render: (v) => <span className="mono">{v}</span> },
            { title: '摘要', dataIndex: 'type' }, { title: '订单', dataIndex: 'order_doc_no', render: (v) => v && <span className="mono">{v}</span> },
            { title: kind === 'AR' ? '应收增加' : '应付增加', dataIndex: 'debit', align: 'right', render: (v) => (cmp(v, 0) !== 0 ? <Money v={v} /> : '') },
            { title: kind === 'AR' ? '收款' : '付款', dataIndex: 'credit', align: 'right', render: (v) => (cmp(v, 0) !== 0 ? <Money v={v} /> : '') },
            { title: '余额', dataIndex: 'balance', align: 'right', render: (v) => <Money v={v} strong /> },
          ]}
          title={() => <span>期初余额：<Money v={data.opening_balance} strong /></span>}
          footer={() => <span>期末余额：<Money v={data.closing_balance} strong /></span>} />
      </>)}
    </div>
  )
}

function OpenItems({ kind, partyId }: { kind: Kind; partyId: number }) {
  const { data } = useQuery({ queryKey: ['/finance/open-items', kind, partyId], queryFn: async () => (await http.get('/finance/open-items', { params: { kind, party_id: partyId, page_size: 200 } })).data })
  return (
    <Table<any> size="small" rowKey="id" pagination={false} dataSource={data?.items} columns={[
      { title: '单号', dataIndex: 'doc_no', render: (v) => <span className="mono">{v}</span> },
      { title: '类型', dataIndex: 'source_label' }, { title: '订单', dataIndex: 'order_doc_no', render: (v) => <span className="mono">{v}</span> },
      { title: '日期', dataIndex: 'biz_date' }, { title: '到期日', dataIndex: 'due_date' },
      { title: '金额', dataIndex: 'amount', align: 'right', render: (v) => <Money v={v} /> },
      { title: '已核销', dataIndex: 'settled_amount', align: 'right', render: (v) => <Money v={v} /> },
      { title: '未结', dataIndex: 'outstanding', align: 'right', render: (v) => <Money v={v} strong color /> },
      { title: '已开票', dataIndex: 'invoiced_amount', align: 'right', render: (v) => <Money v={v} /> },
      { title: '未开票', dataIndex: 'uninvoiced', align: 'right', render: (v) => (cmp(v, 0) !== 0 ? <span className="warn-text"><Money v={v} /></span> : <span className="muted">-</span>) },
      { title: '逾期', dataIndex: 'overdue_days', render: (v) => (v > 0 ? <Tag color={v > 60 ? 'red' : 'orange'}>{v}天</Tag> : '') },
    ]} />
  )
}

export function PartyBalances({ kind }: { kind: Kind }) {
  const K = T[kind]
  const qc = useQueryClient()
  const nav = useNavigate()
  const can = useCan()
  const [party, setParty] = useState<any>(null)
  const [grand, setGrand] = useState<string>()
  useEffect(() => { http.get('/finance/summary', { params: { kind, page_size: 1 } }).then((r) => setGrand(r.data.grand_balance)) }, [kind])
  return (
    <>
      <PageHeader title={K.title} sub={grand !== undefined && <span>合计余额 <Money v={grand} strong /></span>}
        extra={can('finance:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav(`${K.payPage}?new=1`)}>登记{K.payLabel}</Button>} />
      <ListPage key={kind} tableKey={`bal-${kind}`} url="/finance/summary" params={{ kind }} rowKey="party_id" searchPlaceholder={`${K.party}名称`}
        onRowClick={setParty}
        columns={[
          { title: '编码', dataIndex: 'code', key: 'code' },
          { title: K.party, dataIndex: 'name', key: 'name' },
          { title: kind === 'AR' ? '累计应收' : '累计应付', dataIndex: 'billed', key: 'billed', align: 'right', render: (v) => <Money v={v} /> },
          { title: kind === 'AR' ? '累计收款' : '累计付款', dataIndex: 'paid', key: 'paid', align: 'right', render: (v) => <Money v={v} /> },
          { title: '余额', dataIndex: 'balance', key: 'balance', align: 'right', render: (v) => <Money v={v} strong color /> },
          { title: '未核销预收/预付', dataIndex: 'unallocated', key: 'unallocated', align: 'right', render: (v) => (cmp(v, 0) > 0 ? <Money v={v} /> : <span className="muted">-</span>) },
          { title: '逾期金额', dataIndex: 'overdue', key: 'overdue', align: 'right', render: (v) => (cmp(v, 0) > 0 ? <span className="neg"><Money v={v} /></span> : <span className="muted">-</span>) },
          { title: kind === 'AR' ? '应开未开票' : '未收到发票', dataIndex: 'uninvoiced', key: 'uninvoiced', align: 'right', render: (v) => (cmp(v, 0) !== 0 ? <Money v={v} /> : <span className="muted">-</span>) },
        ]} />
      <Drawer open={!!party} onClose={() => setParty(null)} size={980} title={party && `${party.name}`}
        extra={can('finance:write') && party && <Space>
          <Button onClick={async () => {
            try {
              const { data } = await http.post('/finance/apply-credits', { kind, party_id: party.party_id })
              message.success(cmp(data.applied, 0) ? `已冲抵 ¥${fmt(data.applied)}` : '没有可冲抵的贷项'); qc.invalidateQueries()
            } catch (e) { notifyError(e) }
          }}>冲抵贷项</Button>
          <Button type="primary" onClick={() => nav(`${K.payPage}?new=1&party=${party.party_id}`)}>登记{K.payLabel}</Button>
        </Space>}>
        {party && (<>
          <Row gutter={12} style={{ marginBottom: 12 }}>
            <Col span={6}><Statistic title="余额" value={fmt(party.balance)} prefix="¥" /></Col>
            <Col span={6}><Statistic title="未结单据" value={fmt(party.outstanding)} prefix="¥" /></Col>
            <Col span={6}><Statistic title="未核销款" value={fmt(party.unallocated)} prefix="¥" /></Col>
            <Col span={6}><Statistic title="逾期" value={fmt(party.overdue)} prefix="¥" styles={{ content: { color: cmp(party.overdue, 0) > 0 ? '#dc2626' : undefined } }} /></Col>
          </Row>
          <Tabs items={[
            { key: 'items', label: '未结单据', children: <OpenItems kind={kind} partyId={party.party_id} /> },
            { key: 'stmt', label: '对账单', children: <Statement kind={kind} partyId={party.party_id} /> },
          ]} />
        </>)}
      </Drawer>
    </>
  )
}

function PaymentModal({ kind, open, onClose, partyId }: { kind: Kind; open: boolean; onClose: () => void; partyId?: number }) {
  const K = T[kind]
  const qc = useQueryClient()
  const [form] = Form.useForm()
  const [mode, setMode] = useState<'auto' | 'manual' | 'none'>('auto')
  const [alloc, setAlloc] = useState<Record<number, string>>({})
  const [saving, setSaving] = useState(false)
  const key = useRef(newIdemKey())
  const pid = Form.useWatch('party_id', form)
  const amount = Form.useWatch('amount', form) ?? ''
  const { data: items } = useQuery({ queryKey: ['/finance/open-items', kind, pid], enabled: !!pid,
    queryFn: async () => (await http.get('/finance/open-items', { params: { kind, party_id: pid, page_size: 200 } })).data })
  const positive = (items?.items ?? []).filter((i: any) => cmp(i.outstanding, 0) > 0)
  const totalOut = add(...positive.map((i: any) => i.outstanding))
  const allocated = add(...Object.values(alloc))

  useEffect(() => {
    if (!open) return
    key.current = newIdemKey(); form.resetFields(); setAlloc({}); setMode('auto')
    form.setFieldsValue({ biz_date: bizToday(), method: '银行转账', party_id: partyId })
    http.get('/finance-accounts', { params: { active: true } }).then((r) => r.data.items[0] && form.setFieldValue('account_id', r.data.items[0].id))
  }, [open])

  const submit = async () => {
    const v = await form.validateFields()
    if (mode === 'manual' && cmp(allocated, v.amount) > 0) return message.error('核销合计不能超过本次金额')
    setSaving(true)
    try {
      const body = { ...v, biz_date: toApiDate(v.biz_date), auto_allocate: mode === 'auto',
        allocations: mode === 'manual' ? Object.entries(alloc).filter(([, a]) => a && cmp(a, 0) > 0).map(([item_id, a]) => ({ item_id: Number(item_id), amount: a })) : undefined }
      const { data } = await http.post(K.payUrl, body, { headers: { 'Idempotency-Key': key.current } })
      message.success(`已登记 ${data.doc_no}，核销 ¥${fmt(data.allocated_amount)}`)
      qc.invalidateQueries()
      onClose()
    } catch (e) { notifyError(e) } finally { setSaving(false) }
  }

  return (
    <Modal open={open} onCancel={onClose} onOk={submit} confirmLoading={saving} width={900} title={`登记${K.payLabel}`} okText={`确认${K.payLabel}`} destroyOnHidden>
      <Form form={form} layout="vertical">
        <Row gutter={12}>
          <Col span={9}><Form.Item name="party_id" label={K.party} rules={[{ required: true }]}><EntitySelect kind={K.partyKind} /></Form.Item></Col>
          <Col span={5}><Form.Item name="amount" label="金额" rules={[{ required: true, pattern: /^\d+(\.\d{1,2})?$/, message: '请输入有效金额' }]}><Input prefix="¥" /></Form.Item></Col>
          <Col span={5}><Form.Item name="account_id" label="资金账户" rules={[{ required: true }]}><EntitySelect kind="finance-accounts" /></Form.Item></Col>
          <Col span={5}><Form.Item name="biz_date" label="日期" rules={[{ required: true }]}><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={6}><Form.Item name="method" label="方式"><Select options={PAY_METHODS.map((m) => ({ value: m, label: m }))} /></Form.Item></Col>
          <Col span={6}><Form.Item name="reference" label="流水号/票号"><Input /></Form.Item></Col>
          <Col span={12}><Form.Item name="remark" label="备注"><Input /></Form.Item></Col>
        </Row>
      </Form>
      {pid && (<>
        <Space style={{ marginBottom: 8 }}>
          <span>核销方式：</span>
          <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)} optionType="button" size="small" options={[
            { value: 'auto', label: '自动（按到期日先后）' }, { value: 'manual', label: '手工指定' }, { value: 'none', label: `暂不核销（预${kind === 'AR' ? '收' : '付'}款）` }]} />
          <span className="muted">未结合计 <Money v={totalOut} /></span>
        </Space>
        {mode === 'manual' && (
          <Table<any> size="small" rowKey="id" pagination={false} dataSource={positive} scroll={{ y: 240 }} columns={[
            { title: '单号', dataIndex: 'doc_no', render: (v) => <span className="mono">{v}</span> }, { title: '订单', dataIndex: 'order_doc_no' },
            { title: '到期日', dataIndex: 'due_date' }, { title: '未结', dataIndex: 'outstanding', align: 'right', render: (v) => <Money v={v} /> },
            { title: '本次核销', width: 150, render: (_, i) => (
              <Space.Compact>
                <Input size="small" value={alloc[i.id]} onChange={(e) => setAlloc((a) => ({ ...a, [i.id]: e.target.value.trim() }))} />
                <Button size="small" onClick={() => {
                  const left = sub(amount || '0', sub(allocated, alloc[i.id] || '0'))
                  const v = cmp(left, i.outstanding) < 0 ? left : i.outstanding
                  setAlloc((a) => ({ ...a, [i.id]: cmp(v, 0) > 0 ? v : '' }))
                }}>全额</Button>
              </Space.Compact>) },
          ]} footer={() => <span>核销合计 <Money v={allocated} strong />，剩余未核销 <Money v={sub(amount || '0', allocated)} /></span>} />
        )}
        {mode === 'auto' && amount && cmp(amount, totalOut) > 0 && <Alert type="info" showIcon title={`超出未结金额部分 ¥${fmt(sub(amount, totalOut))} 将作为预${kind === 'AR' ? '收' : '付'}款，可在后续单据产生后再核销。`} />}
      </>)}
    </Modal>
  )
}

export function Payments({ kind }: { kind: Kind }) {
  const K = T[kind]
  const can = useCan()
  const qc = useQueryClient()
  const [sp, setSp] = useSearchParams()
  const [open, setOpen] = useState(sp.get('new') === '1')
  const [detail, setDetail] = useState<any>(null)
  const party = sp.get('party') ? Number(sp.get('party')) : undefined
  const { data: d } = useQuery({ queryKey: ['/finance/payments', detail?.id], enabled: !!detail, queryFn: async () => (await http.get(`/finance/payments/${detail.id}`)).data })
  const allocate = async () => {
    try { await http.post(`/finance/payments/${detail.id}/allocate`, {}); message.success('已自动核销'); qc.invalidateQueries() } catch (e) { notifyError(e) }
  }
  return (
    <>
      <PageHeader title={`${K.payLabel}单`} />
      <ListPage key={kind} tableKey={`pay-${kind}`} url="/finance/payments" params={{ kind: K.pay }} searchPlaceholder={`单号 / ${K.party}`} onRowClick={setDetail}
        toolbar={can('finance:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>登记{K.payLabel}</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <span className="mono">{v}</span> },
          { title: '日期', dataIndex: 'biz_date', key: 'biz_date' },
          { title: K.party, dataIndex: 'party_name', key: 'party_name' },
          { title: '账户', dataIndex: 'account_name', key: 'account_name' },
          { title: '方式', dataIndex: 'method', key: 'method' },
          { title: '金额', dataIndex: 'amount', key: 'amount', align: 'right', render: (v, r) => <span className={r.voided ? 'voided' : ''}><Money v={v} strong /></span> },
          { title: '状态', key: 'status', render: (_, r) => (r.voided ? <Tag>已作废</Tag> : <Tag color="green">有效</Tag>) },
          { title: '已核销', dataIndex: 'allocated_amount', key: 'allocated_amount', align: 'right', render: (v) => <Money v={v} /> },
          { title: '未核销', dataIndex: 'unallocated', key: 'unallocated', align: 'right', render: (v) => (cmp(v, 0) > 0 ? <Tag color="gold">¥{fmt(v)}</Tag> : <span className="muted">-</span>) },
          { title: '备注', dataIndex: 'remark', key: 'remark' },
        ]} />
      <PaymentModal kind={kind} open={open} partyId={party} onClose={() => { setOpen(false); if (sp.get('new')) setSp({}) }} />
      <Drawer open={!!detail} onClose={() => setDetail(null)} size={720} title={d && `${K.payLabel}单 ${d.doc_no}`}
        extra={d && !d.voided && <Space>
          {cmp(d.unallocated, 0) > 0 && can('finance:write') && <Button onClick={allocate}>自动核销剩余</Button>}
          <VoidButton url={`/finance/payments/${d.id}/void`} label={`作废${K.payLabel}`}
            warning={`作废将撤销该单据的全部核销（¥${fmt(d.allocated_amount)}），相关单据恢复为未结。`} />
        </Space>}>
        {d && (<>
          {d.voided && <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={`已于 ${d.void_date} 作废：${d.void_reason}`} description={`操作人 ${d.voided_by_name ?? ''} · ${fmtDateTime(d.voided_at)}。该单据不计入余额。`} />}
          <Descriptions size="small" column={2} bordered>
            <Descriptions.Item label={K.party}>{d.party_name}</Descriptions.Item><Descriptions.Item label="日期">{fmtDate(d.biz_date)}</Descriptions.Item>
            <Descriptions.Item label="金额"><Money v={d.amount} strong /></Descriptions.Item><Descriptions.Item label="账户">{d.account_name}</Descriptions.Item>
            <Descriptions.Item label="已核销"><Money v={d.allocated_amount} /></Descriptions.Item><Descriptions.Item label="未核销"><Money v={d.unallocated} /></Descriptions.Item>
            <Descriptions.Item label="方式">{d.method}</Descriptions.Item><Descriptions.Item label="流水号">{d.reference ?? '-'}</Descriptions.Item>
          </Descriptions>
          <Card size="small" title="核销明细" style={{ marginTop: 12 }}>
            <Table<any> size="small" rowKey="id" pagination={false} dataSource={d.allocations} columns={[
              { title: '单据', dataIndex: 'item_doc_no', render: (v) => <span className="mono">{v}</span> }, { title: '订单', dataIndex: 'order_doc_no' },
              { title: '核销金额', dataIndex: 'amount', align: 'right', render: (v, a) => <span className={a.reversed_at ? 'voided' : ''}><Money v={v} /></span> },
              { title: '时间', dataIndex: 'created_at', render: fmtDateTime },
              { title: '', dataIndex: 'reversed_at', render: (v) => v && <Tag>已撤销</Tag> },
            ]} />
          </Card>
        </>)}
      </Drawer>
    </>
  )
}

export function Aging() {
  const { data } = useQuery({ queryKey: ['/finance/aging', 'AR'], queryFn: async () => (await http.get('/finance/aging', { params: { kind: 'AR' } })).data })
  const totals: Record<string, string> = {}
  for (const b of data?.buckets ?? []) totals[b.key] = add(...(data?.items ?? []).map((i: any) => i[b.key]))
  return (
    <>
      <PageHeader title="应收账龄分析" sub={<span className="muted small">按到期日计算逾期天数，仅统计未结应收单据</span>} />
      <Row gutter={12} style={{ marginBottom: 12 }}>
        {(data?.buckets ?? []).map((b: any) => (
          <Col key={b.key} xs={12} md={4}><Card size="small"><Statistic title={b.label} value={fmt(totals[b.key])} prefix="¥" styles={{ content: { fontSize: 18, color: b.key === 'not_due' ? undefined : b.key === 'd1_30' ? '#d97706' : '#dc2626' } }} /></Card></Col>
        ))}
      </Row>
      <Card size="small">
        <Table<any> size="small" rowKey="party_id" dataSource={data?.items} pagination={false} columns={[
          { title: '客户', dataIndex: 'name' },
          ...(data?.buckets ?? []).map((b: any) => ({ title: b.label, dataIndex: b.key, align: 'right' as const, render: (v: string) => (cmp(v, 0) > 0 ? <Money v={v} /> : <span className="muted">-</span>) })),
          { title: '合计', dataIndex: 'total', align: 'right', render: (v) => <Money v={v} strong /> },
        ]} />
      </Card>
    </>
  )
}
