import { DeleteOutlined, PaperClipOutlined, UploadOutlined } from '@ant-design/icons'
import { Button, Empty, Popconfirm, Space, Upload, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { http, notifyError } from '../api/client'
import { fmtDateTime } from '../utils/date'

const ACCEPT = '.pdf,.png,.jpg,.jpeg,.webp,.xlsx,.xls,.docx,.doc,.txt,.csv'

async function openFile(a: any, inline: boolean) {
  try {
    const r = await http.get(`/attachments/${a.id}/download`, { params: { inline }, responseType: 'blob' })
    const url = URL.createObjectURL(r.data)
    if (inline) window.open(url, '_blank')
    else { const el = document.createElement('a'); el.href = url; el.download = a.file_name; el.click() }
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  } catch (e) { notifyError(e) }
}

/** Files attached to a business record (contract scans, SDS/COA, signed delivery notes...). */
export function Attachments({ entityType, entityId, category, canWrite = true, title = '附件' }:
  { entityType: string; entityId: number; category?: string; canWrite?: boolean; title?: string }) {
  const qc = useQueryClient()
  const key = ['/attachments', entityType, entityId]
  const { data } = useQuery({ queryKey: key, queryFn: async () => (await http.get('/attachments', { params: { entity_type: entityType, entity_id: entityId } })).data })
  const upload = async (file: File) => {
    const fd = new FormData()
    fd.append('entity_type', entityType); fd.append('entity_id', String(entityId)); fd.append('file', file)
    if (category) fd.append('category', category)
    try { await http.post('/attachments', fd); message.success(`已上传 ${file.name}`); qc.invalidateQueries({ queryKey: key }) } catch (e) { notifyError(e) }
    return false
  }
  const del = async (id: number) => { try { await http.delete(`/attachments/${id}`); qc.invalidateQueries({ queryKey: key }) } catch (e) { notifyError(e) } }
  const items = data?.items ?? []
  return (
    <div className="attachments">
      <Space style={{ marginBottom: 6 }}><b>{title}</b>
        {canWrite && <Upload accept={ACCEPT} showUploadList={false} beforeUpload={upload} multiple><Button size="small" icon={<UploadOutlined />}>上传</Button></Upload>}
        <span className="muted small">PDF/图片/Office，≤20MB</span></Space>
      {items.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无附件" /> : items.map((a: any) => (
        <div key={a.id} className="attach-row">
          <PaperClipOutlined /> <a onClick={() => openFile(a, true)}>{a.file_name}</a>
          <span className="muted small">{Math.ceil(a.size / 1024)} KB · {a.uploaded_by_name} · {fmtDateTime(a.created_at)}</span>
          <a className="small" onClick={() => openFile(a, false)}>下载</a>
          {canWrite && <Popconfirm title="删除该附件？" onConfirm={() => del(a.id)}><Button type="text" size="small" danger icon={<DeleteOutlined />} /></Popconfirm>}
        </div>))}
    </div>
  )
}
