import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { App as AntApp, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import App from './App'
import './styles.css'
import './utils/date'

const qc = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 10_000 } } })

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConfigProvider locale={zhCN} theme={{
      token: { colorPrimary: '#0b6e75', colorInfo: '#0b6e75', borderRadius: 6, fontSize: 13, controlHeight: 30,
        fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", Roboto, sans-serif' },
      components: {
        Layout: { siderBg: '#0f1d2b', headerBg: '#ffffff', bodyBg: '#f3f5f7' },
        Menu: { darkItemBg: '#0f1d2b', darkSubMenuItemBg: '#0b1621', darkItemSelectedBg: '#0b6e75', itemHeight: 38 },
        Table: { headerBg: '#f7f9fa', cellPaddingBlockSM: 6 },
        Card: { headerFontSize: 14 },
      },
    }}>
      <AntApp>
        <QueryClientProvider client={qc}>
          <BrowserRouter>
            <App />
          </BrowserRouter>
        </QueryClientProvider>
      </AntApp>
    </ConfigProvider>
  </StrictMode>,
)
