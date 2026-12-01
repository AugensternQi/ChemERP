/**
 * Minimal exact decimal helpers on strings using BigInt.
 * The backend is authoritative for all amounts; these are used for form previews and display
 * so the UI never shows float artefacts like 0.30000000000000004.
 */
function parse(v: string | number | null | undefined): { n: bigint; s: number } {
  let str = (v ?? '0').toString().trim()
  if (str === '' || str === '-') str = '0'
  if (!/^-?\d*(\.\d*)?$/.test(str)) return { n: 0n, s: 0 }
  const neg = str.startsWith('-')
  if (neg) str = str.slice(1)
  const [i, f = ''] = str.split('.')
  const n = BigInt((i || '0') + f) * (neg ? -1n : 1n)
  return { n, s: f.length }
}

function scaleTo(x: { n: bigint; s: number }, s: number): bigint {
  return x.n * 10n ** BigInt(s - x.s)
}

/** Round half up (away from zero) a scaled integer from scale `from` to scale `to`. */
function roundScaled(n: bigint, from: number, to: number): bigint {
  if (from <= to) return n * 10n ** BigInt(to - from)
  const div = 10n ** BigInt(from - to)
  const q = n / div
  const r = n % div
  const twice = (r < 0n ? -r : r) * 2n
  if (twice >= div) return n < 0n ? q - 1n : q + 1n
  return q
}

function toStr(n: bigint, scale: number): string {
  const neg = n < 0n
  let s = (neg ? -n : n).toString()
  if (scale > 0) {
    s = s.padStart(scale + 1, '0')
    s = s.slice(0, -scale) + '.' + s.slice(-scale)
  }
  return (neg && /[1-9]/.test(s) ? '-' : '') + s
}

export function mul(a: string | number, b: string | number, scale = 2): string {
  const x = parse(a), y = parse(b)
  return toStr(roundScaled(x.n * y.n, x.s + y.s, scale), scale)
}

export function add(...vals: (string | number | null | undefined)[]): string {
  const ps = vals.map(parse)
  const s = Math.max(0, ...ps.map((p) => p.s))
  return toStr(ps.reduce((acc, p) => acc + scaleTo(p, s), 0n), s)
}

export function sub(a: string | number, b: string | number): string {
  const x = parse(a), y = parse(b)
  const s = Math.max(x.s, y.s)
  return toStr(scaleTo(x, s) - scaleTo(y, s), s)
}

export function cmp(a: string | number, b: string | number): number {
  const d = parse(sub(a, b)).n
  return d === 0n ? 0 : d > 0n ? 1 : -1
}

export function round(a: string | number, scale = 2): string {
  const x = parse(a)
  return toStr(roundScaled(x.n, x.s, scale), scale)
}

export function div(a: string | number, b: string | number, scale = 4): string {
  const x = parse(a), y = parse(b)
  if (y.n === 0n) return toStr(0n, scale)
  // a/b = (x.n/10^x.s) / (y.n/10^y.s); compute with extra digits then round
  const extra = scale + 2
  const num = x.n * 10n ** BigInt(y.s + extra)
  const den = y.n * 10n ** BigInt(x.s)
  return toStr(roundScaled(num / den, extra, scale), scale)
}

/** Thousands separators, fixed decimals: "1234567.5" -> "1,234,567.50" */
export function fmt(v: string | number | null | undefined, scale = 2): string {
  if (v === null || v === undefined || v === '') return '-'
  const s = round(v, scale)
  const neg = s.startsWith('-')
  const [i, f] = (neg ? s.slice(1) : s).split('.')
  const withSep = i.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return (neg ? '-' : '') + withSep + (f !== undefined ? '.' + f : '')
}

/** Trim trailing zeros for quantities: "1200.5000" -> "1,200.5" */
export function fmtQty(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === '') return '-'
  const s = fmt(v, 4)
  return s.includes('.') ? s.replace(/\.?0+$/, '') : s
}

export const isZero = (v: string | number | null | undefined) => cmp(v ?? '0', '0') === 0
