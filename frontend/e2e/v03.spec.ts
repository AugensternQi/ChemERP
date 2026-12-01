import { expect, test, type Page } from '@playwright/test'

async function login(page: Page, user = 'admin') {
  await page.goto('/login')
  await page.getByLabel('企业编码').fill('demo')
  await page.getByLabel('用户名').fill(user)
  await page.getByLabel('密码').fill('demo1234')
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await expect(page).not.toHaveURL(/login/)
}

async function pick(page: Page, combobox: ReturnType<Page['getByRole']>, search: string) {
  await combobox.click({ force: true })
  await page.keyboard.type(search)
  const opt = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option', { hasText: search }).first()
  await expect(opt).toBeVisible()
  const active = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option-active', { hasText: search })
  if (await active.count()) await page.keyboard.press('Enter')
  else await opt.dispatchEvent('click')  // non-searchable select: typing does not filter
}

/** Calls the API with the logged-in user's token (test data setup). */
async function api(page: Page, method: string, url: string, body?: any) {
  return page.evaluate(async ([m, u, b]) => {
    const tok = JSON.parse(localStorage.getItem('chemerp-auth')!).state.token
    const r = await fetch('/api' + u, { method: m as string, headers: { Authorization: `Bearer ${tok}`, 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined })
    if (!r.ok) throw new Error(`${m} ${u} -> ${r.status} ${await r.text()}`)
    return r.json()
  }, [method, url, body] as const)
}
const btn = (name: string) => new RegExp(name.split('').join('\\s*') + '$')  // icon buttons are named "plus 新建…"

const drawer = (page: Page) => page.locator('.ant-drawer-content-wrapper:visible')

test('sales quotation converts to a draft sales order', async ({ page }) => {
  await login(page)
  const cust = (await api(page, 'GET', '/customers?q=星河')).items[0]
  const prod = (await api(page, 'GET', '/products?q=HG-0004')).items[0]
  const q = await api(page, 'POST', '/quotations', { customer_id: cust.id, lines: [{ product_id: prod.id, unit: '吨', qty: '2', unit_price: '6300' }] })
  await api(page, 'POST', `/quotations/${q.id}/send`)
  await page.goto(`/sales/quotations?id=${q.id}`)
  const d = drawer(page)
  await expect(d).toContainText('已发送')
  await expect(d).toContainText('¥12,600.00')
  await d.getByRole('button', { name: '转销售订单' }).click()
  await page.getByRole('dialog').getByRole('button', { name: /确\s*定|OK/ }).click()
  await expect(page).toHaveURL(/sales\/orders\/\d+/)
  await expect(page.locator('main')).toContainText('草稿')
  await expect(page.locator('main')).toContainText('由报价单')
})

test('delivery: dispatch and proof of delivery', async ({ page }) => {
  await login(page, 'wh')
  const shipments = (await api(page, 'GET', '/sales-shipments?page_size=100')).items
  let dl: any = null
  for (const sh of shipments) {
    if (sh.warehouse_name?.includes('直发')) continue
    if (!(await api(page, 'GET', `/sales-shipments/${sh.id}/delivery`))) { dl = await api(page, 'POST', `/sales-shipments/${sh.id}/delivery`, { tracking_no: 'E2E' }); break }
  }
  expect(dl).not.toBeNull()
  await page.goto(`/logistics/deliveries?id=${dl.id}`)
  const d = drawer(page)
  await expect(d).toContainText('待发运')
  await d.getByRole('button', { name: btn('发车') }).click()
  await page.getByRole('dialog').getByPlaceholder('当前位置').fill('苏州')
  await page.getByRole('dialog').getByRole('button', { name: /确\s*定|OK/ }).click()
  await expect(d).toContainText('运输中')
  await d.getByRole('button', { name: '签收回单' }).click()
  const m = page.getByRole('dialog', { name: '签收回单' })
  await m.locator('input').first().fill('示例收货员乙')
  await m.getByRole('button', { name: '确认签收' }).click()
  await expect(d).toContainText('已签收')
  await expect(d).toContainText('示例收货员乙')
})

test('quality complaint freezes the batch and shows affected customers', async ({ page }) => {
  await login(page, 'sales1')
  await page.goto('/inventory/batches')
  const firstBatch = page.locator('.ant-table-row').filter({ hasNot: page.getByText('冻结：') }).first()
  const batchNo = (await firstBatch.locator('a.mono').innerText()).trim()
  const product = (await firstBatch.locator('b').innerText()).trim()
  await page.goto('/quality/complaints')
  await page.getByRole('button', { name: btn('登记投诉') }).click()
  const m = page.getByRole('dialog')
  await pick(page, m.getByLabel('客户'), '星河')
  await pick(page, m.getByLabel('商品'), product)
  await m.getByLabel('批号').fill(batchNo)
  await pick(page, m.getByLabel('问题类型'), '外观/颜色异常')
  await m.getByLabel('问题描述').fill('E2E：颜色偏黄')
  await m.getByText('立即冻结该批次').click()
  await m.getByRole('button', { name: /确\s*定|OK/ }).click()
  const d = drawer(page)
  await expect(d).toContainText(batchNo)
  await expect(d).toContainText('影响范围')
  await expect(d).toContainText('批次已冻结')
  await page.goto(`/inventory/batches`)
  await expect(page.locator('.ant-table-row', { hasText: batchNo }).first()).toContainText('冻结')
})

test('profitability drill-down and printable delivery note', async ({ page }) => {
  await login(page, 'boss')
  await page.goto('/reports/profit')
  await expect(page.locator('main')).toContainText('确认毛利')
  await page.getByText('按客户', { exact: true }).click()
  await page.locator('.ant-table-row').first().click()
  const d = drawer(page)
  await expect(d).toContainText('来源单据')
  await expect(d.locator('.ant-table-row').first()).toContainText('CK')
  await page.goto('/reports/risks')
  await expect(page.locator('.alert-item').first()).toBeVisible()
  await page.goto('/sales/shipments')
  await page.locator('.ant-table-row').first().click()
  const popup = page.waitForEvent('popup')
  await page.getByText('送货单', { exact: true }).first().click()
  const p = await popup
  await expect(p.locator('.ps-title')).toHaveText('送 货 单')
  await expect(p.locator('.ps-table')).toContainText('结算数量')
  const dl = p.waitForEvent('download')
  await p.getByRole('button', { name: '下载 PDF' }).click()
  expect((await dl).suggestedFilename()).toMatch(/送货单_CK.*\.pdf/)
})

test('stock count: create, fill from book, post', async ({ page }) => {
  await login(page, 'wh')
  await page.goto('/inventory/counts')
  await page.getByRole('button', { name: btn('新建盘点') }).click()
  const m = page.getByRole('dialog')
  await pick(page, m.getByLabel('仓库'), '苏州')
  await m.getByRole('button', { name: '生成盘点表' }).click()
  await expect(page).toHaveURL(/inventory\/counts\/\d+/)
  await page.getByRole('button', { name: '未录入行按账面填充' }).click()
  const first = page.locator('.ant-table-row').first().locator('input').first()
  const v = await first.inputValue()
  await first.fill(String(Math.max(0, Number(v) - 1)))
  await page.getByRole('button', { name: /^过\s*账$/ }).click()
  await page.getByRole('dialog').getByRole('button', { name: /确\s*定|OK/ }).click()
  await expect(page.locator('main')).toContainText('已过账')
})
