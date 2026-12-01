import { Button, Checkbox, Skeleton, Space } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { http, notifyError } from '../api/client'
import { useCan } from '../store/auth'

/** Printable Chinese document (A4). Same data as the server PDF (/api/print/{type}/{id}/pdf). */
export default function PrintPage() {
  const { type, id } = useParams()
  const can = useCan()
  const [withPrice, setWithPrice] = useState(type !== 'delivery_note')
  const { data: d, isLoading } = useQuery({ queryKey: ['/print', type, id, withPrice], queryFn: async () => (await http.get(`/print/${type}/${id}`, { params: { with_price: withPrice } })).data })
  const pdf = async () => {
    try {
      const r = await http.get(`/print/${type}/${id}/pdf`, { params: { with_price: withPrice }, responseType: 'blob' })
      const a = document.createElement('a'); a.href = URL.createObjectURL(r.data); a.download = `${d.title.replace(/\s/g, '')}_${d.doc_no}.pdf`; a.click()
    } catch (e) { notifyError(e) }
  }
  if (isLoading || !d) return <Skeleton active style={{ padding: 24 }} />
  const c = d.company
  return (
    <div className="print-wrap">
      <Space className="no-print print-toolbar">
        <Button type="primary" onClick={() => window.print()}>打印</Button>
        <Button onClick={pdf}>下载 PDF</Button>
        {type === 'delivery_note' && can('sales:price') && <Checkbox checked={withPrice} onChange={(e) => setWithPrice(e.target.checked)}>显示价格（客户联）</Checkbox>}
      </Space>
      <div className="print-sheet">
        <div className="ps-company">{c.name}</div>
        <div className="ps-title">{d.title}</div>
        <div className="ps-sub">{[c.address, c.phone && `电话 ${c.phone}`, c.tax_no && `税号 ${c.tax_no}`].filter(Boolean).join('　')}</div>
        <div className="ps-head">
          <div>
            <div><b>{d.party_label}：</b>{d.party.name}</div>
            <div>联系人：{d.party.contact ?? ''} {d.party.phone ?? ''}</div>
            <div>地址：{d.party.address ?? ''}</div>
          </div>
          <div>
            <div><b>单号：</b><span className="mono">{d.doc_no}</span></div>
            {d.meta.filter((m: any) => m[1]).map((m: any) => <div key={m[0]}>{m[0]}：{m[1]}</div>)}
          </div>
        </div>
        <table className="ps-table">
          <thead><tr>{d.columns.map((col: any) => <th key={col.key}>{col.label}</th>)}</tr></thead>
          <tbody>{d.rows.map((r: any, i: number) => <tr key={i}>{d.columns.map((col: any) => <td key={col.key} className={`a-${col.align}`}>{r[col.key]}{col.key === 'name' && r.hazardous ? ' ⚠危' : ''}</td>)}</tr>)}</tbody>
        </table>
        {d.totals.length > 0 && <div className="ps-totals">{d.totals.map((t: any) => <span key={t[0]}>{t[0]}：<b>{t[1]}</b></span>)}</div>}
        {d.notes.map((n: string) => <div key={n} className="ps-note">注：{n}</div>)}
        <div className="ps-sign">{d.signatures.map((s: string) => <div key={s}>{s}：<span className="ps-line" /></div>)}</div>
      </div>
    </div>
  )
}
