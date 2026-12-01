import { DownloadOutlined, InboxOutlined, UploadOutlined } from '@ant-design/icons'
import { Alert, Button, Col, Modal, Radio, Row, Space, Statistic, Table, Tag, Upload, message } from 'antd'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { download, http, newIdemKey, notifyError } from '../api/client'
import { useCan } from '../store/auth'
import { fmt } from '../utils/decimal'

export interface ImportTypeDef { type: string; label: string; perm: string; hint?: string; hasExisting?: boolean; money?: boolean }

export const IMPORT_TYPES: Record<string, ImportTypeDef> = {
  customers: { type: 'customers', label: '客户', perm: 'customer:write', hasExisting: true, hint: '按客户编码匹配。业务员可填用户名或姓名。' },
  suppliers: { type: 'suppliers', label: '供应商', perm: 'supplier:write', hasExisting: true, hint: '按供应商编码匹配。' },
  opening_stock: { type: 'opening_stock', label: '期初库存', perm: 'inventory:adjust', money: true,
    hint: '每行 = 仓库 + 商品 + 批号的启用日结存。数量按商品基本单位；填写单位成本或总金额（金额优先），都不填时用商品参考进价。按仓库和日期生成“期初库存”调整单。' },
  opening_cash: { type: 'opening_cash', label: '期初资金账户', perm: 'account:write', hasExisting: true, money: true,
    hint: '按账户名称匹配。账户发生收付款后期初余额将锁定。' },
}

const PREVIEW_COLS: Record<string, any[]> = {
  customers: [['action', '操作'], ['code', '编码'], ['name', '名称'], ['contact_name', '联系人'], ['phone', '电话'], ['payment_terms_days', '账期'], ['credit_limit', '信用额度']],
  suppliers: [['action', '操作'], ['code', '编码'], ['name', '名称'], ['contact_name', '联系人'], ['payment_terms_days', '账期'], ['license_expiry', '证照到期']],
  opening_stock: [['warehouse', '仓库'], ['product_code', '编码'], ['product_name', '商品'], ['batch_no', '批号'], ['qty', '数量'], ['unit', '单位'], ['unit_cost', '单位成本'], ['amount', '金额'], ['biz_date', '入库日期']],
  opening_cash: [['action', '操作'], ['name', '账户'], ['account_type', '类型'], ['bank_name', '开户行'], ['account_no', '账号'], ['opening_balance', '期初余额']],
}
const MONEY_KEYS = new Set(['amount', 'opening_balance', 'credit_limit'])

export function ImportButton({ type, label }: { type: string; label?: string }) {
  const can = useCan()
  const [open, setOpen] = useState(false)
  const def = IMPORT_TYPES[type]
  if (!can(def.perm)) return null
  return (<>
    <Button icon={<UploadOutlined />} onClick={() => setOpen(true)}>{label ?? `导入${def.label}`}</Button>
    <ImportWizard type={type} open={open} onClose={() => setOpen(false)} />
  </>)
}

export function ImportWizard({ type, open, onClose }: { type: string; open: boolean; onClose: () => void }) {
  const def = IMPORT_TYPES[type]
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [onExisting, setOnExisting] = useState('error')
  const [result, setResult] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const key = useRef(newIdemKey())
  useEffect(() => { if (open) { setFile(null); setResult(null); setOnExisting('error'); key.current = newIdemKey() } }, [open])

  const send = async (dryRun: boolean) => {
    if (!file) return message.error('请先选择 Excel 文件')
    const fd = new FormData()
    fd.append('file', file); fd.append('dry_run', String(dryRun)); fd.append('options', JSON.stringify({ on_existing: onExisting }))
    setBusy(true)
    try {
      const { data } = await http.post(`/imports/${type}`, fd, dryRun ? {} : { headers: { 'Idempotency-Key': key.current } })
      setResult(data)
      if (!dryRun && data.ok) {
        const b = data.batch
        message.success(`导入完成 ${b.doc_no}：新增 ${b.created_count}，更新 ${b.updated_count}，跳过 ${b.skipped_count}`)
        qc.invalidateQueries()
        onClose()
      }
    } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  const s = result?.summary
  const cols = PREVIEW_COLS[type].map(([k, t]: string[]) => ({
    title: t, dataIndex: k, align: MONEY_KEYS.has(k) ? 'right' as const : undefined,
    render: (v: any) => k === 'action' ? <Tag color={v === '新增' ? 'green' : v === '更新' ? 'blue' : 'default'}>{v}</Tag>
      : MONEY_KEYS.has(k) && v != null ? <span className="num">¥{fmt(v)}</span> : v,
  }))
  return (
    <Modal open={open} onCancel={onClose} width={1000} title={`导入${def.label}`} destroyOnHidden
      footer={<Space>
        <Button onClick={onClose}>取消</Button>
        <Button loading={busy} disabled={!file} onClick={() => send(true)}>校验</Button>
        <Button type="primary" loading={busy} disabled={!result?.ok || !result?.dry_run} onClick={() => send(false)}>确认导入</Button>
      </Space>}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title="下载模板 → 填写 → 上传校验 → 确认导入。全部行通过校验才会写入，任何一行有错都不会导入。"
        description={def.hint} />
      <Upload.Dragger accept=".xlsx" maxCount={1} beforeUpload={(f) => { setFile(f); setResult(null); return false }}
        onRemove={() => { setFile(null); setResult(null) }} fileList={file ? [{ uid: '1', name: file.name, status: 'done' } as any] : []}>
        <p className="ant-upload-drag-icon"><InboxOutlined /></p>
        <p>点击或拖拽 .xlsx 文件到此处</p>
      </Upload.Dragger>
      <Space style={{ marginTop: 8 }} wrap>
        {def.hasExisting && (<>
          <span>编码/名称已存在时：</span>
          <Radio.Group size="small" optionType="button" value={onExisting} onChange={(e) => { setOnExisting(e.target.value); setResult(null) }}
            options={[{ value: 'error', label: '报错' }, { value: 'update', label: '更新（空白不覆盖）' }, { value: 'skip', label: '跳过' }]} />
        </>)}
        <Button type="link" icon={<DownloadOutlined />} onClick={() => download(`/imports/${type}/template`, {}, `${def.label}导入模板.xlsx`)}>下载模板</Button>
      </Space>
      {s && (
        <div style={{ marginTop: 12 }}>
          <Row gutter={12}>
            <Col span={4}><Statistic title="数据行" value={s.rows} /></Col>
            <Col span={4}><Statistic title="有错误" value={s.error_rows} styles={{ content: { color: s.error_rows ? '#dc2626' : undefined } }} /></Col>
            {s.create !== undefined && <Col span={4}><Statistic title="新增" value={s.create} /></Col>}
            {s.update !== undefined && <Col span={4}><Statistic title="更新" value={s.update} /></Col>}
            {s.skip !== undefined && <Col span={4}><Statistic title="跳过" value={s.skip} /></Col>}
            {s.warehouses !== undefined && <Col span={4}><Statistic title="仓库 / 商品" value={`${s.warehouses} / ${s.products}`} /></Col>}
            {def.money && s.total_amount !== undefined && <Col span={6}><Statistic title={type === 'opening_stock' ? '库存总金额' : '期初余额合计'} value={fmt(s.total_amount)} prefix="¥" /></Col>}
          </Row>
          {result.errors?.length > 0 ? (
            <Table<any> size="small" rowKey="row" style={{ marginTop: 8 }} dataSource={result.errors} pagination={{ pageSize: 8 }}
              title={() => <span className="neg">校验未通过，未写入任何数据。请修改 Excel 后重新上传：</span>}
              columns={[{ title: 'Excel 行号', dataIndex: 'row', width: 100 }, { title: '问题', dataIndex: 'messages', render: (m: string[]) => m.join('；') }]} />
          ) : result.preview && (
            <Table<any> size="small" rowKey={(_, i) => String(i)} style={{ marginTop: 8 }} dataSource={result.preview} pagination={{ pageSize: 8 }}
              scroll={{ x: 'max-content' }} title={() => <span className="pos">校验通过，确认后导入：</span>} columns={cols} />
          )}
        </div>
      )}
    </Modal>
  )
}
