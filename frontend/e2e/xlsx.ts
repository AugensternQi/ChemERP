import { execFileSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

/** Build a real .xlsx with openpyxl from the backend virtualenv (local dev setup; override with CHEMERP_PYTHON). */
const PY = process.env.CHEMERP_PYTHON ?? path.resolve(process.cwd(), '../backend/.venv/bin/python')

export function makeXlsx(name: string, header: string[], rows: (string | number | null)[][]): string {
  const file = path.join(mkdtempSync(path.join(tmpdir(), 'chemerp-e2e-')), name)
  const script = `
import json, sys
from openpyxl import Workbook
wb = Workbook(); ws = wb.active
data = json.loads(sys.argv[2])
ws.append(data["header"])
for r in data["rows"]: ws.append(r)
wb.save(sys.argv[1])`
  execFileSync(PY, ['-c', script, file, JSON.stringify({ header, rows })])
  return file
}
