import { LockOutlined, ShopOutlined, UserOutlined } from '@ant-design/icons'
import { Alert, Button, Form, Input } from 'antd'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { errorText, http } from '../api/client'
import { LogoMark } from '../components/Logo'
import { useAuth } from '../store/auth'

export default function Login() {
  const setAuth = useAuth((s) => s.setAuth)
  const lastTenant = useAuth((s) => s.lastTenant)
  const nav = useNavigate()
  const [err, setErr] = useState<string>()
  const [loading, setLoading] = useState(false)

  const submit = async (v: any) => {
    setLoading(true)
    setErr(undefined)
    try {
      const { data } = await http.post('/auth/login', v)
      setAuth(data.token, data.user)
      nav(data.user.permissions.includes('dashboard:view') ? '/' : '/inventory', { replace: true })
    } catch (e) {
      setErr(errorText(e))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="login-page">
      <div className="login-brand">
        <div className="login-brand-inner">
          <LogoMark size={52} />
          <h1>ChemERP 化贸云</h1>
          <p>面向化工原料贸易与分销企业的进销存与结算平台</p>
          <ul>
            <li>批次级库存与成本追溯</li>
            <li>订单 → 出入库 → 应收应付 全链路闭环</li>
            <li>订单毛利、信用额度、账龄一目了然</li>
          </ul>
        </div>
        <svg className="login-hex" viewBox="0 0 200 200" aria-hidden>
          {[0, 1, 2].map((i) => (
            <path key={i} d="M100 20l69 40v80l-69 40-69-40V60z" fill="none" stroke="rgba(255,255,255,.08)" strokeWidth="2"
              transform={`translate(${i * 40 - 40} ${i * 25 - 20}) scale(${1 + i * 0.25})`} />
          ))}
        </svg>
      </div>
      <div className="login-form-wrap">
        <div className="login-card">
          <h2>登录</h2>
          <p className="muted">请输入企业编码与账号</p>
          {err && <Alert type="error" showIcon title={err} style={{ marginBottom: 16 }} />}
          <Form layout="vertical" onFinish={submit} initialValues={{ tenant_code: lastTenant }} size="large">
            <Form.Item name="tenant_code" label="企业编码" rules={[{ required: true, message: '请输入企业编码' }]}>
              <Input prefix={<ShopOutlined />} autoComplete="organization" />
            </Form.Item>
            <Form.Item name="username" label="用户名" rules={[{ required: true, message: '请输入用户名' }]}>
              <Input prefix={<UserOutlined />} autoFocus autoComplete="username" />
            </Form.Item>
            <Form.Item name="password" label="密码" rules={[{ required: true, message: '请输入密码' }]}>
              <Input.Password prefix={<LockOutlined />} autoComplete="current-password" />
            </Form.Item>
            <Button type="primary" htmlType="submit" block loading={loading}>登录</Button>
          </Form>
          <div className="login-demo muted small">演示环境：企业编码 demo，账号 admin / boss / sales1 / buyer / wh / fin，密码 demo1234</div>
        </div>
      </div>
    </div>
  )
}
