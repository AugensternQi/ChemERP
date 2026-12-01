import { ArrowLeftOutlined, DeleteOutlined, PlusOutlined, HistoryOutlined } from '@ant-design/icons'
import { Button, Card, Col, DatePicker, Form, Input, Row, Select, Space, Table, Tooltip, Typography, message, Spin } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { http, newIdemKey, notifyError } from '../../api/client'
import { EntitySelect } from '../../components/EntitySelect'
import { Money, PageHeader, packageHint } from '../../components/common'
import { useCan } from '../../store/auth'
import { add, cmp, div, fmt, fmtQty, mul, round } from '../../utils/decimal'
import { UnitSelect } from '../../components/units'
import { bizToday, dayjs, toApiDate } from '../../utils/date'

export type Kind = 'sales' | 'purchase'
export const KIND = {
  sales: { label: '销售订单', base: '/sales/orders', api: '/sales-orders', party: 'customer_id', partyKind: 'customers' as const, partyLabel: '客户', approve: 'sales:approve', write: 'sales:write' },
  purchase: { label: '采购订单', base: '/purchase/orders', api: '/purchase-orders', party: 'supplier_id', partyKind: 'suppliers' as const, partyLabel: '供应商', approve: 'purchase:approve', write: 'purchase:write' },
}

interface Line { key: string; product_id?: number; product?: any; unit?: string; factor: string; qty: string; unit_price: string; remark?: string }
const blank = (): Line => ({ key: newIdemKey(), factor: '1', qty: '', unit_price: '' })
const decOk = (v: string) => /^\d+(\.\d{1,4})?$/.test(v)

function PriceHint({ kind, productId, partyId, onPick }: { kind: Kind; productId?: number; partyId?: number; onPick: (p: string, unit: string) => void }) {
  const { data } = useQuery({
    queryKey: ['price-history', productId, partyId, kind],
    enabled: !!productId,
    queryFn: async () => (await http.get('/price-history', { params: { product_id: productId, [kind === 'sales' ? 'customer_id' : 'supplier_id']: partyId } })).data,
  })
  const list = (kind === 'sales' ? data?.sales : data?.purchase) ?? []
  if (!productId || !list.length) return null
  return (
    <Tooltip color="#fff" title={
      <div className="price-pop">
        <div className="muted small" style={{ marginBottom: 4 }}>历史成交价（点击填入）</div>
        {list.slice(0, 6).map((h: any) => (
          <div key={h.doc_no + h.date} className="price-row" onClick={() => onPick(h.unit_price, h.unit)}>
            <span>{h.date}</span><span className="ellipsis">{h.partner}</span><b className="num">¥{fmt(h.unit_price, 4).replace(/0{1,2}$/, '')}/{h.unit}</b>
          </div>
        ))}
      </div>
    }>
      <HistoryOutlined className="price-hint-icon" />
    </Tooltip>
  )
}

export default function OrderForm({ kind }: { kind: Kind }) {
  const K = KIND[kind]
  const { id } = useParams()
  const [sp] = useSearchParams()
  const copyId = sp.get('copy')
  const nav = useNavigate()
  const can = useCan()
  const qc = useQueryClient()
  const [form] = Form.useForm()
  const [lines, setLines] = useState<Line[]>([blank()])
  const [party, setParty] = useState<any>()
  const [saving, setSaving] = useState(false)
  const idemKey = useRef(newIdemKey())
  const partyId = Form.useWatch(K.party, form)
  const { data: users } = useQuery({ queryKey: ['users'], queryFn: async () => (await http.get('/users')).data, enabled: kind === 'sales' })

  const srcId = id ?? copyId
  const { data: src, isLoading } = useQuery({ queryKey: [K.api, srcId], enabled: !!srcId, queryFn: async () => (await http.get(`${K.api}/${srcId}`)).data })
  useEffect(() => {
    if (!src) return
    if (id && src.status !== 'draft') { message.warning('只有草稿可以修改'); nav(`${K.base}/${id}`, { replace: true }) }
    form.setFieldsValue({
      [K.party]: src[K.party], remark: src.remark, contract_id: id ? src.contract_id : undefined, delivery_address: src.delivery_address, salesperson_id: src.salesperson_id,
      order_date: id ? dayjs(src.order_date) : bizToday(),
      ...(src.delivery_date && id ? { delivery_date: dayjs(src.delivery_date) } : {}),
      ...(src.expected_date && id ? { expected_date: dayjs(src.expected_date) } : {}),
    })
    setParty({ id: src[K.party], name: src.customer_name ?? src.supplier_name })
    setLines(src.lines.map((l: any) => ({ key: newIdemKey(), product_id: l.product_id, unit: l.unit, factor: String(Number(l.unit_factor)),
      qty: String(Number(l.unit_qty)), unit_price: String(Number(l.entry_price)), remark: l.remark,
      product: { id: l.product_id, code: l.product_code, name: l.product_name, spec: l.spec, grade: l.grade, base_unit: l.base_unit, package_unit: l.package_unit, package_size: l.package_size } })))
  }, [src])

  const total = useMemo(() => add(...lines.map((l) => (decOk(l.qty) && decOk(l.unit_price) ? mul(l.qty, l.unit_price) : '0'))), [lines])
  const upd = (key: string, patch: Partial<Line>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)))

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.altKey && e.key.toLowerCase() === 'n') { e.preventDefault(); setLines((ls) => [...ls, blank()]) }
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); form.submit() }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [])

  const submit = async (v: any, approve = false) => {
    const filled = lines.filter((l) => l.product_id)
    if (!filled.length) return message.error('请至少添加一行商品')
    for (const [i, l] of filled.entries()) {
      if (!decOk(l.qty) || cmp(l.qty, 0) <= 0) return message.error(`第${i + 1}行数量无效`)
      if (!decOk(l.unit_price)) return message.error(`第${i + 1}行单价无效`)
    }
    const body: any = {
      [K.party]: v[K.party], remark: v.remark, order_date: toApiDate(v.order_date), contract_id: v.contract_id ?? null,
      lines: filled.map((l) => ({ product_id: l.product_id, unit: l.unit, qty: l.qty, unit_price: l.unit_price, remark: l.remark })),
    }
    if (kind === 'sales') Object.assign(body, { delivery_date: toApiDate(v.delivery_date), delivery_address: v.delivery_address, salesperson_id: v.salesperson_id })
    else body.expected_date = toApiDate(v.expected_date)
    setSaving(true)
    try {
      const { data } = id ? await http.put(`${K.api}/${id}`, body) : await http.post(K.api, body, { headers: { 'Idempotency-Key': idemKey.current } })
      if (approve) {
        try { await http.post(`${K.api}/${data.id}/approve`) } catch (e) { notifyError(e); message.info('订单已保存为草稿') }
      }
      message.success(id ? '已保存' : `已创建 ${data.doc_no}`)
      qc.invalidateQueries({ queryKey: [K.api] })
      nav(`${K.base}/${data.id}`, { replace: true })
    } catch (e) {
      notifyError(e)
    } finally {
      setSaving(false)
    }
  }

  if (srcId && isLoading) return <Spin />

  return (
    <div>
      <PageHeader back={<Button type="text" icon={<ArrowLeftOutlined />} onClick={() => nav(-1)} />}
        title={id ? `编辑${K.label} ${src?.doc_no ?? ''}` : `新建${K.label}`}
        sub={<span className="muted small">Alt+N 添加行 · Ctrl+Enter 保存</span>}
        extra={<Space>
          <Button onClick={() => nav(-1)}>取消</Button>
          <Button loading={saving} onClick={() => form.validateFields().then((v) => submit(v))}>保存草稿</Button>
          {can(K.approve) && <Button type="primary" loading={saving} onClick={() => form.validateFields().then((v) => submit(v, true))}>保存并审核</Button>}
        </Space>} />
      <Card size="small">
        <Form form={form} layout="vertical" onFinish={(v) => submit(v)} initialValues={{ order_date: bizToday() }}>
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item name={K.party} label={K.partyLabel} rules={[{ required: true, message: `请选择${K.partyLabel}` }]}>
                <EntitySelect kind={K.partyKind} initialItem={party} onChange={(pid, item) => {
                  form.setFieldValue(K.party, pid)
                  setParty(item)
                  if (kind === 'sales' && item) form.setFieldsValue({ delivery_address: item.delivery_address ?? item.address, salesperson_id: item.salesperson_id })
                }} />
              </Form.Item>
            </Col>
            <Col xs={12} md={4}><Form.Item name="order_date" label="订单日期" rules={[{ required: true }]}><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
            {kind === 'sales' ? (<>
              <Col xs={12} md={4}><Form.Item name="delivery_date" label="交货日期"><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
              <Col xs={12} md={4}><Form.Item name="salesperson_id" label="业务员"><Select allowClear options={users?.items.map((u: any) => ({ value: u.id, label: u.display_name }))} /></Form.Item></Col>
              <Col xs={24} md={16}><Form.Item name="delivery_address" label="收货地址"><Input /></Form.Item></Col>
            </>) : (
              <Col xs={12} md={4}><Form.Item name="expected_date" label="预计到货"><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
            )}
            <Col xs={24} md={8}><Form.Item name="contract_id" label="依据合同"><ContractSelect kind={kind} partyId={partyId} /></Form.Item></Col>
            <Col xs={24} md={kind === 'sales' ? 8 : 8}><Form.Item name="remark" label="备注"><Input /></Form.Item></Col>
          </Row>
          {party?.credit_limit && cmp(party.credit_limit, 0) > 0 && (
            <div className="credit-hint">信用额度 <b className="num">¥{fmt(party.credit_limit)}</b>{party.receivable !== undefined && <>，当前应收 <b className="num">¥{fmt(party.receivable)}</b></>}</div>
          )}
        </Form>
      </Card>
      <Card size="small" title="商品明细" style={{ marginTop: 12 }} extra={<Button size="small" icon={<PlusOutlined />} onClick={() => setLines((ls) => [...ls, blank()])}>添加行</Button>}>
        <Table<any> size="small" rowKey="key" dataSource={lines} pagination={false} scroll={{ x: 960 }}
          columns={[
            { title: '#', width: 36, render: (_, __, i) => i + 1 },
            { title: '商品', width: 300, render: (_, l) => (
              <EntitySelect kind="products" style={{ width: '100%' }} value={l.product_id} initialItem={l.product}
                onChange={(pid, p) => {
                  const price = kind === 'sales' ? p?.sale_price : p?.purchase_price
                  upd(l.key, { product_id: pid, product: p, unit: p?.base_unit, factor: '1', unit_price: l.unit_price || (price ? String(Number(price)) : '') })
                }} />) },
            { title: '规格 / 等级', width: 140, render: (_, l) => l.product ? <span className="muted small">{[l.product.spec, l.product.grade].filter(Boolean).join(' / ') || '-'}</span> : null },
            { title: '数量 / 单位', width: 230, render: (_, l) => (
              <div>
                <Space.Compact style={{ width: '100%' }}>
                  <Input value={l.qty} status={l.qty && !decOk(l.qty) ? 'error' : undefined}
                    onChange={(e) => upd(l.key, { qty: e.target.value.trim() })} inputMode="decimal" />
                  <UnitSelect productId={l.product_id} units={l.product?.units} value={l.unit ?? l.product?.base_unit} onChange={(u, f) => {
                    // keep the price meaning the same physical quantity when switching units
                    const p = decOk(l.unit_price) && l.unit_price ? round(div(mul(l.unit_price, f, 8), l.factor, 8), 4).replace(/\.?0+$/, '') : l.unit_price
                    upd(l.key, { unit: u, factor: f, unit_price: p })
                  }} />
                </Space.Compact>
                <div className="muted small pkg-hint">{l.factor !== '1' && decOk(l.qty) && l.qty
                  ? `= ${fmtQty(mul(l.qty, l.factor, 4))} ${l.product?.base_unit ?? ''}`
                  : packageHint(l.qty, l.product?.package_size, l.product?.package_unit)}</div>
              </div>) },
            { title: '含税单价', width: 170, render: (_, l) => (
              <Space.Compact style={{ width: '100%' }}>
                <Input value={l.unit_price} prefix="¥" suffix={<span className="muted small">/{l.unit ?? l.product?.base_unit ?? ''}</span>} status={l.unit_price && !decOk(l.unit_price) ? 'error' : undefined}
                  onChange={(e) => upd(l.key, { unit_price: e.target.value.trim() })} inputMode="decimal" />
                <span className="price-hint-wrap"><PriceHint kind={kind} productId={l.product_id} partyId={partyId} onPick={(p, u) => {
                  const f = (l.product?.units ?? []).find((x: any) => x.unit === u)?.factor
                  upd(l.key, { unit_price: String(Number(p)), ...(u && f ? { unit: u, factor: String(Number(f)) } : {}) })
                }} /></span>
              </Space.Compact>) },
            { title: '金额', width: 130, align: 'right', render: (_, l) => (decOk(l.qty) && decOk(l.unit_price) ? <Money v={mul(l.qty, l.unit_price)} /> : <span className="muted">-</span>) },
            { title: '备注', render: (_, l) => <Input value={l.remark} onChange={(e) => upd(l.key, { remark: e.target.value })} /> },
            { title: '', width: 40, render: (_, l) => <Button type="text" danger icon={<DeleteOutlined />} disabled={lines.length === 1} onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))} /> },
          ]}
        />
        <div className="order-total">
          <Typography.Text type="secondary">共 {lines.filter((l) => l.product_id).length} 行</Typography.Text>
          <span>合计金额：<b className="num total-amt">¥{fmt(total)}</b></span>
        </div>
      </Card>
    </div>
  )
}

function ContractSelect({ kind, partyId, value, onChange }: { kind: Kind; partyId?: number; value?: number; onChange?: (v?: number) => void }) {
  const { data } = useQuery({ queryKey: ['/contracts', 'active', kind, partyId], enabled: !!partyId,
    queryFn: async () => (await http.get('/contracts', { params: { kind, status: 'active', page_size: 100 } })).data })
  const opts = (data?.items ?? []).filter((c: any) => c.party_id === partyId).map((c: any) => ({ value: c.id, label: `${c.contract_no || c.doc_no} ${c.title}` }))
  return <Select allowClear placeholder={opts.length ? '可选' : '无生效合同'} value={value} onChange={onChange} options={opts} />
}
