import { expect, test } from '@playwright/test'

/** Order in tons, receive 2.010 t on the scale but settle the supplier's 2.000 t. Uses demo product HG-0003 (kg). */
test('ton-based purchase with delivered vs settled quantity', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('企业编码').fill('demo')
  await page.getByLabel('用户名').fill('admin')
  await page.getByLabel('密码').fill('demo1234')
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await expect(page).not.toHaveURL(/login/)

  // ensure the product has a 吨 unit (editor offers a one-click "+ 吨" when missing)
  await page.goto('/products')
  await page.getByPlaceholder(/名称/).fill('HG-0003')
  await page.getByPlaceholder(/名称/).press('Enter')
  const prow = page.locator('.ant-table-row').filter({ hasText: 'HG-0003' })
  await expect(prow).toBeVisible()
  await expect(page.locator('.ant-table-row')).toHaveCount(1)
  if (!(await prow.getByText('吨', { exact: true }).count())) {
    await prow.getByText('换算').click()
    await page.getByRole('button', { name: /吨 \(1000kg\)/ }).click()
    await page.getByRole('dialog').getByRole('button', { name: /确\s*定|OK/ }).click()
    await expect(prow.getByText('吨', { exact: true })).toBeVisible()
  }

  await page.goto('/purchase/orders/new')
  const sup = page.locator('main').getByLabel('供应商', { exact: true })
  await sup.click({ force: true })
  await page.keyboard.type('江南')
  await expect(page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option').first()).toBeVisible()
  await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option').first().click({ force: true })
  const line = page.locator('.ant-table-row').first()
  await line.getByRole('combobox').first().click({ force: true })
  await page.keyboard.type('HG-0003')
  const opt = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')
  await expect(opt).toHaveCount(1)
  await opt.first().click({ force: true })
  // switch unit to 吨: the kg reference price converts to a per-ton price
  await line.getByRole('combobox').nth(1).click({ force: true })
  await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option').filter({ hasText: '吨' }).click({ force: true })
  await line.locator('input[inputmode=decimal]').nth(0).fill('2')
  await line.locator('input[inputmode=decimal]').nth(1).fill('6400')
  await expect(line).toContainText('= 2,000 kg')
  await expect(line).toContainText('¥12,800.00')
  await page.getByRole('button', { name: '保存并审核' }).click()
  await expect(page.getByText('已审核')).toBeVisible()
  await expect(page.locator('main')).toContainText('/吨')

  await page.getByRole('button', { name: '收货入库' }).click()
  const dlg = page.getByRole('dialog')
  const r = dlg.locator('.ant-table-row').first()
  await r.locator('input').nth(0).fill('2.01')   // actual weighed
  await r.locator('input').nth(1).fill('2')      // supplier settles 2 t
  await r.getByPlaceholder('供应商批号/入库批号').fill(`T${Date.now().toString().slice(-6)}`)
  await dlg.getByRole('button', { name: /添加费用/ }).click()
  await dlg.locator('.charges-box .ant-input-affix-wrapper input').fill('200')
  await dlg.getByRole('button', { name: '确认入库' }).click()
  await expect(page.getByText(/入库成功/)).toBeVisible()
  await page.locator('.ant-table-row-expand-icon').first().click()
  const sub = page.locator('.ant-table-expanded-row')
  await expect(sub).toContainText('2,010')
  await expect(sub).toContainText('2,000')
  await expect(sub).toContainText('¥12,800.00')
  await expect(sub).toContainText('¥200.00')  // freight allocated into the line's cost
  await expect(page.locator('main')).toContainText('运费 ¥200.00')
})
