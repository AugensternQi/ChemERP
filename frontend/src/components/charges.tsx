import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { Button, Input, Select, Space, Table } from 'antd'
import { newIdemKey } from '../api/client'
import { EntitySelect } from './EntitySelect'

export const CHARGE_TYPES = [{ value: 'freight', label: '运费' }, { value: 'handling', label: '装卸费' }, { value: 'other', label: '其他' }]
export const moneyOk = (v: string) => /^\d+(\.\d{1,2})?$/.test(v) && Number(v) > 0

export interface ChargeRow { k: string; charge_type: string; amount: string; supplier_id?: number; allocate_by?: string; remark?: string }

/** Payable charges (we pay a carrier / supplier). allocate = show amount/qty allocation (receipts). */
export function PayableCharges({ value, onChange, allocate, payeeLabel, title, hint }: {
  value: ChargeRow[]; onChange: (v: ChargeRow[]) => void; allocate?: boolean; payeeLabel: string; title: string; hint: string
}) {
  const up = (k: string, p: Partial<ChargeRow>) => onChange(value.map((c) => (c.k === k ? { ...c, ...p } : c)))
  return (
    <div className="charges-box">
      <Space style={{ marginBottom: 6 }} wrap>
        <b>{title}</b><span className="muted small">{hint}</span>
        <Button size="small" icon={<PlusOutlined />} onClick={() => onChange([...value, { k: newIdemKey(), charge_type: 'freight', amount: '', allocate_by: 'amount' }])}>添加费用</Button>
      </Space>
      {value.length > 0 && (
        <Table<ChargeRow> size="small" rowKey="k" pagination={false} dataSource={value} columns={[
          { title: '类型', width: 110, render: (_, c) => <Select size="small" style={{ width: 100 }} value={c.charge_type} onChange={(v) => up(c.k, { charge_type: v })} options={CHARGE_TYPES} /> },
          { title: '金额（含税）', width: 140, render: (_, c) => <Input size="small" prefix="¥" value={c.amount} status={c.amount && !moneyOk(c.amount) ? 'error' : undefined} onChange={(e) => up(c.k, { amount: e.target.value.trim() })} /> },
          { title: payeeLabel, render: (_, c) => <EntitySelect kind="suppliers" size="small" allowClear style={{ width: 240 }} value={c.supplier_id} onChange={(id) => up(c.k, { supplier_id: id })} /> },
          ...(allocate ? [{ title: '分摊方式', width: 130, render: (_: any, c: ChargeRow) => <Select size="small" style={{ width: 110 }} value={c.allocate_by} onChange={(v) => up(c.k, { allocate_by: v })}
            options={[{ value: 'amount', label: '按金额' }, { value: 'qty', label: '按数量' }]} /> }] : []),
          { title: '', width: 40, render: (_, c) => <Button type="text" size="small" danger icon={<DeleteOutlined />} onClick={() => onChange(value.filter((x) => x.k !== c.k))} /> },
        ]} />
      )}
    </div>
  )
}

/** Charges billed to the customer (freight income, separate receivable). */
export function CustomerCharges({ value, onChange }: { value: ChargeRow[]; onChange: (v: ChargeRow[]) => void }) {
  const up = (k: string, p: Partial<ChargeRow>) => onChange(value.map((c) => (c.k === k ? { ...c, ...p } : c)))
  return (
    <div className="charges-box">
      <Space style={{ marginBottom: 6 }} wrap>
        <b>向客户收取</b><span className="muted small">如送货运费，生成单独的应收（可开票），计入运费收入，不计入货款</span>
        <Button size="small" icon={<PlusOutlined />} onClick={() => onChange([...value, { k: newIdemKey(), charge_type: 'freight', amount: '' }])}>添加收费</Button>
      </Space>
      {value.length > 0 && (
        <Table<ChargeRow> size="small" rowKey="k" pagination={false} dataSource={value} columns={[
          { title: '类型', width: 110, render: (_, c) => <Select size="small" style={{ width: 100 }} value={c.charge_type} onChange={(v) => up(c.k, { charge_type: v })} options={CHARGE_TYPES} /> },
          { title: '金额（含税）', width: 140, render: (_, c) => <Input size="small" prefix="¥" value={c.amount} status={c.amount && !moneyOk(c.amount) ? 'error' : undefined} onChange={(e) => up(c.k, { amount: e.target.value.trim() })} /> },
          { title: '说明', render: (_, c) => <Input size="small" value={c.remark} onChange={(e) => up(c.k, { remark: e.target.value })} /> },
          { title: '', width: 40, render: (_, c) => <Button type="text" size="small" danger icon={<DeleteOutlined />} onClick={() => onChange(value.filter((x) => x.k !== c.k))} /> },
        ]} />
      )}
    </div>
  )
}

export const payablePayload = (cs: ChargeRow[]) => cs.filter((c) => c.amount).map((c) => ({ charge_type: c.charge_type, amount: c.amount, supplier_id: c.supplier_id, allocate_by: c.allocate_by ?? 'amount' }))
export const customerPayload = (cs: ChargeRow[]) => cs.filter((c) => c.amount).map((c) => ({ charge_type: c.charge_type, amount: c.amount, remark: c.remark }))
export const chargesValid = (cs: ChargeRow[]) => cs.filter((c) => c.amount).every((c) => moneyOk(c.amount))
