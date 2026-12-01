import { expect, test } from '@playwright/test'
import { makeXlsx } from './xlsx'

const run = Date.now().toString().slice(-6)

test('data migration hub: customers then opening stock', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('企业编码').fill('demo')
  await page.getByLabel('用户名').fill('admin')
  await page.getByLabel('密码').fill('demo1234')
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await expect(page).not.toHaveURL(/login/)

  await page.goto('/system/imports')
  // customers: one new, one existing demo customer (KH001) -> error unless "update"
  await page.locator('.import-card').filter({ hasText: '客户资料' }).getByRole('button', { name: /导\s*入/ }).click()
  const dlg = page.getByRole('dialog')
  await dlg.locator('input[type=file]').setInputFiles(makeXlsx(`客户${run}.xlsx`,
    ['客户编码*', '客户名称*', '联系人', '账期(天)', '信用额度'],
    [[`E2EK${run}`, `导入客户${run}`, '测试', 30, 20000], ['KH001', null, '新联系人', null, null]]))
  await dlg.getByRole('button', { name: /校\s*验/ }).click()
  await expect(dlg.getByText(/已存在/)).toBeVisible()
  await dlg.getByText('更新（空白不覆盖）').click()
  await dlg.getByRole('button', { name: /校\s*验/ }).click()
  await expect(dlg.getByText('校验通过')).toBeVisible()
  await dlg.getByRole('button', { name: '确认导入' }).click()
  await expect(page.getByText(/导入完成 DR.*新增 1，更新 1/)).toBeVisible()

  // opening stock with a unique batch number, valued by total amount
  await page.locator('.import-card').filter({ hasText: '期初库存' }).getByRole('button', { name: /导\s*入/ }).click()
  await dlg.locator('input[type=file]').setInputFiles(makeXlsx(`库存${run}.xlsx`,
    ['仓库*', '商品编码*', '批号', '数量*', '单位成本', '金额'],
    [['WH01', 'HG-0001', `E2E${run}`, 250, null, 800], ['苏州主仓', 'HG-0002', `E2E${run}`, 100, 2.5, null]]))
  await dlg.getByRole('button', { name: /校\s*验/ }).click()
  await expect(dlg.getByText('校验通过')).toBeVisible()
  await expect(dlg).toContainText('¥1,050.00')
  await dlg.getByRole('button', { name: '确认导入' }).click()
  await expect(page.getByText(/导入完成 DR/)).toBeVisible()
  const hist = page.locator('.ant-table-row').first()
  await expect(hist).toContainText('期初库存')
  await expect(hist).toContainText('TZ')

  await page.goto('/inventory/movements')
  await page.getByPlaceholder(/单号/).fill(`期初`)
  await page.goto('/inventory')
  await page.getByPlaceholder(/商品名称/).fill('HG-0001')
  await page.getByPlaceholder(/商品名称/).press('Enter')
  await page.locator('.ant-table-row').first().click()
  await expect(page.getByRole('dialog')).toContainText(`E2E${run}`)
})
