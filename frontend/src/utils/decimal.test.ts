import { describe, expect, it } from 'vitest'
import { add, cmp, div, fmt, fmtQty, mul, round, sub } from './decimal'

describe('decimal', () => {
  it('multiplies with half-up rounding like the backend', () => {
    expect(mul('30', '3.3333')).toBe('100.00') // 99.999
    expect(mul('70', '3.3333')).toBe('233.33')
    expect(mul('0.005', '1')).toBe('0.01')
    expect(mul('-0.005', '1')).toBe('-0.01')
    expect(mul('1000', '4.20')).toBe('4200.00')
  })
  it('adds and subtracts without float error', () => {
    expect(add('0.1', '0.2')).toBe('0.3')
    expect(sub('2600.00', '1260')).toBe('1340.00')
    expect(add()).toBe('0')
  })
  it('compares and divides', () => {
    expect(cmp('1.10', '1.1')).toBe(0)
    expect(cmp('-1', '0')).toBe(-1)
    expect(div('520', '2200', 4)).toBe('0.2364')
    expect(div('1', '0')).toBe('0.0000')
  })
  it('formats', () => {
    expect(fmt('1234567.5')).toBe('1,234,567.50')
    expect(fmt('-1000')).toBe('-1,000.00')
    expect(fmtQty('1200.5000')).toBe('1,200.5')
    expect(fmtQty('25.0000')).toBe('25')
    expect(round('3.335', 2)).toBe('3.34')
  })
})

describe('invoice tax split (must match backend split_tax)', () => {
  // inline to avoid importing React components into the node test environment
  const splitTax = (total: string, rate: string) => {
    const tax = div(mul(total, rate, 6), add('1', rate), 2)
    return { tax, amount: sub(total, tax) }
  }
  it('splits tax-inclusive totals', () => {
    expect(splitTax('565.00', '0.13')).toEqual({ tax: '65.00', amount: '500.00' })
    expect(splitTax('1000.00', '0.13')).toEqual({ tax: '115.04', amount: '884.96' })
    expect(splitTax('-100.00', '0.13')).toEqual({ tax: '-11.50', amount: '-88.50' })
    expect(splitTax('109.00', '0.09')).toEqual({ tax: '9.00', amount: '100.00' })
    expect(splitTax('50.00', '0')).toEqual({ tax: '0.00', amount: '50.00' })
  })
})
