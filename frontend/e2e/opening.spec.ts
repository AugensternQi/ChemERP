import { execFileSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'

/**
 * Opening receivables import through the UI. The .xlsx files are generated with openpyxl from the backend
 * virtualenv (local dev setup), so each run uses fresh, unique customer codes and reference numbers.
 */
const run = Date.now().toString().slice(-6)
const CODE = `QC${run}`
const NAME = `期初测试客户${run}`
const PY = process.env.CHEMERP_PYTHON ?? path.resolve(process.cwd(), '../backend/.venv/bin/python')

function makeXlsx(rows: (string | number | null)[][]): string {
  const file = path.join(mkdtempSync(path.join(tmpdir(), 'chemerp-e2e-')), `期初应收${run}.xlsx`)
  const script = `
import json, sys
from openpyxl import Workbook
wb = Workbook(); ws = wb.active
ws.append(["客户编码", "客户名称", "原单号", "单据日期", "到期日", "应收金额", "已开票金额", "备注"])
for r in json.loads(sys.argv[2]): ws.append(r)
wb.save(sys.argv[1])`
  execFileSync(PY, ['-c', script, file, JSON.stringify(rows)])
  return file
}

async function login(page: Page) {
  await page.goto('/login')
  await page.getByLabel('企业编码').fill('demo')
  await page.getByLabel('用户名').fill('admin')
  await page.getByLabel('密码').fill('demo1234')
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await expect(page).not.toHaveURL(/login/)
}

test('import opening receivables from Excel, then void one line', async ({ page }) => {
  await login(page)
  await page.goto('/finance/opening')
  await page.getByRole('button', { name: '导入期初应收' }).click()
  const dlg = page.getByRole('dialog')

  // 1) file with an unknown customer and auto-create off -> validation errors, nothing written
  await dlg.locator('input[type=file]').setInputFiles(makeXlsx([
    [CODE, NAME, `XS-${run}-1`, '2026-09-15', null, 8800.5, 8800.5, 'E2E'],
    [CODE, NAME, `XS-${run}-2`, '2026-11-01', '2026-12-01', 1200, null, null],
  ]))
  await dlg.getByRole('button', { name: /校\s*验/ }).click()
  await expect(dlg.getByText('校验未通过')).toBeVisible()
  await expect(dlg.locator('.ant-table-row').first()).toContainText('2') // Excel row 2
  await expect(dlg.getByRole('button', { name: '确认导入' })).toBeDisabled()

  // 2) enable auto-create -> preview shows new customer, import succeeds
  await dlg.getByText(/自动创建系统中不存在的客户/).click()
  await dlg.getByRole('button', { name: /校\s*验/ }).click()
  await expect(dlg.getByText('校验通过')).toBeVisible()
  await expect(dlg.getByText(/将新建 1 个客户/)).toBeVisible()
  await expect(dlg).toContainText('¥10,000.50')
  await dlg.getByRole('button', { name: '确认导入' }).click()
  await expect(page.getByText(/导入完成：QC/)).toBeVisible()

  await page.getByPlaceholder(/原单号/).fill(CODE)
  await page.getByPlaceholder(/原单号/).press('Enter')
  await expect(page.locator('.ant-table-row')).toHaveCount(2)

  // 3) receivable visible like any other balance
  await page.goto('/finance/receivables')
  await expect(page.locator('.ant-table-row').filter({ hasText: NAME })).toContainText('¥10,000.50')

  // 4) re-importing the same reference numbers is refused
  await page.goto('/finance/opening')
  await page.getByRole('button', { name: '导入期初应收' }).click()
  await dlg.locator('input[type=file]').setInputFiles(makeXlsx([[CODE, NAME, `XS-${run}-2`, '2026-11-01', null, 1200, null, null]]))
  await dlg.getByRole('button', { name: /校\s*验/ }).click()
  await expect(dlg.getByText(/已导入过/)).toBeVisible()
  await dlg.getByRole('button', { name: /取\s*消/ }).click()

  // 5) void the second line -> balance drops by 1,200
  await page.getByPlaceholder(/原单号/).fill(`XS-${run}-2`)
  await page.getByPlaceholder(/原单号/).press('Enter')
  await expect(page.locator('.ant-table-row')).toHaveCount(1)
  await page.locator('.ant-table-row').getByRole('button', { name: /作\s*废/ }).click()
  await page.getByPlaceholder(/作废原因/).fill('E2E 金额录错')
  await page.getByRole('button', { name: '确认作废' }).click()
  await expect(page.locator('.ant-table-row')).toContainText('已作废')
  await page.goto('/finance/receivables')
  await expect(page.locator('.ant-table-row').filter({ hasText: NAME })).toContainText('¥8,800.50')
})
