import { ExclamationCircleOutlined, PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Checkbox, Col, DatePicker, Descriptions, Drawer, Empty, Form, Input, Modal, Row, Segmented, Select, Space, Table, Tag, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { http, newIdemKey, notifyError } from '../../api/client'
import { Attachments } from '../../components/Attachments'
import { EntitySelect } from '../../components/EntitySelect'
import { ListPage } from '../../components/ListPage'
import { PageHeader, Qty } from '../../components/common'
import { useCan } from '../../store/auth'
import { dayjs, fmtDate, toApiDate } from '../../utils/date'

const CERTS: Record<string, string> = { business_license: '营业执照', hazchem_license: '危险化学品经营许可证', production_license: '安全生产许可证',
  precursor_record: '易制毒化学品备案证明', explosive_precursor: '易制爆化学品备案', iso9001: 'ISO9001 质量体系认证', other: '其他资质' }
const DOCS: Record<string, string> = { SDS: '安全技术说明书 SDS', TDS: '技术数据表 TDS', COA: '质检报告 COA', OTHER: '其他文件' }
const CST: Record<string, [string, string]> = { open: ['待处理', 'red'], investigating: ['调查中', 'orange'], resolved: ['已处理', 'blue'], closed: ['已关闭', 'default'] }
const SEV: Record<string, [string, string]> = { high: ['严重', 'red'], medium: ['一般', 'orange'], low: ['轻微', 'default'] }
const RES: Record<string, string> = { return: '退货', replace: '换货', discount: '折让', no_fault: '无责', other: '其他' }

const Exp = ({ v, days }: { v?: string; days?: number | null }) => !v ? <span className="muted">长期</span> :
  <Space>{fmtDate(v)}{days != null && (days < 0 ? <Tag color="red">已过期</Tag> : days <= 60 ? <Tag color="orange">{days}天到期</Tag> : null)}</Space>

function useId(): [number | null, (v: number | null) => void] {
  const [sp, setSp] = useSearchParams()
  return [sp.get('id') ? Number(sp.get('id')) : null, (v) => { const n = new URLSearchParams(sp); if (v) n.set('id', String(v)); else n.delete('id'); setSp(n, { replace: true }) }]
}

// ================================================================== documents
export function QualityDocuments() {
  const can = useCan()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [sp] = useSearchParams()
  const [type, setType] = useState(sp.get('doc_type') ?? '')
  const [old, setOld] = useState(false)
  const [id, setId] = useId()
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const dt = Form.useWatch('doc_type', form)
  const { data: d } = useQuery({ queryKey: ['/quality/documents', id], enabled: !!id, queryFn: async () => (await http.get(`/quality/documents/${id}`)).data })
  const save = async () => {
    const v = await form.validateFields()
    try {
      const { data } = await http.post('/quality/documents', { ...v, issue_date: toApiDate(v.issue_date), expiry_date: toApiDate(v.expiry_date) })
      message.success('已登记，请上传文件'); setOpen(false); qc.invalidateQueries(); setId(data.id)
    } catch (e) { notifyError(e) }
  }
  return (
    <>
      <PageHeader title="化学品文件库" sub={<span className="muted small">SDS/TDS 按商品版本管理（新版本自动替代旧版本）；COA 按批次登记，可在批次追溯中查看</span>} />
      <ListPage tableKey="qdocs" url="/quality/documents" searchPlaceholder="商品 / CAS / 批号 / 标题" params={{ doc_type: type || undefined, include_superseded: old || undefined }}
        onRowClick={(r: any) => setId(r.id)}
        filters={<Space><Segmented value={type} onChange={(v) => setType(v as string)} options={[{ value: '', label: '全部' }, { value: 'SDS', label: 'SDS' }, { value: 'TDS', label: 'TDS' }, { value: 'COA', label: 'COA' }, { value: 'OTHER', label: '其他' }]} />
          <Checkbox checked={old} onChange={(e) => setOld(e.target.checked)}>含已替代版本</Checkbox></Space>}
        toolbar={can('quality:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); form.setFieldsValue({ doc_type: type || 'SDS', language: 'zh' }); setOpen(true) }}>登记文件</Button>}
        columns={[
          { title: '类型', dataIndex: 'doc_type', key: 'doc_type', render: (v) => <Tag color={v === 'SDS' ? 'red' : v === 'COA' ? 'blue' : 'default'}>{v}</Tag> },
          { title: '标题', dataIndex: 'title', key: 'title', render: (v) => <a>{v}</a> },
          { title: '商品', dataIndex: 'product_name', key: 'p' },
          { title: '批号', dataIndex: 'batch_no', key: 'batch_no', render: (v, r: any) => v && <a className="mono" onClick={(e) => { e.stopPropagation(); nav(`/inventory/trace?product_id=${r.product_id}&batch_no=${encodeURIComponent(v)}`) }}>{v}</a> },
          { title: '版本', dataIndex: 'version', key: 'version' },
          { title: '来源供应商', dataIndex: 'supplier_name', key: 's' },
          { title: '发布日期', dataIndex: 'issue_date', key: 'issue_date' },
          { title: '复审/有效期', dataIndex: 'expiry_date', key: 'e', render: (v, r: any) => <Exp v={v} days={r.days_to_expiry} /> },
          { title: '状态', dataIndex: 'status', key: 'st', render: (v) => (v === 'active' ? <Tag color="green">现行</Tag> : <Tag>已替代</Tag>) },
        ]} />
      <Drawer open={!!id && !!d} onClose={() => setId(null)} size={720} title={d?.title}>
        {d && <>
          <Descriptions size="small" column={2}>
            <Descriptions.Item label="类型">{d.doc_type_label}</Descriptions.Item><Descriptions.Item label="状态">{d.status === 'active' ? '现行' : '已替代'}</Descriptions.Item>
            <Descriptions.Item label="商品">{d.product_name}</Descriptions.Item><Descriptions.Item label="批号">{d.batch_no ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="版本">{d.version ?? '-'}</Descriptions.Item><Descriptions.Item label="语言">{d.language === 'zh' ? '中文' : d.language}</Descriptions.Item>
            <Descriptions.Item label="发布日期">{fmtDate(d.issue_date)}</Descriptions.Item><Descriptions.Item label="复审/有效期"><Exp v={d.expiry_date} days={d.days_to_expiry} /></Descriptions.Item>
            <Descriptions.Item label="来源供应商">{d.supplier_name ?? '-'}</Descriptions.Item>
            {d.test_results && <Descriptions.Item label="检测结果" span={2}><pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>{d.test_results}</pre></Descriptions.Item>}
            {d.remark && <Descriptions.Item label="备注" span={2}>{d.remark}</Descriptions.Item>}
          </Descriptions>
          <Card size="small" style={{ marginTop: 12 }}><Attachments entityType="quality_document" entityId={d.id} canWrite={can('quality:write')} title="文件（PDF）" /></Card>
        </>}
      </Drawer>
      <Modal open={open} onCancel={() => setOpen(false)} onOk={save} title="登记化学品文件" destroyOnHidden width={640}>
        <Form form={form} layout="vertical"><Row gutter={12}>
          <Col span={12}><Form.Item name="doc_type" label="类型" rules={[{ required: true }]}><Select options={Object.entries(DOCS).map(([value, label]) => ({ value, label }))} /></Form.Item></Col>
          <Col span={12}><Form.Item name="product_id" label="商品" rules={[{ required: true }]}><EntitySelect kind="products" /></Form.Item></Col>
          {dt === 'COA' && <Col span={12}><Form.Item name="batch_no" label="批号" rules={[{ required: true }]}><Input /></Form.Item></Col>}
          <Col span={12}><Form.Item name="supplier_id" label="来源供应商"><EntitySelect kind="suppliers" allowClear /></Form.Item></Col>
          <Col span={12}><Form.Item name="title" label="标题" extra="留空自动生成"><Input /></Form.Item></Col>
          <Col span={6}><Form.Item name="version" label="版本"><Input /></Form.Item></Col>
          <Col span={6}><Form.Item name="language" label="语言"><Select options={[{ value: 'zh', label: '中文' }, { value: 'en', label: '英文' }]} /></Form.Item></Col>
          <Col span={12}><Form.Item name="issue_date" label="发布/检验日期"><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={12}><Form.Item name="expiry_date" label={dt === 'COA' ? '有效期' : '复审日期'}><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          {dt === 'COA' && <Col span={24}><Form.Item name="test_results" label="关键检测结果"><Input.TextArea rows={3} placeholder="含量 99.82%；水分 0.05%；色度 5" /></Form.Item></Col>}
          <Col span={24}><Form.Item name="remark" label="备注"><Input /></Form.Item></Col>
        </Row></Form>
      </Modal>
    </>
  )
}

// ================================================================== qualifications
export function Qualifications() {
  const can = useCan()
  const qc = useQueryClient()
  const [party, setParty] = useState('')
  const [exp, setExp] = useState<number>()
  const [id, setId] = useId()
  const [edit, setEdit] = useState<any>(null)
  const [form] = Form.useForm()
  const pt = Form.useWatch('party_type', form)
  const { data: d } = useQuery({ queryKey: ['/quality/qualifications', 'one', id], enabled: !!id,
    queryFn: async () => (await http.get('/quality/qualifications', { params: { page_size: 500 } })).data.items.find((x: any) => x.id === id) })
  const openEdit = (r: any) => { setEdit(r); form.resetFields(); form.setFieldsValue(r?.id ? { ...r, issue_date: r.issue_date && dayjs(r.issue_date), expiry_date: r.expiry_date && dayjs(r.expiry_date) } : { party_type: party || 'supplier', cert_type: 'hazchem_license' }) }
  const save = async () => {
    const v = await form.validateFields()
    const body = { ...v, issue_date: toApiDate(v.issue_date), expiry_date: toApiDate(v.expiry_date) }
    try { const { data } = edit?.id ? await http.put(`/quality/qualifications/${edit.id}`, body) : await http.post('/quality/qualifications', body); setEdit(null); qc.invalidateQueries(); setId(data.id) } catch (e) { notifyError(e) }
  }
  return (
    <>
      <PageHeader title="资质证照" sub={<span className="muted small">供应商、客户及本公司证照；到期前按系统参数提前提醒</span>} />
      <ListPage tableKey="quals" url="/quality/qualifications" searchPlaceholder="单位 / 证号" params={{ party_type: party || undefined, expiring_days: exp }}
        onRowClick={(r: any) => setId(r.id)}
        filters={<Space><Segmented value={party} onChange={(v) => setParty(v as string)} options={[{ value: '', label: '全部' }, { value: 'supplier', label: '供应商' }, { value: 'customer', label: '客户' }, { value: 'company', label: '本公司' }]} />
          <Select allowClear placeholder="到期" style={{ width: 140 }} value={exp} onChange={setExp} options={[{ value: 0, label: '已过期' }, { value: 30, label: '30天内' }, { value: 90, label: '90天内' }]} /></Space>}
        toolbar={can('quality:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => openEdit({})}>登记证照</Button>}
        columns={[
          { title: '单位', dataIndex: 'party_name', key: 'p', render: (v, r: any) => <Space>{v}<Tag>{{ supplier: '供应商', customer: '客户', company: '本公司' }[r.party_type as string]}</Tag></Space> },
          { title: '证照类型', dataIndex: 'cert_type_label', key: 't' },
          { title: '证号', dataIndex: 'cert_no', key: 'n', render: (v) => v && <span className="mono">{v}</span> },
          { title: '发证机关', dataIndex: 'issuer', key: 'i' },
          { title: '有效期至', dataIndex: 'expiry_date', key: 'e', render: (v, r: any) => <Exp v={v} days={r.days_to_expiry} /> },
          { title: '许可范围', dataIndex: 'scope', key: 'scope', ellipsis: true },
        ]} />
      <Drawer open={!!id && !!d} onClose={() => setId(null)} size={680} title={d && `${d.party_name} · ${d.cert_type_label}`}
        extra={d && can('quality:write') && <Button onClick={() => openEdit(d)}>编辑</Button>}>
        {d && <>
          <Descriptions size="small" column={2}>
            <Descriptions.Item label="证号">{d.cert_no ?? '-'}</Descriptions.Item><Descriptions.Item label="发证机关">{d.issuer ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="发证日期">{fmtDate(d.issue_date)}</Descriptions.Item><Descriptions.Item label="有效期至"><Exp v={d.expiry_date} days={d.days_to_expiry} /></Descriptions.Item>
            <Descriptions.Item label="许可范围" span={2}>{d.scope ?? '-'}</Descriptions.Item>
          </Descriptions>
          <Card size="small" style={{ marginTop: 12 }}><Attachments entityType="qualification" entityId={d.id} canWrite={can('quality:write')} title="证照扫描件" /></Card>
        </>}
      </Drawer>
      <Modal open={!!edit} onCancel={() => setEdit(null)} onOk={save} title={edit?.id ? '修改证照' : '登记证照'} destroyOnHidden width={640}>
        <Form form={form} layout="vertical"><Row gutter={12}>
          <Col span={8}><Form.Item name="party_type" label="归属" rules={[{ required: true }]}><Select options={[{ value: 'supplier', label: '供应商' }, { value: 'customer', label: '客户' }, { value: 'company', label: '本公司' }]} /></Form.Item></Col>
          {pt !== 'company' && <Col span={16}><Form.Item name="party_id" label={pt === 'customer' ? '客户' : '供应商'} rules={[{ required: true }]}>
            <EntitySelect kind={pt === 'customer' ? 'customers' : 'suppliers'} initialItem={edit?.party_id ? { id: edit.party_id, name: edit.party_name } : undefined} /></Form.Item></Col>}
          <Col span={12}><Form.Item name="cert_type" label="证照类型" rules={[{ required: true }]}><Select options={Object.entries(CERTS).map(([value, label]) => ({ value, label }))} /></Form.Item></Col>
          <Col span={12}><Form.Item name="cert_no" label="证号"><Input /></Form.Item></Col>
          <Col span={12}><Form.Item name="issuer" label="发证机关"><Input /></Form.Item></Col>
          <Col span={6}><Form.Item name="issue_date" label="发证日期"><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={6}><Form.Item name="expiry_date" label="有效期至"><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={24}><Form.Item name="scope" label="许可范围 / 经营品种"><Input.TextArea rows={2} /></Form.Item></Col>
          <Col span={24}><Form.Item name="remark" label="备注"><Input /></Form.Item></Col>
        </Row></Form>
      </Modal>
    </>
  )
}

// ================================================================== complaints
export function Complaints() {
  const can = useCan()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [status, setStatus] = useState('open,investigating')
  const [id, setId] = useId()
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const [upd] = Form.useForm()
  const cust = Form.useWatch('customer_id', form)
  const { data: d } = useQuery({ queryKey: ['/quality/complaints', id], enabled: !!id, queryFn: async () => (await http.get(`/quality/complaints/${id}`)).data })
  const create = async () => {
    const v = await form.validateFields()
    try {
      const { data } = await http.post('/quality/complaints', { ...v, complaint_date: toApiDate(v.complaint_date) }, { headers: { 'Idempotency-Key': newIdemKey() } })
      message.success(`已登记 ${data.doc_no}`); setOpen(false); qc.invalidateQueries(); setId(data.id)
    } catch (e) { notifyError(e) }
  }
  const act = async (a: string) => { try { await http.post(`/quality/complaints/${id}/${a}`, {}); qc.invalidateQueries() } catch (e) { notifyError(e) } }
  const saveHandling = async () => { try { await http.put(`/quality/complaints/${id}`, upd.getFieldsValue()); message.success('已保存'); qc.invalidateQueries() } catch (e) { notifyError(e) } }
  return (
    <>
      <PageHeader title="质量投诉" sub={<span className="muted small">登记客户投诉 → 冻结批次 → 追溯同批次客户与库存 → 原因分析与纠正措施 → 关闭</span>} />
      <ListPage tableKey="complaints" url="/quality/complaints" searchPlaceholder="单号 / 客户 / 商品 / 批号" params={{ status: status || undefined }} onRowClick={(r: any) => setId(r.id)}
        filters={<Segmented value={status} onChange={(v) => setStatus(v as string)} options={[{ value: 'open,investigating', label: '处理中' }, { value: 'resolved', label: '已处理' }, { value: 'closed', label: '已关闭' }, { value: '', label: '全部' }]} />}
        toolbar={can('quality:write') && <Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); form.setFieldsValue({ severity: 'medium', hold_batch: false }); setOpen(true) }}>登记投诉</Button>}
        columns={[
          { title: '单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '日期', dataIndex: 'complaint_date', key: 'd' },
          { title: '客户', dataIndex: 'customer_name', key: 'c' },
          { title: '商品', dataIndex: 'product_name', key: 'p' },
          { title: '批号', dataIndex: 'batch_no', key: 'b', render: (v) => v && <span className="mono">{v}</span> },
          { title: '问题', dataIndex: 'issue_type', key: 'i' },
          { title: '严重度', dataIndex: 'severity', key: 'sev', render: (v) => <Tag color={SEV[v][1]}>{SEV[v][0]}</Tag> },
          { title: '状态', dataIndex: 'status', key: 'st', render: (v) => <Tag color={CST[v][1]}>{CST[v][0]}</Tag> },
          { title: '负责人', dataIndex: 'owner_name', key: 'o' },
        ]} />
      <Drawer open={!!id && !!d} onClose={() => setId(null)} size={980} title={d && <Space>质量投诉 <span className="mono">{d.doc_no}</span><Tag color={CST[d.status][1]}>{CST[d.status][0]}</Tag><Tag color={SEV[d.severity][1]}>{SEV[d.severity][0]}</Tag></Space>}
        afterOpenChange={(o) => o && d && upd.setFieldsValue({ root_cause: d.root_cause, corrective_action: d.corrective_action, resolution: d.resolution })}
        extra={d && can('quality:write') && <Space>
          {d.status === 'open' && <Button onClick={() => act('investigate')}>开始调查</Button>}
          {['open', 'investigating'].includes(d.status) && <Button type="primary" onClick={async () => { await saveHandling(); await act('resolve') }}>处理完成</Button>}
          {d.status === 'resolved' && <Button onClick={() => act('close')}>关闭</Button>}
          {['resolved', 'closed'].includes(d.status) && <Button onClick={() => act('reopen')}>重新打开</Button>}
        </Space>}>
        {d && <>
          <Descriptions size="small" column={3}>
            <Descriptions.Item label="客户">{d.customer_name}</Descriptions.Item>
            <Descriptions.Item label="商品">{d.product_name}</Descriptions.Item>
            <Descriptions.Item label="批号">{d.batch_no ? <a className="mono" onClick={() => nav(`/inventory/trace?product_id=${d.product_id}&batch_no=${encodeURIComponent(d.batch_no)}`)}>{d.batch_no}</a> : '-'}</Descriptions.Item>
            <Descriptions.Item label="出库单">{d.shipment_doc_no ? <a onClick={() => nav(`/sales/orders/${d.order_id}`)}>{d.shipment_doc_no}</a> : '-'}</Descriptions.Item>
            <Descriptions.Item label="批次来源">{d.supplier_name ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="问题类型">{d.issue_type}</Descriptions.Item>
            <Descriptions.Item label="问题描述" span={3}>{d.description}</Descriptions.Item>
          </Descriptions>
          {d.impact.batch && <Card size="small" title="影响范围（同批次）" style={{ marginTop: 8 }}
            extra={d.impact.batch.status === 'hold' ? <Tag color="red">批次已冻结</Tag> : <Tag color="green">批次未冻结</Tag>}>
            <Row gutter={12}>
              <Col span={14}><Table<any> size="small" rowKey="customer_id" dataSource={d.impact.customers} pagination={false} columns={[
                { title: '收货客户', dataIndex: 'customer_name', render: (v, r) => <Space>{v}{r.is_complainant && <Tag color="red">投诉方</Tag>}</Space> },
                { title: '联系人', render: (_, r) => `${r.contact ?? ''} ${r.phone ?? ''}` },
                { title: '净发货量', dataIndex: 'qty', render: (v) => <Qty v={v} /> }, { title: '次数', dataIndex: 'shipments' }]} /></Col>
              <Col span={10}><Table<any> size="small" rowKey="warehouse_name" dataSource={d.impact.stock} pagination={false}
                locale={{ emptyText: '无在库' }} columns={[{ title: '在库仓库', dataIndex: 'warehouse_name' }, { title: '数量', dataIndex: 'qty', render: (v) => <Qty v={v} /> }]} /></Col>
            </Row>
          </Card>}
          <Card size="small" title="调查与处理" style={{ marginTop: 12 }}>
            <Form form={upd} layout="vertical" disabled={!can('quality:write') || d.status === 'closed'}>
              <Form.Item name="root_cause" label="原因分析"><Input.TextArea rows={2} /></Form.Item>
              <Form.Item name="corrective_action" label="纠正/预防措施"><Input.TextArea rows={2} /></Form.Item>
              <Space><Form.Item name="resolution" label="处理结果"><Select style={{ width: 160 }} allowClear options={Object.entries(RES).map(([value, label]) => ({ value, label }))} /></Form.Item>
                {d.status !== 'closed' && <Button onClick={saveHandling} style={{ marginTop: 6 }}>保存</Button>}</Space>
            </Form>
            {d.resolution === 'return' && d.shipment_doc_no && <Alert type="info" showIcon title="处理结果为退货：请在原销售订单的出库单上办理销售退货（退货入库自动冲减应收）。" />}
          </Card>
          <Card size="small" style={{ marginTop: 12 }}><Attachments entityType="complaint" entityId={d.id} canWrite={can('quality:write')} title="照片 / 检测报告" /></Card>
        </>}
      </Drawer>
      <Modal open={open} onCancel={() => setOpen(false)} onOk={create} title="登记质量投诉" destroyOnHidden width={680}>
        <Form form={form} layout="vertical"><Row gutter={12}>
          <Col span={12}><Form.Item name="customer_id" label="客户" rules={[{ required: true }]}><EntitySelect kind="customers" /></Form.Item></Col>
          <Col span={12}><Form.Item name="product_id" label="商品" rules={[{ required: true }]}><EntitySelect kind="products" /></Form.Item></Col>
          <Col span={8}><Form.Item name="batch_no" label="批号"><Input /></Form.Item></Col>
          <Col span={8}><Form.Item name="shipment_id" label="出库单"><ShipmentPick customerId={cust} /></Form.Item></Col>
          <Col span={8}><Form.Item name="complaint_date" label="投诉日期"><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={12}><Form.Item name="issue_type" label="问题类型" rules={[{ required: true }]}><Select options={['含量不达标', '杂质超标', '外观/颜色异常', '包装破损/泄漏', '数量短缺', '标签/文件错误', '其他'].map((x) => ({ value: x, label: x }))} /></Form.Item></Col>
          <Col span={12}><Form.Item name="severity" label="严重度"><Select options={Object.entries(SEV).map(([value, [label]]) => ({ value, label }))} /></Form.Item></Col>
          <Col span={24}><Form.Item name="description" label="问题描述" rules={[{ required: true }]}><Input.TextArea rows={3} /></Form.Item></Col>
          <Col span={24}><Form.Item name="hold_batch" valuePropName="checked"><Checkbox>立即冻结该批次（所有仓库禁止销售出库）</Checkbox></Form.Item></Col>
        </Row></Form>
      </Modal>
    </>
  )
}

function ShipmentPick({ customerId, value, onChange }: { customerId?: number; value?: number; onChange?: (v?: number) => void }) {
  const { data } = useQuery({ queryKey: ['/sales-shipments', 'pick', customerId], enabled: !!customerId, queryFn: async () => (await http.get('/sales-shipments', { params: { page_size: 50 } })).data })
  return <Select allowClear value={value} onChange={onChange} placeholder={customerId ? '可选' : '先选客户'}
    options={(data?.items ?? []).filter((s: any) => s.customer_id === customerId).map((s: any) => ({ value: s.id, label: `${s.doc_no} ${s.biz_date}` }))} />
}

// ================================================================== compliance alerts
export function ComplianceAlerts() {
  const nav = useNavigate()
  const { data } = useQuery({ queryKey: ['/quality/alerts'], queryFn: async () => (await http.get('/quality/alerts')).data })
  const { data: stock } = useQuery({ queryKey: ['/inventory/alerts'], queryFn: async () => (await http.get('/inventory/alerts')).data })
  const items = [...(data?.items ?? []),
    ...(stock?.expiring ?? []).map((b: any) => ({ type: 'batch_expiry', level: b.days_to_expiry < 0 ? 'error' : 'warning', text: `批次 ${b.product_name} [${b.batch_no}] ${b.days_to_expiry < 0 ? '已过期' : `${b.days_to_expiry}天后到期`}，在库 ${Number(b.stock_qty)}${b.unit}`, link: `/inventory/trace?product_id=${b.product_id}&batch_no=${encodeURIComponent(b.batch_no)}` })),
    ...(stock?.held ?? []).map((b: any) => ({ type: 'batch_hold', level: 'warning', text: `批次 ${b.product_name} [${b.batch_no}] 冻结中：${b.hold_reason}`, link: '/inventory/batches?status=hold' }))]
  const LBL: Record<string, string> = { qualification: '资质证照', sds: 'SDS 复审', sds_missing: '缺少 SDS', coa_missing: '缺少 COA', complaint: '质量投诉', logistics_cert: '运输资质', batch_expiry: '批次效期', batch_hold: '批次冻结' }
  const [f, setF] = useState('')
  const shown = items.filter((a) => !f || a.type === f).sort((a, b) => (a.level === 'error' ? 0 : a.level === 'warning' ? 1 : 2) - (b.level === 'error' ? 0 : b.level === 'warning' ? 1 : 2))
  return (
    <>
      <PageHeader title="合规预警" sub={<span className="muted small">证照到期、SDS/COA 缺失、批次效期与冻结、未关闭的质量投诉</span>} />
      <Card size="small">
        <Space wrap style={{ marginBottom: 10 }}>
          <Tag.CheckableTag checked={!f} onChange={() => setF('')}>全部（{items.length}）</Tag.CheckableTag>
          {Object.entries(LBL).map(([k, v]) => { const n = items.filter((a) => a.type === k).length; return n ? <Tag.CheckableTag key={k} checked={f === k} onChange={() => setF(k)}>{v}（{n}）</Tag.CheckableTag> : null })}
        </Space>
        {shown.length === 0 ? <Empty description="暂无预警" /> : shown.map((a, i) => (
          <div key={i} className="simple-item alert-item" onClick={() => nav(a.link)}>
            <Space><ExclamationCircleOutlined style={{ color: a.level === 'error' ? '#dc2626' : a.level === 'warning' ? '#d97706' : '#64748b' }} /><Tag>{LBL[a.type]}</Tag>{a.text}</Space>
          </div>))}
      </Card>
    </>
  )
}
