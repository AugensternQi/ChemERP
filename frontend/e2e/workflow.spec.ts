import { expect, test, type Page } from '@playwright/test'

/**
 * Full V0.1 business workflow through the UI against the running backend (demo tenant, synthetic data):
 * supplier + product -> purchase order -> receive -> inventory & payable -> customer + sales order -> ship
 * -> inventory & receivable -> customer receipt -> remaining receivable & order profit.
 */
const run = Date.now().toString().slice(-6)
const SUP = `E2E供应商${run}`
const CUS = `E2E客户${run}`
const PROD = `E2E测试醇${run}`
const PCODE = `E2E-${run}`

async function login(page: Page, user = 'admin') {
  await page.goto('/login')
  await page.getByLabel('企业编码').fill('demo')
  await page.getByLabel('用户名').fill(user)
  await page.getByLabel('密码').fill('demo1234')
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await expect(page).not.toHaveURL(/login/)
}

async function pickOption(page: Page, combobox: ReturnType<Page['getByRole']>, search: string, optionText: string) {
  await combobox.click({ force: true }) // AntD 6 keeps the search input invisible until focused
  await page.keyboard.type(search)
  const opts = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')
  await expect(opts.filter({ hasText: optionText }).first()).toBeVisible()
  await expect(opts).toHaveCount(1) // remote search narrowed to the unique match
  await opts.first().click({ force: true }) // dropdown motion keeps it "unstable" for Playwright's checks
  await expect(page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')).toHaveCount(0)
}

async function createMaster(page: Page, path: string, fields: Record<string, string>) {
  await page.goto(path)
  await page.getByRole('button', { name: /新\s*建/ }).click()
  const drawer = page.getByRole('dialog')
  for (const [label, value] of Object.entries(fields)) await drawer.getByLabel(label).fill(value)
  await drawer.getByRole('button', { name: /保\s*存/ }).click()
  await expect(page.getByText('已保存')).toBeVisible()
}

test('purchase-to-cash workflow', async ({ page }) => {
  await login(page)

  await createMaster(page, '/suppliers', { 供应商编码: `S${run}`, 供应商名称: SUP })
  await createMaster(page, '/products', { 商品编码: PCODE, 商品名称: PROD, 包装单位: '桶', 每包装数量: '20', '参考进价（含税）': '10', '参考售价（含税）': '15' })

  // Purchase order 100 kg @ 10
  await page.goto('/purchase/orders/new')
  await pickOption(page, page.locator('main').getByLabel('供应商', { exact: true }), SUP, SUP)
  const line = page.locator('.ant-table-row').first()
  await pickOption(page, line.getByRole('combobox').first(), PCODE, PROD)
  await line.locator('input[inputmode=decimal]').nth(0).fill('100')
  await line.locator('input[inputmode=decimal]').nth(1).fill('10')
  await expect(page.getByText('¥1,000.00').first()).toBeVisible()
  await page.getByRole('button', { name: '保存并审核' }).click()
  await expect(page.getByText('已审核')).toBeVisible()

  // Receive 100 kg into the main warehouse with a batch number
  await page.getByRole('button', { name: '收货入库' }).click()
  const modal = page.getByRole('dialog')
  await pickOption(page, modal.getByRole('combobox').first(), '苏州', '苏州主仓')
  await modal.getByPlaceholder('供应商批号/入库批号').fill(`B${run}`)
  await modal.getByRole('button', { name: '确认入库' }).click()
  await expect(page.getByText(/入库成功/)).toBeVisible()
  await expect(page.getByText('已完成')).toBeVisible()

  // Inventory shows 100 kg, value 1,000.00
  await page.goto('/inventory')
  await page.getByPlaceholder(/商品名称/).fill(PCODE)
  await page.getByPlaceholder(/商品名称/).press('Enter')
  const stockRow = page.locator('.ant-table-row').filter({ hasText: PROD })
  await expect(stockRow).toContainText('100')
  await expect(stockRow).toContainText('¥1,000.00')

  // Payable to supplier 1,000.00
  await page.goto('/finance/payables')
  await expect(page.locator('.ant-table-row').filter({ hasText: SUP })).toContainText('¥1,000.00')

  // Customer and sales order 40 kg @ 15
  await createMaster(page, '/customers', { 客户编码: `C${run}`, 客户名称: CUS })
  await page.goto('/sales/orders/new')
  await pickOption(page, page.locator('main').getByLabel('客户', { exact: true }), CUS, CUS)
  const sline = page.locator('.ant-table-row').first()
  await pickOption(page, sline.getByRole('combobox').first(), PCODE, PROD)
  await sline.locator('input[inputmode=decimal]').nth(0).fill('40')
  await sline.locator('input[inputmode=decimal]').nth(1).fill('15')
  await page.getByRole('button', { name: '保存并审核' }).click()
  await expect(page.getByText('已审核')).toBeVisible()

  // Ship 40 kg (FIFO batch)
  await page.getByRole('button', { name: '出库发货' }).click()
  const smodal = page.getByRole('dialog')
  await pickOption(page, smodal.getByRole('combobox').first(), '苏州', '苏州主仓')
  await smodal.getByRole('button', { name: '确认出库' }).click()
  await expect(page.getByText(/出库成功/)).toBeVisible()
  const profit = page.locator('.profit-card')
  await expect(profit).toContainText('¥600.00') // revenue
  await expect(profit).toContainText('¥400.00') // cost
  await expect(profit).toContainText('200.00') // gross profit
  await expect(profit).toContainText('33.33%')

  // Inventory reduced to 60
  await page.goto('/inventory')
  await page.getByPlaceholder(/商品名称/).fill(PCODE)
  await page.getByPlaceholder(/商品名称/).press('Enter')
  await expect(page.locator('.ant-table-row').filter({ hasText: PROD })).toContainText('60')

  // Customer pays 250 -> remaining 350
  await page.goto('/finance/receipts')
  await page.getByRole('button', { name: /登记收款/ }).click()
  const pmodal = page.getByRole('dialog')
  await pickOption(page, pmodal.getByLabel('客户', { exact: true }), CUS, CUS)
  await pmodal.getByLabel('金额').fill('250')
  await pmodal.getByRole('button', { name: '确认收款' }).click()
  await expect(page.getByText(/已登记 SK/)).toBeVisible()

  await page.goto('/finance/receivables')
  await expect(page.locator('.ant-table-row').filter({ hasText: CUS })).toContainText('¥350.00')

  await page.goto('/sales/orders')
  await page.locator('.ant-table-row').filter({ hasText: CUS }).first().click()
  await expect(page.locator('.profit-card')).toContainText('¥250.00')
  await expect(page.locator('.profit-card')).toContainText('¥350.00')

  // Void the receipt (admin has finance:void): receivable returns to 600
  await page.goto('/finance/receipts')
  await page.locator('.ant-table-row').filter({ hasText: CUS }).first().click()
  await page.getByRole('button', { name: '作废收款' }).click()
  await page.getByPlaceholder(/作废原因/).fill('E2E 录错金额')
  await page.getByRole('button', { name: '确认作废' }).click()
  await expect(page.getByText(/作废：E2E 录错金额/)).toBeVisible()
  await page.goto('/finance/receivables')
  await expect(page.locator('.ant-table-row').filter({ hasText: CUS })).toContainText('¥600.00')

  // Register the sales invoice for the full shipment: 600 @13% -> 530.97 + 69.03
  await page.goto('/finance/invoices/out')
  await page.getByRole('button', { name: /登记发票/ }).click()
  const imodal = page.getByRole('dialog')
  await pickOption(page, imodal.getByLabel('客户', { exact: true }), CUS, CUS)
  await imodal.getByLabel('发票号码').fill(`E2E${run}`)
  await imodal.getByRole('button', { name: /全部蓝字全额/ }).click()
  await expect(imodal.locator('.invoice-total')).toContainText('¥530.97')
  await expect(imodal.locator('.invoice-total')).toContainText('¥69.03')
  await imodal.getByRole('button', { name: '确认登记' }).click()
  await expect(page.getByText(/已登记发票/)).toBeVisible()
  await page.goto('/sales/orders')
  await page.locator('.ant-table-row').filter({ hasText: CUS }).first().click()
  await expect(page.locator('.profit-card')).toContainText('已开票')
  await expect(page.locator('.profit-card')).toContainText('¥600.00')
})

test('sales user cannot see cost or approve', async ({ page }) => {
  await login(page, 'sales1')
  await page.goto('/sales/orders')
  await expect(page.locator('.ant-table-row').first()).toBeVisible()
  await page.locator('.ant-table-row').first().click()
  await expect(page.getByText('订单利润')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^审\s*核$/ })).toHaveCount(0)
  // menu hides purchase and finance
  await expect(page.locator('.app-sider')).not.toContainText('采购管理')
  await expect(page.locator('.app-sider')).not.toContainText('财务结算')
})
