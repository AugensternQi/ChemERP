import axios, { AxiosError } from 'axios'
import { message } from 'antd'
import { useAuth } from '../store/auth'

export const http = axios.create({ baseURL: '/api', timeout: 30000 })

http.interceptors.request.use((cfg) => {
  const t = useAuth.getState().token
  if (t) cfg.headers.Authorization = `Bearer ${t}`
  return cfg
})

export function errorText(e: unknown): string {
  const err = e as AxiosError<any>
  const d = err?.response?.data?.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d) && d.length) {
    const first = d[0]
    const loc = Array.isArray(first.loc) ? first.loc.filter((x: any) => x !== 'body').join('.') : ''
    return `参数错误 ${loc}：${first.msg}`
  }
  if (err?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  if (!err?.response) return '无法连接服务器'
  return `请求失败（${err.response.status}）`
}

http.interceptors.response.use(
  (r) => r,
  (e: AxiosError) => {
    if (e.response?.status === 401 && !e.config?.url?.includes('/auth/login')) {
      useAuth.getState().logout()
      if (!location.pathname.startsWith('/login')) location.href = '/login'
    }
    return Promise.reject(e)
  },
)

export const notifyError = (e: unknown) => message.error(errorText(e))

export const newIdemKey = () =>
  (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`).replace(/-/g, '')

export interface Page<T> {
  items: T[]
  total: number
}

export async function download(url: string, params: Record<string, any>, filename: string) {
  try {
    const r = await http.get(url, { params, responseType: 'blob' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(r.data)
    a.download = filename
    a.click()
    URL.revokeObjectURL(a.href)
  } catch (e) {
    notifyError(e)
  }
}
