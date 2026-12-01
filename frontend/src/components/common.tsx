import { Tag, Typography } from 'antd'
import type { ReactNode } from 'react'
import { fmt, fmtQty, cmp } from '../utils/decimal'
import { ORDER_STATUS } from '../utils/labels'

export const StatusTag = ({ status }: { status: string }) => {
  const s = ORDER_STATUS[status] ?? { label: status, color: 'default' }
  return <Tag color={s.color} className="status-tag">{s.label}</Tag>
}

export const Money = ({ v, strong, color }: { v?: string | null; strong?: boolean; color?: boolean }) => {
  if (v === undefined || v === null) return <span className="muted">-</span>
  const neg = cmp(v, '0') < 0
  const cls = ['num', color && neg ? 'neg' : ''].join(' ')
  return <span className={cls} style={{ fontWeight: strong ? 600 : undefined }}>¥{fmt(v)}</span>
}

export const Qty = ({ v, unit }: { v?: string | null; unit?: string | null }) => (
  <span className="num">{fmtQty(v)}{unit ? <span className="unit"> {unit}</span> : null}</span>
)

export const Pct = ({ v }: { v?: string | number | null }) => {
  if (v === null || v === undefined) return <span className="muted">-</span>
  const n = Number(v) * 100
  return <span className={`num ${n < 0 ? 'neg' : ''}`}>{n.toFixed(2)}%</span>
}

export function PageHeader({ title, sub, extra, back }: { title: ReactNode; sub?: ReactNode; extra?: ReactNode; back?: ReactNode }) {
  return (
    <div className="page-header">
      <div className="page-header-left">
        {back}
        <Typography.Title level={4} style={{ margin: 0 }}>{title}</Typography.Title>
        {sub && <span className="page-sub">{sub}</span>}
      </div>
      <div className="page-header-extra">{extra}</div>
    </div>
  )
}

/** Package conversion hint for chemical goods: 1000 kg -> 40 桶 (25kg/桶) */
export function packageHint(qty?: string | null, size?: string | null, pkgUnit?: string | null) {
  if (!qty || !size || !pkgUnit || Number(size) <= 0) return null
  const n = Number(qty) / Number(size)
  const s = Number.isInteger(n) ? String(n) : n.toFixed(2)
  return `≈ ${s} ${pkgUnit}`
}
