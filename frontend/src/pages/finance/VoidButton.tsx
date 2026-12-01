import { Button, Input, Modal, message } from 'antd'
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { http, notifyError } from '../../api/client'
import { useCan } from '../../store/auth'

/** 作废 with a mandatory reason. Shown only to users with finance:void. */
export function VoidButton({ url, label, warning, perm = 'finance:void', size }: { url: string; label: string; warning?: string; perm?: string; size?: 'small' }) {
  const can = useCan()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  if (!can(perm)) return null
  const submit = async () => {
    if (!reason.trim()) return message.error('请填写作废原因')
    setBusy(true)
    try { await http.post(url, { reason: reason.trim() }); message.success('已作废'); setOpen(false); qc.invalidateQueries() } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  return (
    <>
      <Button danger size={size} onClick={(e) => { e.stopPropagation(); setReason(''); setOpen(true) }}>{label}</Button>
      <Modal open={open} title={label} onCancel={() => setOpen(false)} onOk={submit} confirmLoading={busy} okText="确认作废" okButtonProps={{ danger: true }} destroyOnHidden>
        {warning && <p className="muted">{warning}</p>}
        <p>作废后单据保留可查，但不再计入余额，且不可恢复。</p>
        <Input.TextArea rows={3} maxLength={300} placeholder="作废原因（必填），如：录错金额、重复登记、银行退票" value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
      </Modal>
    </>
  )
}
