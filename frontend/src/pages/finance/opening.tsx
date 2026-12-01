import { DownloadOutlined, InboxOutlined, UploadOutlined } from '@ant-design/icons'
import { Alert, Button, Checkbox, Col, Modal, Row, Segmented, Space, Statistic, Table, Tag, Upload, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { download, http, newIdemKey, notifyError } from '../../api/client'
import { ListPage } from '../../components/ListPage'
import { Money, PageHeader } from '../../components/common'
import { useCan } from '../../store/auth'
import { cmp, fmt } from '../../utils/decimal'
import { VoidButton } from './VoidButton'

type Kind = 'AR' | 'AP'
const L = { AR: { name: '应收', party: '客户', write: 'customer:write' }, AP: { name: '应付', party: '供应商', write: 'supplier:write' } }

function ImportModal({ kind, open, onClose }: { kind: Kind; open: boolean; onClose: () => void }) {
  const K = L[kind]
  const can = useCan()
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [createMissing, setCreateMissing] = useState(false)
  const [result, setResult] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const key = useRef(newIdemKey())
  useEffect(() => { if (open) { setFile(null); setResult(null); setCreateMissing(false); key.current = newIdemKey() } }, [open])

  const send = async (dryRun: boolean) => {
    if (!file) return message.error('请先选择 Excel 文件')
    const fd = new FormData()
    fd.append('kind', kind); fd.append('dry_run', String(dryRun)); fd.append('create_missing', String(createMissing)); fd.append('file', file)
    setBusy(true)
    try {
      const { data } = await http.post('/finance/opening/import', fd, dryRun ? {} : { headers: { 'Idempotency-Key': key.current } })
      setResult(data)
      if (!dryRun && data.ok) {
        message.success(`导入完成：${data.batch.doc_no}，${data.batch.line_count} 条，合计 ¥${fmt(data.batch.total_amount)}`)
        qc.invalidateQueries()
        onClose()
      }
    } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  const s = result?.summary
  return (
    <Modal open={open} onCancel={onClose} width={980} title={`导入期初${K.name}`} destroyOnHidden
      footer={<Space>
        <Button onClick={onClose}>取消</Button>
        <Button loading={busy} disabled={!file} onClick={() => send(true)}>校验</Button>
        <Button type="primary" loading={busy} disabled={!result?.ok || !result?.dry_run} onClick={() => send(false)}>确认导入</Button>
      </Space>}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title="导入步骤：下载模板 → 按原系统的未结单据逐行填写（或每个往来单位一行“期初余额”）→ 上传校验 → 确认导入"
        description={<>金额为正表示{kind === 'AR' ? '客户欠我方' : '我方欠供应商'}；负数表示预{kind === 'AR' ? '收' : '付'}款，会自动冲抵该单位的未结单据。到期日为空时按单据日期 + 账期计算。
          全部校验通过才会写入；同一{K.party}的原单号不能重复导入。</>} />
      <Upload.Dragger accept=".xlsx" maxCount={1} beforeUpload={(f) => { setFile(f); setResult(null); return false }}
        onRemove={() => { setFile(null); setResult(null) }} fileList={file ? [{ uid: '1', name: file.name, status: 'done' } as any] : []}>
        <p className="ant-upload-drag-icon"><InboxOutlined /></p>
        <p>点击或拖拽 .xlsx 文件到此处</p>
      </Upload.Dragger>
      <Space style={{ marginTop: 8 }}>
        <Checkbox checked={createMissing} disabled={!can(K.write)} onChange={(e) => { setCreateMissing(e.target.checked); setResult(null) }}>
          自动创建系统中不存在的{K.party}（需填写名称）
        </Checkbox>
        <Button type="link" icon={<DownloadOutlined />} onClick={() => download('/finance/opening/template', { kind }, `期初${K.name}导入模板.xlsx`)}>下载模板</Button>
      </Space>
      {s && (
        <div style={{ marginTop: 12 }}>
          <Row gutter={12}>
            <Col span={4}><Statistic title="数据行" value={s.rows} /></Col>
            <Col span={4}><Statistic title="有错误" value={s.error_rows} styles={{ content: { color: s.error_rows ? '#dc2626' : undefined } }} /></Col>
            <Col span={4}><Statistic title={`${K.party}数`} value={s.parties} /></Col>
            <Col span={4}><Statistic title={`${K.name}合计`} value={fmt(s.debit)} prefix="¥" /></Col>
            <Col span={4}><Statistic title={`预${kind === 'AR' ? '收' : '付'}合计`} value={fmt(s.credit)} prefix="¥" /></Col>
            <Col span={4}><Statistic title="净额" value={fmt(s.total)} prefix="¥" /></Col>
          </Row>
          {s.new_parties?.length > 0 && <Alert type="warning" showIcon style={{ marginTop: 8 }} title={`将新建 ${s.new_parties.length} 个${K.party}：${s.new_parties.map((p: any) => `${p[0]} ${p[1]}`).join('、')}`} />}
          {result.errors?.length > 0 ? (
            <Table<any> size="small" rowKey="row" style={{ marginTop: 8 }} dataSource={result.errors} pagination={{ pageSize: 8 }}
              title={() => <span className="neg">校验未通过，未写入任何数据。请修改 Excel 后重新上传：</span>}
              columns={[{ title: 'Excel 行号', dataIndex: 'row', width: 100 }, { title: '问题', dataIndex: 'messages', render: (m: string[]) => m.join('；') }]} />
          ) : result.preview && (
            <Table<any> size="small" rowKey={(r) => `${r.party_code}-${r.ref_no}`} style={{ marginTop: 8 }} dataSource={result.preview}
              pagination={{ pageSize: 8 }} title={() => <span className="pos">校验通过，确认后导入：</span>}
              columns={[
                { title: '编码', dataIndex: 'party_code' }, { title: K.party, dataIndex: 'party_name', render: (v, r) => <>{v}{r.new_party && <Tag color="gold" style={{ marginLeft: 4 }}>新建</Tag>}</> },
                { title: '原单号', dataIndex: 'ref_no' }, { title: '单据日期', dataIndex: 'biz_date' }, { title: '到期日', dataIndex: 'due_date' },
                { title: '金额', dataIndex: 'amount', align: 'right', render: (v) => <Money v={v} color /> },
                { title: '已开票', dataIndex: 'invoiced_amount', align: 'right', render: (v) => <Money v={v} /> },
                { title: '备注', dataIndex: 'remark' },
              ]} />
          )}
        </div>
      )}
    </Modal>
  )
}

export function OpeningBalances() {
  const [sp, setSp] = useSearchParams()
  const kind = (sp.get('kind') === 'AP' ? 'AP' : 'AR') as Kind
  const K = L[kind]
  const can = useCan()
  const [open, setOpen] = useState(false)
  const { data: tot } = useQuery({ queryKey: ['/finance/opening', 'tot', kind], queryFn: async () => (await http.get('/finance/opening', { params: { kind, page_size: 1 } })).data })
  return (
    <>
      <PageHeader title="期初应收应付" sub={<span className="muted small">系统启用时从原系统结转的未结往来；导入后可正常收付款、核销、开票与对账</span>}
        extra={<Space size={16}>
          {tot && <span>有效期初{K.name} {tot.valid_count} 条，合计 <Money v={tot.valid_total} strong /></span>}
          <Segmented value={kind} onChange={(v) => setSp({ kind: v as string })} options={[{ value: 'AR', label: '期初应收' }, { value: 'AP', label: '期初应付' }]} />
        </Space>} />
      <ListPage key={kind} tableKey={`opening-${kind}`} url="/finance/opening" params={{ kind }} searchPlaceholder={`原单号 / ${K.party}`}
        toolbar={<Space>
          <Button icon={<DownloadOutlined />} onClick={() => download('/finance/opening/template', { kind }, `期初${K.name}导入模板.xlsx`)}>下载模板</Button>
          {can('finance:opening') && <Button type="primary" icon={<UploadOutlined />} onClick={() => setOpen(true)}>导入期初{K.name}</Button>}
        </Space>}
        columns={[
          { title: '原单号', dataIndex: 'ref_no', key: 'ref_no', render: (v, r) => <span className={`mono ${r.voided ? 'voided' : ''}`}>{v}</span> },
          { title: '编码', dataIndex: 'party_code', key: 'party_code' },
          { title: K.party, dataIndex: 'party_name', key: 'party_name' },
          { title: '单据日期', dataIndex: 'biz_date', key: 'biz_date' },
          { title: '到期日', dataIndex: 'due_date', key: 'due_date' },
          { title: '金额', dataIndex: 'amount', key: 'amount', align: 'right', render: (v, r) => <span className={r.voided ? 'voided' : ''}><Money v={v} strong color /></span> },
          { title: '已核销/冲抵', dataIndex: 'settled_amount', key: 'settled', align: 'right', render: (v) => <Money v={v} /> },
          { title: '未结', dataIndex: 'outstanding', key: 'outstanding', align: 'right', render: (v, r) => (r.voided ? <span className="muted">-</span> : <Money v={v} color />) },
          { title: '已开票', dataIndex: 'invoiced_amount', key: 'invoiced', align: 'right', render: (v) => (cmp(v, 0) ? <Money v={v} /> : <span className="muted">-</span>) },
          { title: '导入批次', dataIndex: 'batch_doc_no', key: 'batch', render: (v) => <span className="mono muted">{v}</span> },
          { title: '状态', key: 'status', render: (_, r) => (r.voided ? <Tag title={r.void_reason}>已作废</Tag> : <Tag color="green">有效</Tag>) },
          { title: '', key: 'op', render: (_, r) => !r.voided && cmp(r.settled_amount, 0) === 0 &&
            <VoidButton size="small" perm="finance:opening" url={`/finance/opening/${r.id}/void`} label="作废"
              warning={`作废期初 ${r.ref_no}（¥${fmt(r.amount)}）。系统将生成冲销记录，原单号可重新导入。`} /> },
        ]} />
      <ImportModal kind={kind} open={open} onClose={() => setOpen(false)} />
    </>
  )
}
