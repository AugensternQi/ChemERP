import { Space, Tag, Tooltip } from 'antd'
import { WarningFilled } from '@ant-design/icons'
import { Money, Qty } from '../../components/common'
import { cmp } from '../../utils/decimal'
import { fmtDate, dayjs } from '../../utils/date'
import { ACCOUNT_TYPES } from '../../utils/labels'
import { MasterPage } from './MasterPage'
import { useState } from 'react'
import { UnitsEditor } from '../../components/units'
import { useCan } from '../../store/auth'

function ProductUnitsCell({ product }: { product: any }) {
  const [open, setOpen] = useState(false)
  const can = useCan()
  return (
    <span onClick={(e) => e.stopPropagation()}>
      {(product.units ?? []).map((u: any) => <Tag key={u.unit} variant="filled" title={u.base ? '基本单位' : `1${u.unit}=${Number(u.factor)}${product.base_unit}`}>{u.unit}</Tag>)}
      {can('product:write') && <a className="small" onClick={() => setOpen(true)}>换算</a>}
      <UnitsEditor product={product} open={open} onClose={() => setOpen(false)} />
    </span>
  )
}

export function Products() {
  return (
    <MasterPage title="商品" url="/products" tableKey="products" writePerm="product:write" exportName="商品资料.xlsx" importable
      searchPlaceholder="名称 / 编码 / 别名 / CAS / 规格" drawerWidth={720}
      defaults={{ base_unit: 'kg', tax_rate: '0.13', is_active: true, is_hazardous: false }}
      columns={[
        { title: '编码', dataIndex: 'code', key: 'code', width: 100, sorter: true, fixed: 'left' },
        { title: '商品名称', dataIndex: 'name', key: 'name', sorter: true, render: (v, r) => (
          <Space size={4}>{v}{r.is_hazardous && <Tooltip title="危险化学品（待客户确认目录）"><Tag color="red" variant="filled">危</Tag></Tooltip>}</Space>) },
        { title: '别名', dataIndex: 'alias', key: 'alias' },
        { title: 'CAS号', dataIndex: 'cas_no', key: 'cas_no', render: (v) => v && <span className="mono">{v}</span> },
        { title: '分类', dataIndex: 'category_name', key: 'category_name' },
        { title: '品牌/厂家', dataIndex: 'brand', key: 'brand' },
        { title: '等级', dataIndex: 'grade', key: 'grade' },
        { title: '规格', dataIndex: 'spec', key: 'spec' },
        { title: '含量', dataIndex: 'purity', key: 'purity' },
        { title: '单位', key: 'units', render: (_, r) => <ProductUnitsCell product={r} /> },
        { title: '参考进价', dataIndex: 'purchase_price', key: 'purchase_price', align: 'right', render: (v) => v && <Money v={v} /> },
        { title: '参考售价', dataIndex: 'sale_price', key: 'sale_price', align: 'right', render: (v) => v && <Money v={v} /> },
        { title: '当前库存', dataIndex: 'stock_qty', key: 'stock_qty', align: 'right', render: (v, r) => (
          <span className={r.min_stock && cmp(v, r.min_stock) < 0 ? 'neg' : ''}><Qty v={v} unit={r.base_unit} /></span>) },
      ]}
      fields={[
        { name: 'code', label: '商品编码', required: true, span: 8 },
        { name: 'name', label: '商品名称', required: true, span: 16 },
        { name: 'alias', label: '别名/俗称', placeholder: '多个用逗号分隔', span: 16 },
        { name: 'cas_no', label: 'CAS号', placeholder: '如 64-19-7', span: 8, pattern: /^\d{2,7}-\d{2}-\d$/, patternMsg: 'CAS号格式不正确' },
        { name: 'category_id', label: '分类', type: 'category', span: 8 },
        { name: 'brand', label: '品牌/厂家', span: 8 },
        { name: 'grade', label: '等级', span: 8, placeholder: '工业级/试剂级/电子级' },
        { name: 'spec', label: '规格型号', span: 8 },
        { name: 'purity', label: '含量/纯度', span: 8, placeholder: '≥99.5%' },
        { name: 'shelf_life_days', label: '保质期', type: 'int', span: 8, addon: '天' },
        { name: 'base_unit', label: '基本单位', required: true, span: 8, placeholder: 'kg / 吨 / L' },
        { name: 'package_unit', label: '包装单位', span: 8, placeholder: '桶 / 袋 / 吨桶' },
        { name: 'package_size', label: '每包装数量', type: 'decimal', span: 8, placeholder: '如 25' },
        { name: 'purchase_price', label: '参考进价（含税）', type: 'decimal', span: 8, perm: 'cost:view' },
        { name: 'sale_price', label: '参考售价（含税）', type: 'decimal', span: 8 },
        { name: 'tax_rate', label: '税率', type: 'decimal', span: 8, placeholder: '0.13' },
        { name: 'min_stock', label: '安全库存', type: 'decimal', span: 8 },
        { name: 'is_hazardous', label: '危化品', type: 'switch', span: 8 },
        { name: 'is_active', label: '启用', type: 'switch', span: 8 },
        { name: 'remark', label: '备注', type: 'textarea', span: 24 },
      ]} />
  )
}

export function Customers() {
  return (
    <MasterPage title="客户" url="/customers" tableKey="customers" writePerm="customer:write" exportName="客户资料.xlsx" importType="customers"
      searchPlaceholder="名称 / 编码 / 联系人 / 电话" defaults={{ payment_terms_days: 30, credit_limit: '0', is_active: true }}
      columns={[
        { title: '编码', dataIndex: 'code', key: 'code', width: 90, sorter: true, fixed: 'left' },
        { title: '客户名称', dataIndex: 'name', key: 'name', sorter: true },
        { title: '联系人', dataIndex: 'contact_name', key: 'contact_name' },
        { title: '电话', dataIndex: 'phone', key: 'phone' },
        { title: '业务员', dataIndex: 'salesperson_name', key: 'salesperson_name' },
        { title: '账期', dataIndex: 'payment_terms_days', key: 'payment_terms_days', render: (v) => `${v}天` },
        { title: '信用额度', dataIndex: 'credit_limit', key: 'credit_limit', align: 'right', render: (v) => (cmp(v, 0) > 0 ? <Money v={v} /> : <span className="muted">不限</span>) },
        { title: '应收余额', dataIndex: 'receivable', key: 'receivable', align: 'right', render: (v) => v !== undefined && <Money v={v} color /> },
      ]}
      fields={[
        { name: 'code', label: '客户编码', required: true, span: 8 },
        { name: 'name', label: '客户名称', required: true, span: 16 },
        { name: 'short_name', label: '简称', span: 8 },
        { name: 'contact_name', label: '联系人', span: 8 },
        { name: 'phone', label: '电话', span: 8 },
        { name: 'address', label: '地址', span: 24 },
        { name: 'delivery_address', label: '默认收货地址', span: 24 },
        { name: 'salesperson_id', label: '业务员', type: 'user', span: 8 },
        { name: 'payment_terms_days', label: '账期', type: 'int', span: 8, addon: '天' },
        { name: 'credit_limit', label: '信用额度（0=不限）', type: 'decimal', span: 8 },
        { name: 'invoice_title', label: '开票抬头', span: 12 },
        { name: 'tax_no', label: '税号', span: 12 },
        { name: 'bank_name', label: '开户行', span: 12 },
        { name: 'bank_account', label: '银行账号', span: 12 },
        { name: 'is_active', label: '启用', type: 'switch', span: 8 },
        { name: 'remark', label: '备注', type: 'textarea', span: 24 },
      ]} />
  )
}

export function Suppliers() {
  return (
    <MasterPage title="供应商" url="/suppliers" tableKey="suppliers" writePerm="supplier:write" exportName="供应商资料.xlsx" importType="suppliers"
      defaults={{ payment_terms_days: 30, is_active: true }}
      columns={[
        { title: '编码', dataIndex: 'code', key: 'code', width: 90, sorter: true, fixed: 'left' },
        { title: '供应商名称', dataIndex: 'name', key: 'name', sorter: true },
        { title: '联系人', dataIndex: 'contact_name', key: 'contact_name' },
        { title: '电话', dataIndex: 'phone', key: 'phone' },
        { title: '账期', dataIndex: 'payment_terms_days', key: 'payment_terms_days', render: (v) => `${v}天` },
        { title: '资质证照', dataIndex: 'license_no', key: 'license_no' },
        { title: '证照到期', dataIndex: 'license_expiry', key: 'license_expiry', render: (v) => {
          if (!v) return '-'
          const days = dayjs(v).diff(dayjs(), 'day')
          return <span className={days < 0 ? 'neg' : days < 60 ? 'warn-text' : ''}>{fmtDate(v)}{days < 60 && <WarningFilled style={{ marginLeft: 4 }} />}</span>
        } },
        { title: '应付余额', dataIndex: 'payable', key: 'payable', align: 'right', render: (v) => v !== undefined && <Money v={v} color /> },
      ]}
      fields={[
        { name: 'code', label: '供应商编码', required: true, span: 8 },
        { name: 'name', label: '供应商名称', required: true, span: 16 },
        { name: 'short_name', label: '简称', span: 8 },
        { name: 'contact_name', label: '联系人', span: 8 },
        { name: 'phone', label: '电话', span: 8 },
        { name: 'address', label: '地址', span: 24 },
        { name: 'payment_terms_days', label: '账期', type: 'int', span: 8, addon: '天' },
        { name: 'license_no', label: '资质证照号', span: 8 },
        { name: 'license_expiry', label: '证照到期日', type: 'date', span: 8 },
        { name: 'tax_no', label: '税号', span: 8 },
        { name: 'bank_name', label: '开户行', span: 8 },
        { name: 'bank_account', label: '银行账号', span: 8 },
        { name: 'is_active', label: '启用', type: 'switch', span: 8 },
        { name: 'remark', label: '备注', type: 'textarea', span: 24 },
      ]} />
  )
}

export function Warehouses() {
  return (
    <MasterPage title="仓库" url="/warehouses" tableKey="warehouses" writePerm="warehouse:write" defaults={{ is_active: true }}
      columns={[
        { title: '编码', dataIndex: 'code', key: 'code', width: 90 },
        { title: '仓库名称', dataIndex: 'name', key: 'name' },
        { title: '地址', dataIndex: 'address', key: 'address' },
        { title: '仓管员', dataIndex: 'keeper', key: 'keeper' },
      ]}
      fields={[
        { name: 'code', label: '仓库编码', required: true },
        { name: 'name', label: '仓库名称', required: true },
        { name: 'address', label: '地址', span: 24 },
        { name: 'keeper', label: '仓管员' },
        { name: 'is_active', label: '启用', type: 'switch' },
      ]} />
  )
}

export function Accounts() {
  return (
    <MasterPage title="资金账户" url="/finance-accounts" tableKey="accounts" writePerm="account:write" importType="opening_cash"
      defaults={{ account_type: 'bank', opening_balance: '0', is_active: true }}
      columns={[
        { title: '账户名称', dataIndex: 'name', key: 'name' },
        { title: '类型', dataIndex: 'account_type', key: 'account_type', render: (v) => ACCOUNT_TYPES[v] },
        { title: '开户行', dataIndex: 'bank_name', key: 'bank_name' },
        { title: '账号', dataIndex: 'account_no', key: 'account_no', render: (v) => v && <span className="mono">{v}</span> },
        { title: '期初余额', dataIndex: 'opening_balance', key: 'opening_balance', align: 'right', render: (v) => <Money v={v} /> },
        { title: '当前余额', dataIndex: 'balance', key: 'balance', align: 'right', render: (v) => <Money v={v} strong /> },
      ]}
      fields={[
        { name: 'name', label: '账户名称', required: true },
        { name: 'account_type', label: '类型', type: 'select', options: Object.entries(ACCOUNT_TYPES).map(([value, label]) => ({ value, label })) },
        { name: 'bank_name', label: '开户行' },
        { name: 'account_no', label: '账号' },
        { name: 'opening_balance', label: '期初余额', type: 'decimal' },
        { name: 'is_active', label: '启用', type: 'switch' },
      ]} />
  )
}
