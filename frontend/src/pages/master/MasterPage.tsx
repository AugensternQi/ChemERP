import { PlusOutlined, UploadOutlined } from '@ant-design/icons'
import { Button, Col, DatePicker, Drawer, Form, Input, InputNumber, Row, Select, Space, Switch, Tag, Upload, message, Modal } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { http, notifyError } from '../../api/client'
import { PageHeader } from '../../components/common'
import { ListPage } from '../../components/ListPage'
import { useCan } from '../../store/auth'
import { dayjs } from '../../utils/date'
import { ImportButton } from '../../components/ImportWizard'
import { EntitySelect } from '../../components/EntitySelect'

export interface Field {
  name: string
  label: string
  type?: 'text' | 'decimal' | 'int' | 'select' | 'switch' | 'date' | 'textarea' | 'user' | 'category' | 'provider' | 'supplier'
  required?: boolean
  span?: number
  options?: { value: any; label: string }[]
  placeholder?: string
  perm?: string
  pattern?: RegExp
  patternMsg?: string
  addon?: string
}

interface Props {
  title: string
  url: string
  tableKey: string
  writePerm: string
  columns: ColumnsType<any>
  fields: Field[]
  defaults?: Record<string, any>
  searchPlaceholder?: string
  exportName?: string
  importable?: boolean
  importType?: string
  drawerWidth?: number
}

/** Form.Item injects id/value/onChange/checked into its child; they must be forwarded to the control. */
function FieldInput({ f, ...rest }: { f: Field } & Record<string, any>) {
  const { data: users } = useQuery({ queryKey: ['users'], queryFn: async () => (await http.get('/users')).data, enabled: f.type === 'user' })
  const { data: cats } = useQuery({ queryKey: ['/product-categories', 'all'], queryFn: async () => (await http.get('/product-categories', { params: { page_size: 200 } })).data, enabled: f.type === 'category' })
  const { data: provs } = useQuery({ queryKey: ['/logistics-providers', 'all'], queryFn: async () => (await http.get('/logistics-providers', { params: { page_size: 200 } })).data, enabled: f.type === 'provider' })
  switch (f.type) {
    case 'provider': return <Select {...rest} allowClear options={provs?.items.map((c: any) => ({ value: c.id, label: c.name }))} />
    case 'supplier': return <EntitySelect kind="suppliers" allowClear {...rest} />
    case 'decimal': return <Input {...rest} inputMode="decimal" placeholder={f.placeholder} suffix={f.addon} />
    case 'int': return <InputNumber {...rest} style={{ width: '100%' }} min={0} precision={0} suffix={f.addon} />
    case 'select': return <Select {...rest} options={f.options} allowClear placeholder={f.placeholder} />
    case 'switch': return <Switch {...rest} />
    case 'date': return <DatePicker {...rest} style={{ width: '100%' }} />
    case 'textarea': return <Input.TextArea {...rest} rows={2} />
    case 'user': return <Select {...rest} allowClear showSearch={{ optionFilterProp: 'label' }} options={users?.items.filter((u: any) => u.role === 'sales' || u.role === 'manager').map((u: any) => ({ value: u.id, label: u.display_name }))} />
    case 'category': return <Select {...rest} allowClear options={cats?.items.map((c: any) => ({ value: c.id, label: c.name }))} />
    default: return <Input {...rest} placeholder={f.placeholder} suffix={f.addon} />
  }
}

export function MasterPage(p: Props) {
  const can = useCan()
  const qc = useQueryClient()
  const [form] = Form.useForm()
  const [editing, setEditing] = useState<any | null>(null)
  const [params, setParams] = useState<Record<string, any>>({ active: undefined })
  const [sp, setSp] = useSearchParams()
  const writable = can(p.writePerm)
  const fields = p.fields.filter((f) => !f.perm || can(f.perm))

  const open = (rec: any | null) => {
    setEditing(rec ?? {})
    const v = { ...(p.defaults ?? {}), ...(rec ?? {}) }
    for (const f of fields) if (f.type === 'date' && v[f.name]) v[f.name] = dayjs(v[f.name])
    form.resetFields()
    form.setFieldsValue(v)
  }

  useEffect(() => {
    const id = sp.get('id')
    if (id) http.get(`${p.url}/${id}`).then((r) => open(r.data)).catch(notifyError)
  }, [sp.get('id')])

  const save = useMutation({
    mutationFn: async (v: any) => {
      const body: any = { ...v }
      for (const f of fields) {
        if (f.type === 'date') body[f.name] = v[f.name] ? v[f.name].format('YYYY-MM-DD') : null
        if (f.type === 'decimal' && (v[f.name] === '' || v[f.name] === undefined)) body[f.name] = null
        if (f.type !== 'switch' && body[f.name] === '') body[f.name] = null
      }
      return editing?.id ? http.put(`${p.url}/${editing.id}`, body) : http.post(p.url, body)
    },
    onSuccess: () => {
      message.success('已保存')
      setEditing(null)
      if (sp.get('id')) setSp({})
      qc.invalidateQueries({ queryKey: [p.url] })
    },
    onError: notifyError,
  })

  const setActive = async (rows: any[], active: boolean, clear: () => void) => {
    try {
      for (const r of rows) {
        const body: any = {}
        for (const f of fields) body[f.name] = r[f.name] ?? (f.type === 'switch' ? false : null)
        if (body.cas_no === null) delete body.cas_no
        await http.put(`${p.url}/${r.id}`, { ...body, is_active: active })
      }
      message.success(`已${active ? '启用' : '停用'} ${rows.length} 项`)
      clear()
      qc.invalidateQueries({ queryKey: [p.url] })
    } catch (e) { notifyError(e) }
  }

  const columns: ColumnsType<any> = [
    ...p.columns,
    ...(p.fields.some((f) => f.name === 'is_active') ? [{
      title: '状态', dataIndex: 'is_active', key: 'is_active', width: 70,
      render: (v: boolean) => (v ? <Tag color="green">启用</Tag> : <Tag>停用</Tag>),
    }] : []),
    ...(writable ? [{ title: '操作', key: 'op', width: 70, fixed: 'right' as const, render: (_: any, r: any) => <a onClick={() => open(r)}>编辑</a> }] : []),
  ]

  return (
    <>
      <PageHeader title={p.title} />
      <ListPage
        tableKey={p.tableKey}
        url={p.url}
        columns={columns}
        params={params}
        searchPlaceholder={p.searchPlaceholder}
        exportUrl={p.exportName ? `${p.url}/export` : undefined}
        exportName={p.exportName}
        onRowClick={writable ? open : undefined}
        filters={p.fields.some((f) => f.name === 'is_active') && (
          <Select style={{ width: 110 }} value={params.active ?? 'all'} onChange={(v) => setParams({ active: v === 'all' ? undefined : v })}
            options={[{ value: 'all', label: '全部状态' }, { value: true, label: '启用' }, { value: false, label: '停用' }]} />
        )}
        batchActions={writable && p.fields.some((f) => f.name === 'is_active') ? (rows, clear) => (
          <>
            <Button size="small" onClick={() => setActive(rows, true, clear)}>批量启用</Button>
            <Button size="small" onClick={() => Modal.confirm({ title: `确认停用 ${rows.length} 项？`, onOk: () => setActive(rows, false, clear) })}>批量停用</Button>
          </>
        ) : undefined}
        toolbar={
          <Space>
            {p.importable && writable && (
              <Upload accept=".xlsx" showUploadList={false} customRequest={async ({ file }) => {
                const fd = new FormData()
                fd.append('file', file as Blob)
                try {
                  const { data } = await http.post(`${p.url}/import`, fd)
                  if (data.ok) { message.success(`导入完成：新增 ${data.created}，更新 ${data.updated}`); qc.invalidateQueries({ queryKey: [p.url] }) }
                  else Modal.error({ title: '导入失败，未写入任何数据', content: <div>{data.errors.map((e: string) => <div key={e}>{e}</div>)}</div> })
                } catch (e) { notifyError(e) }
              }}>
                <Button icon={<UploadOutlined />}>导入</Button>
              </Upload>
            )}
            {p.importType && <ImportButton type={p.importType} label="导入" />}
            {writable && <Button type="primary" icon={<PlusOutlined />} onClick={() => open(null)}>新建</Button>}
          </Space>
        }
      />
      <Drawer title={editing?.id ? `编辑${p.title}` : `新建${p.title}`} open={!!editing} size={p.drawerWidth ?? 640} destroyOnHidden
        onClose={() => { setEditing(null); if (sp.get('id')) setSp({}) }}
        extra={writable && <Button type="primary" loading={save.isPending} onClick={() => form.submit()}>保存</Button>}>
        <Form form={form} layout="vertical" onFinish={(v) => save.mutate(v)} requiredMark="optional">
          <Row gutter={12}>
            {fields.map((f) => (
              <Col span={f.span ?? 12} key={f.name}>
                <Form.Item name={f.name} label={f.label} valuePropName={f.type === 'switch' ? 'checked' : 'value'}
                  rules={[
                    ...(f.required ? [{ required: true, message: `请输入${f.label}` }] : []),
                    ...(f.type === 'decimal' ? [{ pattern: /^\d+(\.\d{1,4})?$/, message: '请输入有效数字（最多4位小数）' }] : []),
                    ...(f.pattern ? [{ pattern: f.pattern, message: f.patternMsg }] : []),
                  ]}>
                  <FieldInput f={f} />
                </Form.Item>
              </Col>
            ))}
          </Row>
        </Form>
      </Drawer>
    </>
  )
}
