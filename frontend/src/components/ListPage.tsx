import { SettingOutlined, ReloadOutlined, DownloadOutlined, SearchOutlined } from '@ant-design/icons'
import { Button, Checkbox, Input, Popover, Space, Table, Tooltip, type TableProps } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { useState, useEffect, useRef, type ReactNode } from 'react'
import { http, download, type Page } from '../api/client'
import { useUi } from '../store/auth'

export interface ListPageProps<T> {
  tableKey: string
  url: string
  columns: ColumnsType<T>
  params?: Record<string, any>
  searchPlaceholder?: string
  filters?: ReactNode
  toolbar?: ReactNode
  exportUrl?: string
  exportName?: string
  rowKey?: string
  onRowClick?: (r: T) => void
  batchActions?: (selected: T[], clear: () => void) => ReactNode
  pageSize?: number
  summary?: TableProps<T>['summary']
}

const NO_HIDDEN: string[] = []

/** Standard data table: search, server pagination & sorting, column settings, export, batch selection. */
export function ListPage<T extends Record<string, any>>(p: ListPageProps<T>) {
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(p.pageSize ?? 20)
  const [sort, setSort] = useState<{ field?: string; order?: string }>({})
  const [selected, setSelected] = useState<T[]>([])
  const hidden = useUi((s) => s.columnPrefs[p.tableKey]) ?? NO_HIDDEN
  const setColumns = useUi((s) => s.setColumns)
  const searchRef = useRef<any>(null)

  useEffect(() => setPage(1), [JSON.stringify(p.params)])
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.key === '/' && !(e.target as HTMLElement).closest('input,textarea,[contenteditable]')) {
        e.preventDefault()
        searchRef.current?.focus()
      }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [])

  const params = { q: q || undefined, page, page_size: pageSize, sort: sort.field, order: sort.order, ...p.params }
  const { data, isFetching, refetch, error } = useQuery({
    queryKey: [p.url, params],
    queryFn: async () => (await http.get<Page<T>>(p.url, { params })).data,
    placeholderData: keepPreviousData,
  })

  const cols = p.columns.filter((c: any) => !hidden.includes(String(c.key ?? c.dataIndex)))
  const settings = (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 360, overflow: 'auto' }}>
      {p.columns.map((c: any) => {
        const k = String(c.key ?? c.dataIndex)
        return (
          <Checkbox key={k} checked={!hidden.includes(k)} disabled={c.fixed === 'left'}
            onChange={(e) => setColumns(p.tableKey, e.target.checked ? hidden.filter((h) => h !== k) : [...hidden, k])}>
            {typeof c.title === 'string' ? c.title : k}
          </Checkbox>
        )
      })}
      <Button size="small" type="link" onClick={() => setColumns(p.tableKey, [])}>恢复默认</Button>
    </div>
  )

  return (
    <div className="list-page">
      <div className="toolbar">
        <Space wrap>
          <Input.Search ref={searchRef} allowClear placeholder={(p.searchPlaceholder ?? '搜索') + '（按 / 聚焦）'}
            style={{ width: 280 }} prefix={<SearchOutlined className="muted" />}
            onSearch={(v) => { setQ(v.trim()); setPage(1) }} />
          {p.filters}
        </Space>
        <Space>
          {p.batchActions && selected.length > 0 && (
            <Space className="batch-bar">
              <span className="muted">已选 {selected.length} 项</span>
              {p.batchActions(selected, () => setSelected([]))}
            </Space>
          )}
          {p.toolbar}
          {p.exportUrl && (
            <Tooltip title="导出 Excel">
              <Button icon={<DownloadOutlined />} onClick={() => download(p.exportUrl!, { q: q || undefined, ...p.params }, p.exportName ?? '导出.xlsx')} />
            </Tooltip>
          )}
          <Tooltip title="刷新"><Button icon={<ReloadOutlined />} onClick={() => refetch()} /></Tooltip>
          <Popover content={settings} title="显示列" trigger="click" placement="bottomRight">
            <Tooltip title="列设置"><Button icon={<SettingOutlined />} /></Tooltip>
          </Popover>
        </Space>
      </div>
      <Table<T>
        size="small"
        rowKey={p.rowKey ?? 'id'}
        columns={cols}
        dataSource={data?.items}
        loading={isFetching}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: error ? '加载失败，请刷新重试' : '暂无数据' }}
        rowSelection={p.batchActions ? { selectedRowKeys: selected.map((s) => s[p.rowKey ?? 'id']), onChange: (_, rows) => setSelected(rows) } : undefined}
        onRow={p.onRowClick ? (r) => ({ onClick: (e) => { if (!(e.target as HTMLElement).closest('button,a,.ant-checkbox-wrapper')) p.onRowClick!(r) }, style: { cursor: 'pointer' } }) : undefined}
        onChange={(_, __, s: any) => setSort(s?.order ? { field: s.field, order: s.order === 'ascend' ? 'asc' : 'desc' } : {})}
        pagination={{
          current: page, pageSize, total: data?.total, showSizeChanger: true, pageSizeOptions: [20, 50, 100],
          showTotal: (t) => `共 ${t} 条`, onChange: (pg, ps) => { setPage(pg); setPageSize(ps) },
        }}
        summary={p.summary}
      />
    </div>
  )
}
