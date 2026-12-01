import { Select, Space, Tag, type SelectProps } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useState, useEffect } from 'react'
import { http, type Page } from '../api/client'

type Kind = 'products' | 'customers' | 'suppliers' | 'warehouses' | 'finance-accounts'

interface Props extends Omit<SelectProps, 'options' | 'onChange'> {
  kind: Kind
  value?: number | null
  onChange?: (id: number, item: any) => void
  /** item preloaded for display when editing */
  initialItem?: any
}

function useDebounced<T>(v: T, ms = 250) {
  const [d, setD] = useState(v)
  useEffect(() => {
    const t = setTimeout(() => setD(v), ms)
    return () => clearTimeout(t)
  }, [v, ms])
  return d
}

/** Fast remote-search selector. Products match name, code, alias, CAS and spec. */
export function EntitySelect({ kind, value, onChange, initialItem, ...rest }: Props) {
  const [q, setQ] = useState('')
  const dq = useDebounced(q)
  const { data, isFetching } = useQuery({
    queryKey: [kind, 'select', dq],
    queryFn: async () => (await http.get<Page<any>>(`/${kind}`, { params: { q: dq || undefined, active: true, page_size: 30 } })).data,
    staleTime: 30_000,
  })
  const items = [...(data?.items ?? [])]
  if (initialItem && !items.some((i) => i.id === initialItem.id)) items.unshift(initialItem)
  const options = items.map((it) => ({
    value: it.id,
    item: it,
    label: kind === 'products' ? `${it.code ?? ''} ${it.name ?? it.product_name ?? ''}` : it.name,
    render:
      kind === 'products' ? (
        <div className="opt-product">
          <Space size={6}>
            <b>{it.name}</b>
            {it.grade && <Tag variant="filled">{it.grade}</Tag>}
            {it.spec && <span className="muted">{it.spec}</span>}
          </Space>
          <div className="muted small">
            {it.code}{it.cas_no ? ` · CAS ${it.cas_no}` : ''}{it.brand ? ` · ${it.brand}` : ''}
            {it.stock_qty !== undefined ? ` · 库存 ${Number(it.stock_qty).toLocaleString()} ${it.base_unit}` : ''}
          </div>
        </div>
      ) : (
        <div>
          <span>{it.name}</span> {it.code && <span className="muted small">{it.code}</span>}
        </div>
      ),
  }))
  return (
    <Select
      showSearch={{ filterOption: false, onSearch: setQ }}
      value={value ?? undefined}
      loading={isFetching}
      placeholder={{ products: '搜索商品名称/编码/CAS', customers: '选择客户', suppliers: '选择供应商', warehouses: '选择仓库', 'finance-accounts': '选择账户' }[kind]}
      options={options}
      optionRender={(o) => (o.data as any).render}
      onChange={(id, opt: any) => onChange?.(id as number, opt?.item)}
      popupMatchSelectWidth={kind === 'products' ? 420 : true}
      {...rest}
    />
  )
}
