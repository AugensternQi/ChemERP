import { DownloadOutlined } from '@ant-design/icons'
import { Button, Card, Col, Row, Space, Tag } from 'antd'
import { useNavigate } from 'react-router-dom'
import { download } from '../../api/client'
import { IMPORT_TYPES, ImportButton } from '../../components/ImportWizard'
import { ListPage } from '../../components/ListPage'
import { Money, PageHeader } from '../../components/common'
import { useCan } from '../../store/auth'
import { fmtDateTime } from '../../utils/date'

const STEPS = [
  { type: 'customers', title: '1. 客户资料', desc: '编码、名称、联系人、账期、信用额度、业务员' },
  { type: 'suppliers', title: '2. 供应商资料', desc: '编码、名称、账期、资质证照及到期日' },
  { type: 'opening_stock', title: '3. 期初库存', desc: '仓库 + 商品 + 批号的数量和成本，自动生成期初库存调整单' },
  { type: 'opening_cash', title: '4. 期初资金账户', desc: '银行/现金账户及启用日余额' },
]

export default function DataImports() {
  const nav = useNavigate()
  const can = useCan()
  return (
    <>
      <PageHeader title="数据导入" sub={<span className="muted small">从原系统（如管家婆）迁移数据。建议按顺序导入：商品 → 客户/供应商 → 期初库存 → 期初资金 → 期初应收应付</span>} />
      <Row gutter={[12, 12]}>
        {STEPS.map((s) => (
          <Col xs={24} md={12} xl={6} key={s.type}>
            <Card size="small" title={s.title} className="import-card">
              <p className="muted small" style={{ minHeight: 36 }}>{s.desc}</p>
              <Space>
                <ImportButton type={s.type} label="导入" />
                <Button type="link" icon={<DownloadOutlined />} onClick={() => download(`/imports/${s.type}/template`, {}, `${IMPORT_TYPES[s.type].label}导入模板.xlsx`)}>模板</Button>
              </Space>
            </Card>
          </Col>
        ))}
        <Col xs={24} md={12} xl={6}>
          <Card size="small" title="5. 期初应收应付" className="import-card">
            <p className="muted small" style={{ minHeight: 36 }}>原系统未结的销售/采购单据或每家单位的期初余额</p>
            <Button disabled={!can('finance:opening')} onClick={() => nav('/finance/opening')}>前往导入</Button>
          </Card>
        </Col>
        <Col xs={24} md={12} xl={6}>
          <Card size="small" title="商品资料" className="import-card">
            <p className="muted small" style={{ minHeight: 36 }}>在“基础资料 → 商品”页面使用导入按钮</p>
            <Button onClick={() => nav('/products')}>前往商品</Button>
          </Card>
        </Col>
      </Row>
      <Card size="small" title="导入记录" style={{ marginTop: 12 }}>
        <ListPage tableKey="import-history" url="/imports" columns={[
          { title: '批次号', dataIndex: 'doc_no', key: 'doc_no', render: (v) => <span className="mono">{v}</span> },
          { title: '类型', dataIndex: 'type_label', key: 'type', render: (v) => <Tag>{v}</Tag> },
          { title: '文件', dataIndex: 'source', key: 'source' },
          { title: '行数', dataIndex: 'row_count', key: 'row_count' },
          { title: '新增', dataIndex: 'created_count', key: 'created_count' },
          { title: '更新', dataIndex: 'updated_count', key: 'updated_count' },
          { title: '跳过', dataIndex: 'skipped_count', key: 'skipped_count' },
          { title: '金额', dataIndex: 'total_amount', key: 'total_amount', align: 'right', render: (v) => (v != null ? <Money v={v} /> : '-') },
          { title: '生成单据', dataIndex: 'ref_doc_no', key: 'ref', render: (v) => v && <span className="mono small">{v}</span> },
          { title: '操作人', dataIndex: 'created_by_name', key: 'user' },
          { title: '时间', dataIndex: 'created_at', key: 'created_at', render: fmtDateTime },
        ]} />
      </Card>
    </>
  )
}
