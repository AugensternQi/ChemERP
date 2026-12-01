import { expect, test, type Page } from '@playwright/test'

async function pick(page: Page, combobox: ReturnType<Page['getByRole']>, search: string) {
  await combobox.click({ force: true })
  await page.keyboard.type(search)
  const opts = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')
  await expect(opts.first()).toBeVisible()
  await expect(opts).toHaveCount(1)
  await opts.first().click({ force: true })
}

test('sales order -> linked direct-ship PO -> direct shipment confirmation', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('企业编码').fill('demo')
  await page.getByLabel('用户名').fill('admin')
  await page.getByLabel('密码').fill('demo1234')
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await expect(page).not.toHaveURL(/login/)

  // sales order: 100 kg @ 4.00 for a demo customer
  await page.goto('/sales/orders/new')
  await pick(page, page.locator('main').getByLabel('客户', { exact: true }), '星河')
  const line = page.locator('.ant-table-row').first()
  await pick(page, line.getByRole('combobox').first(), 'HG-0005')
  await line.locator('input[inputmode=decimal]').nth(0).fill('100')
  await line.locator('input[inputmode=decimal]').nth(1).fill('4')
  await page.getByRole('button', { name: '保存并审核' }).click()
  await expect(page.getByText('已审核')).toBeVisible()
  const soUrl = page.url()

  // 以销定采 with supplier direct shipment
  await page.getByRole('button', { name: '以销定采' }).click()
  const dlg = page.getByRole('dialog')
  await pick(page, dlg.getByRole('combobox').first(), '海川')
  await dlg.getByText(/供应商直发客户/).click()
  const r = dlg.locator('.ant-table-row').first()
  await r.locator('input').nth(0).fill('100')
  await r.locator('input').nth(1).fill('3')
  await expect(r).toContainText('¥300.00')
  await dlg.getByRole('button', { name: '生成采购订单' }).click()
  await expect(page).toHaveURL(/purchase\/orders\/\d+/)
  await expect(page.locator('main')).toContainText('供应商直发')
  await expect(page.getByRole('button', { name: '收货入库' })).toHaveCount(0)

  await page.getByRole('button', { name: /^审\s*核$/ }).click()
  await expect(page.getByText('已审核')).toBeVisible()
  await page.getByRole('button', { name: '直发确认' }).click()
  const d2 = page.getByRole('dialog')
  await d2.locator('.ant-table-row').first().locator('input').nth(2).fill('99.5')  // customer settles 99.5 kg
  await d2.getByRole('button', { name: '确认直发' }).click()
  await expect(page.getByText(/直发完成：入库 RK.*出库 CK/)).toBeVisible()
  await expect(page.locator('main')).toContainText('已完成')

  await page.goto(soUrl)
  await expect(page.locator('main')).toContainText('已完成')
  await expect(page.locator('main')).toContainText('直发')
  const profit = page.locator('.profit-card')
  await expect(profit).toContainText('¥398.00')  // 99.5 × 4
  await expect(profit).toContainText('¥300.00')  // cost = direct purchase
})
