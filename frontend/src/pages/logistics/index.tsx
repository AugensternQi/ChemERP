import { Alert, Button, Card, Descriptions, Drawer, Form, Input, Modal, Segmented, Select, Space, Table, Tag, Timeline, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { http, notifyError } from '../../api/client'
import { Attachments } from '../../components/Attachments'
import { ListPage } from '../../components/ListPage'
import { PageHeader, Qty } from '../../components/common'
import { useCan } from '../../store/auth'

import { fmtDate, fmtDateTime } from '../../utils/date'
import { MasterPage } from '../master/MasterPage'

const expiryTag = (v?: string) => {
  if (!v) return null
  const days = Math.floor((new Date(v).getTime() - Date.now()) / 86400000)
  return <Space>{fmtDate(v)}{days < 0 ? <Tag color="red">已过期</Tag> : days <= 60 ? <Tag color="orange">{days}天到期</Tag> : null}</Space>
}

export function Providers() {
  return <MasterPage title="物流商" url="/logistics-providers" tableKey="lp" writePerm="logistics:write" defaults={{ is_active: true }}
    columns={[
      { title: '名称', dataIndex: 'name', key: 'name' }, { title: '联系人', dataIndex: 'contact_name', key: 'c' }, { title: '电话', dataIndex: 'phone', key: 'p' },
      { title: '危货运输许可证', dataIndex: 'hazmat_license_no', key: 'l' }, { title: '许可证有效期', dataIndex: 'license_expiry', key: 'e', render: expiryTag },
    ]}
    fields={[{ name: 'name', label: '名称', required: true }, { name: 'supplier_id', label: '结算供应商（运费应付）', type: 'supplier' },
      { name: 'contact_name', label: '联系人' }, { name: 'phone', label: '电话' }, { name: 'hazmat_license_no', label: '道路危险货物运输许可证号' },
      { name: 'license_expiry', label: '许可证有效期', type: 'date' }, { name: 'remark', label: '备注', type: 'textarea', span: 24 }, { name: 'is_active', label: '启用', type: 'switch' }]} />
}

export function Vehicles() {
  return <MasterPage title="车辆" url="/vehicles" tableKey="veh" writePerm="logistics:write" defaults={{ is_active: true, is_hazmat: false }}
    columns={[
      { title: '车牌号', dataIndex: 'plate_no', key: 'plate_no' }, { title: '物流商', dataIndex: 'provider_name', key: 'pn' },
      { title: '车型', dataIndex: 'vehicle_type', key: 'vt' }, { title: '危化品车辆', dataIndex: 'is_hazmat', key: 'h', render: (v) => (v ? <Tag color="red">是</Tag> : '否') },
      { title: '载重(kg)', dataIndex: 'capacity_kg', key: 'cap', render: (v) => <Qty v={v} /> }, { title: '道路运输证有效期', dataIndex: 'permit_expiry', key: 'pe', render: expiryTag },
    ]}
    fields={[{ name: 'plate_no', label: '车牌号', required: true }, { name: 'provider_id', label: '所属物流商', type: 'provider' },
      { name: 'vehicle_type', label: '车型', type: 'select', options: ['槽罐车', '厢式货车', '危化品厢式车', '平板车'].map((x) => ({ value: x, label: x })) },
      { name: 'is_hazmat', label: '危化品运输车辆', type: 'switch' }, { name: 'capacity_kg', label: '核定载重(kg)', type: 'decimal' },
      { name: 'permit_expiry', label: '道路运输证有效期', type: 'date' }, { name: 'remark', label: '备注', span: 24 }, { name: 'is_active', label: '启用', type: 'switch' }]} />
}

export function Drivers() {
  return <MasterPage title="司机" url="/drivers" tableKey="drv" writePerm="logistics:write" defaults={{ is_active: true }}
    columns={[
      { title: '姓名', dataIndex: 'name', key: 'name' }, { title: '物流商', dataIndex: 'provider_name', key: 'pn' }, { title: '电话', dataIndex: 'phone', key: 'p' },
      { title: '从业资格证', dataIndex: 'qualification_no', key: 'q' }, { title: '资格证有效期', dataIndex: 'qualification_expiry', key: 'qe', render: expiryTag },
    ]}
    fields={[{ name: 'name', label: '姓名', required: true }, { name: 'provider_id', label: '所属物流商', type: 'provider' }, { name: 'phone', label: '电话' },
      { name: 'qualification_no', label: '危货从业资格证号' }, { name: 'qualification_expiry', label: '资格证有效期', type: 'date' },
      { name: 'remark', label: '备注', span: 24 }, { name: 'is_active', label: '启用', type: 'switch' }]} />
}

const DS: Record<string, string> = { pending: 'default', in_transit: 'blue', delivered: 'green', exception: 'red' }

function useMaster(url: string) {
  return useQuery({ queryKey: [url, 'all'], queryFn: async () => (await http.get(url, { params: { page_size: 200, active: true } })).data })
}

/** Create / edit the delivery (运单) of a shipment. */
export function DeliveryModal({ shipment, delivery, open, onClose }: { shipment?: any; delivery?: any; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const [form] = Form.useForm()
  const provs = useMaster('/logistics-providers'), vehs = useMaster('/vehicles'), drvs = useMaster('/drivers')
  const prov = Form.useWatch('provider_id', form)
  const submit = async () => {
    const v = await form.validateFields()
    try {
      if (delivery) await http.put(`/deliveries/${delivery.id}`, v)
      else await http.post(`/sales-shipments/${shipment.id}/delivery`, v)
      message.success('运单已保存'); qc.invalidateQueries(); onClose()
    } catch (e) { notifyError(e) }
  }
  return (
    <Modal open={open} onCancel={onClose} onOk={submit} title={delivery ? `修改运单 ${delivery.doc_no}` : `安排运输 · 出库单 ${shipment?.doc_no}`} destroyOnHidden
      afterOpenChange={(o) => o && form.setFieldsValue(delivery ?? {})}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title="危险化学品必须安排危化品车辆；证照过期的物流商、车辆、司机不能派车。" />
      <Form form={form} layout="vertical">
        <Form.Item name="provider_id" label="物流商"><Select allowClear options={provs.data?.items.map((p: any) => ({ value: p.id, label: p.name }))} /></Form.Item>
        <Form.Item name="vehicle_id" label="车辆"><Select allowClear showSearch={{ optionFilterProp: 'label' }} options={vehs.data?.items.filter((x: any) => !prov || !x.provider_id || x.provider_id === prov).map((x: any) => ({ value: x.id, label: `${x.plate_no}${x.is_hazmat ? '（危化品车）' : ''}` }))} /></Form.Item>
        <Form.Item name="driver_id" label="司机"><Select allowClear options={drvs.data?.items.filter((x: any) => !prov || !x.provider_id || x.provider_id === prov).map((x: any) => ({ value: x.id, label: `${x.name} ${x.phone ?? ''}` }))} /></Form.Item>
        <Form.Item name="tracking_no" label="物流单号"><Input /></Form.Item>
        <Form.Item name="remark" label="备注"><Input /></Form.Item>
      </Form>
    </Modal>
  )
}

export function DeliveryDetail({ id, onClose }: { id: number | null; onClose: () => void }) {
  const can = useCan()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [edit, setEdit] = useState(false)
  const [signOpen, setSignOpen] = useState(false)
  const [signed, setSigned] = useState<Record<number, string>>({})
  const [signer, setSigner] = useState('')
  const [podRemark, setPodRemark] = useState('')
  const { data: d } = useQuery({ queryKey: ['/deliveries', id], enabled: !!id, queryFn: async () => (await http.get(`/deliveries/${id}`)).data })
  const track = (status: string) => {
    let loc = '', note = ''
    Modal.confirm({ title: status === 'in_transit' ? '更新运输状态' : '登记运输异常', content: <Space direction="vertical" style={{ width: '100%' }}>
      <Input placeholder="当前位置" onChange={(e) => { loc = e.target.value }} /><Input placeholder={status === 'exception' ? '异常说明（必填）' : '说明'} onChange={(e) => { note = e.target.value }} /></Space>,
    onOk: async () => { try { await http.post(`/deliveries/${id}/track`, { status, location: loc, note }); qc.invalidateQueries() } catch (e) { notifyError(e); throw e } } })
  }
  const sign = async () => {
    try {
      await http.post(`/deliveries/${id}/sign`, { signed_by: signer, remark: podRemark,
        lines: Object.entries(signed).filter(([, v]) => v !== '').map(([k, v]) => ({ shipment_line_id: Number(k), signed_qty: v })) })
      message.success('已签收'); setSignOpen(false); qc.invalidateQueries()
    } catch (e) { notifyError(e) }
  }
  return (
    <Drawer open={!!id && !!d} onClose={onClose} size={860} title={d && <Space>运单 <span className="mono">{d.doc_no}</span><Tag color={DS[d.status]}>{d.status_label}</Tag>{d.has_variance && <Tag color="orange">签收差异</Tag>}</Space>}
      extra={d && <Space>
        <Button onClick={() => window.open(`/print/delivery_note/${d.shipment_id}`, '_blank')}>打印送货单</Button>
        {can('sales:ship') && ['pending', 'exception'].includes(d.status) && <Button onClick={() => setEdit(true)}>修改承运</Button>}
        {can('sales:ship') && d.status !== 'delivered' && <Button onClick={() => track('in_transit')}>{d.status === 'pending' ? '发车' : '更新位置'}</Button>}
        {can('sales:ship') && ['pending', 'in_transit'].includes(d.status) && <Button danger onClick={() => track('exception')}>异常</Button>}
        {can('sales:ship') && d.status !== 'delivered' && <Button type="primary" onClick={() => { setSigned({}); setSigner(''); setSignOpen(true) }}>签收回单</Button>}
      </Space>}>
      {d && <>
        <Descriptions size="small" column={2}>
          <Descriptions.Item label="客户">{d.customer_name}</Descriptions.Item>
          <Descriptions.Item label="出库单"><a onClick={() => nav(`/sales/orders/${d.order_id}`)}>{d.shipment_doc_no}</a>（{d.order_doc_no}）</Descriptions.Item>
          <Descriptions.Item label="收货地址" span={2}>{d.address ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="物流商">{d.provider_name ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="车辆/司机">{[d.plate_no, d.driver_name].filter(Boolean).join(' / ') || '-'}</Descriptions.Item>
          <Descriptions.Item label="发车">{fmtDateTime(d.dispatched_at)}</Descriptions.Item>
          <Descriptions.Item label="签收">{d.delivered_at ? `${fmtDateTime(d.delivered_at)} · ${d.signed_by}` : '-'}</Descriptions.Item>
          {d.pod_remark && <Descriptions.Item label="签收备注" span={2}>{d.pod_remark}</Descriptions.Item>}
        </Descriptions>
        {d.has_variance && <Alert type="warning" showIcon style={{ margin: '8px 0' }} title="签收数量与结算数量不一致。出库单已过账不可修改，请视情况办理销售退货或与客户协商。" />}
        <Table<any> size="small" rowKey="shipment_line_id" dataSource={d.lines} pagination={false} columns={[
          { title: '商品', dataIndex: 'product_name' }, { title: '批号', dataIndex: 'batch_no' },
          { title: '实发', render: (_, l) => <Qty v={l.qty} unit={l.unit} /> }, { title: '结算', render: (_, l) => <Qty v={l.settle_qty} /> },
          { title: '签收', render: (_, l) => l.signed_qty == null ? '-' : <span className={l.variance ? 'warn-text' : ''}><Qty v={l.signed_qty} /></span> },
        ]} />
        <Card size="small" title="跟踪记录" style={{ marginTop: 12 }}>
          <Timeline items={d.events.map((e: any) => ({ color: e.status === 'exception' ? 'red' : e.status === 'delivered' ? 'green' : 'blue',
            content: <Space wrap><span>{fmtDateTime(e.created_at)}</span><Tag>{e.status_label}</Tag>{e.location}<span className="muted">{e.note}</span><span className="muted small">{e.created_by_name}</span></Space> }))} />
        </Card>
        <Card size="small" style={{ marginTop: 12 }}><Attachments entityType="delivery" entityId={d.id} category="pod" canWrite={can('sales:ship')} title="签收回单（拍照/扫描）" /></Card>
        <DeliveryModal delivery={d} open={edit} onClose={() => setEdit(false)} />
        <Modal open={signOpen} onCancel={() => setSignOpen(false)} onOk={sign} title="签收回单" okText="确认签收" destroyOnHidden>
          <Form layout="vertical">
            <Form.Item label="签收人" required><Input value={signer} onChange={(e) => setSigner(e.target.value)} /></Form.Item>
            <Form.Item label="实际签收数量（留空 = 等于结算数量）">
              {d.lines.map((l: any) => <Space key={l.shipment_line_id} style={{ display: 'flex', marginBottom: 6 }}>
                <span style={{ width: 200, display: 'inline-block' }}>{l.product_name} [{l.batch_no || '-'}] 结算 {Number(l.settle_qty)}</span>
                <Input style={{ width: 140 }} placeholder={String(Number(l.settle_qty))} suffix={l.unit} value={signed[l.shipment_line_id] ?? ''}
                  onChange={(e) => setSigned((s) => ({ ...s, [l.shipment_line_id]: e.target.value.trim() }))} /></Space>)}
            </Form.Item>
            <Form.Item label="备注"><Input value={podRemark} onChange={(e) => setPodRemark(e.target.value)} placeholder="如：一桶外包装破损" /></Form.Item>
          </Form>
        </Modal>
      </>}
    </Drawer>
  )
}

export function Deliveries() {
  const [sp, setSp] = useSearchParams()
  const [status, setStatus] = useState('')
  const id = sp.get('id') ? Number(sp.get('id')) : null
  return (
    <>
      <PageHeader title="发货跟踪" sub={<span className="muted small">运单状态、在途跟踪与签收回单；签收差异不会修改已过账出库单</span>} />
      <ListPage tableKey="deliveries" url="/deliveries" searchPlaceholder="运单号 / 出库单 / 客户 / 物流单号" params={{ status: status || undefined }} onRowClick={(r: any) => setSp({ id: String(r.id) })}
        filters={<Segmented value={status} onChange={(v) => setStatus(v as string)} options={[{ value: '', label: '全部' }, { value: 'pending', label: '待发运' }, { value: 'in_transit', label: '运输中' }, { value: 'delivered', label: '已签收' }, { value: 'exception', label: '异常' }, { value: 'variance', label: '签收差异' }]} />}
        columns={[
          { title: '运单号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <a className="mono">{v}</a> },
          { title: '出库单', dataIndex: 'shipment_doc_no', key: 's', render: (v) => <span className="mono">{v}</span> },
          { title: '发货日期', dataIndex: 'shipment_date', key: 'd' },
          { title: '客户', dataIndex: 'customer_name', key: 'c' },
          { title: '物流商', dataIndex: 'provider_name', key: 'p' },
          { title: '车辆', dataIndex: 'plate_no', key: 'v' },
          { title: '状态', dataIndex: 'status', key: 'st', render: (v, r: any) => <Space><Tag color={DS[v]}>{r.status_label}</Tag>{r.has_variance && <Tag color="orange">差异</Tag>}</Space> },
          { title: '签收', key: 'sg', render: (_, r: any) => (r.delivered_at ? `${fmtDateTime(r.delivered_at)} ${r.signed_by}` : '-') },
        ]} />
      <DeliveryDetail id={id} onClose={() => setSp({})} />
    </>
  )
}

/** Shows / creates the delivery of a shipment (used in order detail). */
export function ShipmentDeliveryLink({ shipment }: { shipment: any }) {
  const can = useCan()
  const [open, setOpen] = useState(false)
  const [detail, setDetail] = useState<number | null>(null)
  const { data } = useQuery({ queryKey: ['/deliveries', 'by-shipment', shipment.id], queryFn: async () => (await http.get(`/sales-shipments/${shipment.id}/delivery`)).data })
  return <>
    {data ? <a onClick={() => setDetail(data.id)}><Tag color={DS[data.status]}>{data.status_label}</Tag></a>
      : can('sales:ship') ? <a onClick={() => setOpen(true)}>安排运输</a> : null}
    <DeliveryModal shipment={shipment} open={open} onClose={() => setOpen(false)} />
    <DeliveryDetail id={detail} onClose={() => setDetail(null)} />
  </>
}
