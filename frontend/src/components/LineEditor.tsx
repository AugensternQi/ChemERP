import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { Button, Input, Table } from 'antd'
import { newIdemKey } from '../api/client'
import { EntitySelect } from './EntitySelect'
import { UnitSelect } from './units'
import { Money } from './common'
import { add, mul } from '../utils/decimal'

export interface DocLine { k: string; product_id?: number; product?: any; unit?: string; qty: string; unit_price: string; remark?: string; lead_days?: string }
export const blankLine = (): DocLine => ({ k: newIdemKey(), qty: '', unit_price: '' })
const dec = (v: string) => /^\d+(\.\d{1,4})?$/.test(v)

export const linesFrom = (ls: any[]): DocLine[] => ls.map((l) => ({ k: newIdemKey(), product_id: l.product_id, unit: l.unit, qty: String(Number(l.qty)),
  unit_price: String(Number(l.unit_price ?? 0)), remark: l.remark ?? undefined, lead_days: l.lead_days != null ? String(l.lead_days) : undefined,
  product: { id: l.product_id, code: l.product_code, name: l.product_name, base_unit: l.base_unit } }))

export function linesPayload(ls: DocLine[], withLead = false): any[] | string {
  const f = ls.filter((l) => l.product_id)
  if (!f.length) return '请至少添加一行商品'
  for (const [i, l] of f.entries()) {
    if (!dec(l.qty) || Number(l.qty) <= 0) return `第${i + 1}行数量无效`
    if (l.unit_price !== '' && !dec(l.unit_price)) return `第${i + 1}行单价无效`
  }
  return f.map((l) => ({ product_id: l.product_id, unit: l.unit, qty: l.qty, unit_price: l.unit_price || '0', remark: l.remark,
    ...(withLead && l.lead_days ? { lead_days: Number(l.lead_days) } : {}) }))
}

/** Product lines with unit picker, quantity and tax-inclusive unit price. */
export function LineEditor({ value, onChange, priceLabel = '含税单价', showPrice = true, withLead = false }:
  { value: DocLine[]; onChange: (v: DocLine[]) => void; priceLabel?: string; showPrice?: boolean; withLead?: boolean }) {
  const up = (k: string, p: Partial<DocLine>) => onChange(value.map((l) => (l.k === k ? { ...l, ...p } : l)))
  const total = add(...value.map((l) => (dec(l.qty) && dec(l.unit_price) ? mul(l.qty, l.unit_price) : '0')))
  return (
    <>
      <Table<DocLine> size="small" rowKey="k" dataSource={value} pagination={false} columns={[
        { title: '商品', width: 280, render: (_, l) => <EntitySelect kind="products" style={{ width: '100%' }} value={l.product_id} initialItem={l.product}
          onChange={(id, it) => up(l.k, { product_id: id, product: it, unit: it?.base_unit })} /> },
        { title: '单位', width: 100, render: (_, l) => <UnitSelect productId={l.product_id} value={l.unit} onChange={(u) => up(l.k, { unit: u })} /> },
        { title: '数量', width: 120, render: (_, l) => <Input inputMode="decimal" value={l.qty} status={l.qty && !dec(l.qty) ? 'error' : undefined} onChange={(e) => up(l.k, { qty: e.target.value.trim() })} /> },
        ...(showPrice ? [{ title: priceLabel, width: 130, render: (_: any, l: DocLine) => <Input inputMode="decimal" prefix="¥" value={l.unit_price} status={l.unit_price && !dec(l.unit_price) ? 'error' : undefined} onChange={(e) => up(l.k, { unit_price: e.target.value.trim() })} /> },
          { title: '金额', width: 110, align: 'right' as const, render: (_: any, l: DocLine) => <Money v={dec(l.qty) && dec(l.unit_price) ? mul(l.qty, l.unit_price) : null} /> }] : []),
        ...(withLead ? [{ title: '交期(天)', width: 90, render: (_: any, l: DocLine) => <Input value={l.lead_days} onChange={(e) => up(l.k, { lead_days: e.target.value.replace(/\D/g, '') })} /> }] : []),
        { title: '备注', render: (_, l) => <Input value={l.remark} onChange={(e) => up(l.k, { remark: e.target.value })} /> },
        { title: '', width: 40, render: (_, l) => <Button type="text" danger icon={<DeleteOutlined />} onClick={() => onChange(value.filter((x) => x.k !== l.k))} /> },
      ]} />
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 8 }}>
        <Button type="dashed" icon={<PlusOutlined />} onClick={() => onChange([...value, blankLine()])}>添加商品</Button>
        {showPrice && <span>合计 <Money v={total} strong /></span>}
      </div>
    </>
  )
}
