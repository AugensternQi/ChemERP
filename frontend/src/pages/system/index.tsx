import { PlusOutlined } from '@ant-design/icons'
import { Button, Card, Drawer, Form, Input, Select, Switch, Table, Tag, message, InputNumber } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, useEffect } from 'react'
import { http, notifyError } from '../../api/client'
import { ListPage } from '../../components/ListPage'
import { PageHeader } from '../../components/common'
import { fmtDateTime } from '../../utils/date'
import { ROLE_COLORS } from '../../utils/labels'

export function Users() {
  const qc = useQueryClient()
  const [form] = Form.useForm()
  const [editing, setEditing] = useState<any>(null)
  const { data, isLoading } = useQuery({ queryKey: ['users'], queryFn: async () => (await http.get('/users')).data })
  const roleLabel = Object.fromEntries((data?.roles ?? []).map((r: any) => [r.value, r.label]))
  const open = (u: any) => { setEditing(u); form.resetFields(); form.setFieldsValue(u.id ? u : { role: 'sales', is_active: true }) }
  const save = async (v: any) => {
    try {
      if (editing.id) await http.put(`/users/${editing.id}`, { ...v, username: editing.username })
      else await http.post('/users', v)
      message.success('已保存'); setEditing(null); qc.invalidateQueries({ queryKey: ['users'] })
    } catch (e) { notifyError(e) }
  }
  return (
    <>
      <PageHeader title="用户与权限" extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => open({})}>新建用户</Button>} />
      <Card size="small">
        <Table<any> size="small" rowKey="id" loading={isLoading} dataSource={data?.items} pagination={false} onRow={(r) => ({ onClick: () => open(r), style: { cursor: 'pointer' } })} columns={[
          { title: '用户名', dataIndex: 'username' }, { title: '姓名', dataIndex: 'display_name' },
          { title: '角色', dataIndex: 'role', render: (v) => <Tag color={ROLE_COLORS[v]}>{roleLabel[v]}</Tag> },
          { title: '电话', dataIndex: 'phone' },
          { title: '状态', dataIndex: 'is_active', render: (v) => (v ? <Tag color="green">启用</Tag> : <Tag>停用</Tag>) },
          { title: '创建时间', dataIndex: 'created_at', render: fmtDateTime },
        ]} />
      </Card>
      <Card size="small" title="角色说明（V0.1 预置角色）" style={{ marginTop: 12 }}>
        <ul className="role-help">
          <li><Tag color="magenta">系统管理员</Tag>全部权限，含用户管理与系统参数</li>
          <li><Tag color="purple">总经理</Tag>全部业务权限：审核订单、查看成本利润、超信用额度审核</li>
          <li><Tag color="blue">销售员</Tag>客户与销售订单（仅本人订单），查看库存；不可见成本与利润</li>
          <li><Tag color="cyan">采购员</Tag>商品、供应商、采购订单，可见采购成本；不可审核</li>
          <li><Tag color="gold">仓管员</Tag>收货入库、出库发货、退货、库存调整；不可见成本</li>
          <li><Tag color="green">财务</Tag>应收应付、收付款与核销、对账、操作日志</li>
        </ul>
      </Card>
      <Drawer open={!!editing} onClose={() => setEditing(null)} title={editing?.id ? '编辑用户' : '新建用户'} size={420}
        extra={<Button type="primary" onClick={() => form.submit()}>保存</Button>}>
        <Form form={form} layout="vertical" onFinish={save}>
          <Form.Item name="username" label="用户名" rules={[{ required: true, pattern: /^[A-Za-z0-9_.-]{2,50}$/, message: '2-50位字母数字' }]}><Input disabled={!!editing?.id} /></Form.Item>
          <Form.Item name="display_name" label="姓名" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="role" label="角色" rules={[{ required: true }]}><Select options={data?.roles} /></Form.Item>
          <Form.Item name="phone" label="电话"><Input /></Form.Item>
          <Form.Item name="password" label={editing?.id ? '重置密码（留空不修改）' : '初始密码'} rules={[{ required: !editing?.id, min: 6, message: '至少6位' }]}><Input.Password /></Form.Item>
          <Form.Item name="is_active" label="启用" valuePropName="checked"><Switch /></Form.Item>
        </Form>
      </Drawer>
    </>
  )
}

export function AuditLogs() {
  return (
    <>
      <PageHeader title="操作日志" sub={<span className="muted small">记录所有新建、修改、审核、过账操作</span>} />
      <ListPage tableKey="audit" url="/audit-logs" searchPlaceholder="摘要 / 单号 / 操作人" pageSize={50} columns={[
        { title: '时间', dataIndex: 'created_at', key: 'created_at', width: 150, render: fmtDateTime },
        { title: '操作人', dataIndex: 'user_name', key: 'user_name', width: 110 },
        { title: '动作', dataIndex: 'action', key: 'action', width: 110, render: (v) => <Tag variant="filled">{v}</Tag> },
        { title: '对象', dataIndex: 'entity_type', key: 'entity_type', width: 150 },
        { title: '单号', dataIndex: 'doc_no', key: 'doc_no', width: 150, render: (v) => v && <span className="mono">{v}</span> },
        { title: '摘要', dataIndex: 'summary', key: 'summary' },
        { title: '变更明细', dataIndex: 'detail', key: 'detail', render: (v) => v && <code className="small">{Object.entries(v).map(([k, x]: any) => `${k}: ${Array.isArray(x) ? `${x[0]} → ${x[1]}` : x}`).join('；')}</code> },
      ]} />
    </>
  )
}

export function Settings() {
  const [form] = Form.useForm()
  const { data } = useQuery({ queryKey: ['settings'], queryFn: async () => (await http.get('/settings')).data })
  useEffect(() => { if (data) form.setFieldsValue({ company_name: data.company_name, tol: Number(data.over_delivery_tolerance) * 100, margin: Number(data.low_margin_threshold) * 100 }) }, [data])
  const save = async (v: any) => {
    try {
      await http.put('/settings', { company_name: v.company_name, over_delivery_tolerance: (v.tol / 100).toFixed(4), low_margin_threshold: (v.margin / 100).toFixed(4) })
      message.success('已保存')
    } catch (e) { notifyError(e) }
  }
  return (
    <>
      <PageHeader title="系统参数" />
      <Card size="small" style={{ maxWidth: 560 }}>
        <Form form={form} layout="vertical" onFinish={save}>
          <Form.Item name="company_name" label="公司名称" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="tol" label="出入库允许超订单数量比例" extra="化工品按实际过磅数量结算，通常允许小幅超量（暂定 5%，待客户确认）"><InputNumber min={0} max={50} suffix="%" style={{ width: 160 }} /></Form.Item>
          <Form.Item name="margin" label="低毛利预警阈值" extra="订单预计或实际毛利率低于该值时提示"><InputNumber min={0} max={99} suffix="%" style={{ width: 160 }} /></Form.Item>
          <Button type="primary" htmlType="submit">保存</Button>
        </Form>
      </Card>
    </>
  )
}
