import { describe, expect, it } from 'vitest'
import { addDays, coversNight, hotelToday, nightsBetween, overlaps } from './dates'
import { expandRoomNumbers, extraKey, parsePrice } from './inventory'
import { formatInr, fromPaise, toPaise } from './money'
import { slugify } from './slug'

describe('money (numeric(10,2) strings, never floats)', () => {
  it('round-trips decimal strings through paise', () => {
    expect(toPaise('3500.00')).toBe(350000)
    expect(toPaise('0.1')).toBe(10)
    expect(fromPaise(350050)).toBe('3500.50')
    expect(fromPaise(toPaise('0.1') + toPaise('0.2'))).toBe('0.30')
  })
  it('rejects non-amounts', () => {
    expect(() => toPaise('12.345')).toThrow()
    expect(() => toPaise('abc')).toThrow()
    expect(() => fromPaise(1.5)).toThrow()
  })
  it('formats INR in en-IN grouping', () => {
    expect(formatInr('125000.00')).toBe('₹1,25,000')
  })
})

describe('dates (BR-04, BR-10)', () => {
  it('computes hotel-local today', () => {
    // 20:00 UTC on 14 Dec is already 15 Dec in India (UTC+5:30).
    expect(hotelToday('Asia/Kolkata', new Date('2026-12-14T20:00:00Z'))).toBe('2026-12-15')
    expect(hotelToday('UTC', new Date('2026-12-14T20:00:00Z'))).toBe('2026-12-14')
  })
  it('does plain-date maths without time-zone drift', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(nightsBetween('2026-12-19', '2026-12-21')).toBe(2)
  })
  it('treats stays as [check_in, check_out)', () => {
    expect(coversNight('2026-12-19', '2026-12-21', '2026-12-20')).toBe(true)
    expect(coversNight('2026-12-19', '2026-12-21', '2026-12-21')).toBe(false)
    // Back-to-back stays don't overlap.
    expect(overlaps('2026-12-19', '2026-12-21', '2026-12-21', '2026-12-22')).toBe(false)
    expect(overlaps('2026-12-19', '2026-12-21', '2026-12-20', '2026-12-22')).toBe(true)
  })
})

describe('form helpers', () => {
  it('parses prices to two decimals', () => {
    expect(parsePrice('3,500')).toBe('3500.00')
    expect(parsePrice('₹ 450.5')).toBe('450.50')
    expect(parsePrice('-1')).toBeNull()
    expect(parsePrice('1.234')).toBeNull()
  })
  it('expands room number ranges', () => {
    expect(expandRoomNumbers('101-103, 201')).toEqual(['101', '102', '103', '201'])
    expect(expandRoomNumbers('G01-G03')).toEqual(['G01', 'G02', 'G03'])
    expect(expandRoomNumbers('101, 101')).toBeNull()
    expect(expandRoomNumbers('105-101')).toBeNull()
  })
  it('makes keys and slugs', () => {
    expect(extraKey('Airport pickup')).toBe('airport_pickup')
    expect(slugify('  Sunrise Inn & Suites ')).toBe('sunrise-inn-suites')
  })
})
