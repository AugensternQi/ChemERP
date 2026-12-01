import { Button, Input, Modal, Select, Space, Table, Tag, message } from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { http, notifyError } from '../api/client'
import { fmtQty } from '../utils/decimal'

export interface UnitOpt { unit: string; factor: string; base?: boolean; package?: boolean }

export function useProductUnits(productId?: number, preloaded?: UnitOpt[]) {
  const { data } = useQuery({
    queryKey: ['/products/units', productId], enabled: !!productId && !preloaded,
    queryFn: async () => (await http.get(`/products/${productId}/units`)).data.items as UnitOpt[], staleTime: 60_000,
  })
  return preloaded ?? data ?? []
}

export function UnitSelect({ productId, units, value, onChange }: { productId?: number; units?: UnitOpt[]; value?: string; onChange: (u: string, factor: string) => void }) {
  const list = useProductUnits(productId, units)
  return (
    <Select size="middle" style={{ width: 92 }} value={value} disabled={!productId} popupMatchSelectWidth={180}
      onChange={(u) => onChange(u, list.find((x) => x.unit === u)?.factor ?? '1')}
      options={list.map((u) => ({ value: u.unit, label: u.unit, title: u.base ? '基本单位' : `1${u.unit} = ${fmtQty(u.factor)}${list[0]?.unit}` }))}
      optionRender={(o) => {
        const u = list.find((x) => x.unit === o.value)
        return <span>{u?.unit} <span className="muted small">{u?.base ? '基本单位' : `= ${fmtQty(u?.factor)} ${list[0]?.unit}`}</span></span>
      }} />
  )
}

/** Edit extra units of a product (base and package units are implicit). */
export function UnitsEditor({ product, open, onClose }: { product: any; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const [rows, setRows] = useState<{ unit: string; factor: string }[]>([])
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (open && product) http.get(`/products/${product.id}/units`).then((r) =>
      setRows(r.data.items.filter((u: UnitOpt) => !u.base && !u.package).map((u: UnitOpt) => ({ unit: u.unit, factor: String(Number(u.factor)) }))))
  }, [open])
  const save = async () => {
    setBusy(true)
    try {
      await http.put(`/products/${product.id}/units`, { units: rows.filter((r) => r.unit.trim()) })
      message.success('已保存'); qc.invalidateQueries(); onClose()
    } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  if (!product) return null
  return (
    <Modal open={open} onCancel={onClose} onOk={save} confirmLoading={busy} title={`单位换算 · ${product.name}`} destroyOnHidden>
      <p className="muted">基本单位 <Tag>{product.base_unit}</Tag>{product.package_unit && <>包装单位 <Tag>1{product.package_unit} = {fmtQty(product.package_size)}{product.base_unit}</Tag></>}
        库存始终按基本单位记账；下单时可选用以下单位，金额按所选单位的单价精确计算。</p>
      <Table<any> size="small" rowKey={(_, i) => String(i)} pagination={false} dataSource={rows} columns={[
        { title: '单位', render: (_, r, i) => <Input value={r.unit} placeholder="如 吨" onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, unit: e.target.value } : x)))} /> },
        { title: `= 多少 ${product.base_unit}`, render: (_, r, i) => <Input value={r.factor} placeholder="如 1000" onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, factor: e.target.value.trim() } : x)))} /> },
        { title: '', width: 40, render: (_, __, i) => <Button type="text" danger icon={<DeleteOutlined />} onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))} /> },
      ]} />
      <Space style={{ marginTop: 8 }}>
        <Button icon={<PlusOutlined />} onClick={() => setRows((rs) => [...rs, { unit: '', factor: '' }])}>添加单位</Button>
        {product.base_unit === 'kg' && !rows.some((r) => r.unit === '吨') && <Button onClick={() => setRows((rs) => [...rs, { unit: '吨', factor: '1000' }])}>+ 吨 (1000kg)</Button>}
      </Space>
    </Modal>
  )
}
