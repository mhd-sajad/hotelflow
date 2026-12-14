/**
 * Mock-only copies of the server's phone rules (`hotelflow/tools/booking_rules.py`): the real
 * API normalises and masks phones itself, so pages never need these.
 */

/** SEC-08: only the last 4 digits, same output as `mask_phone`. */
export function maskPhone(phone: string): string {
  const digits = phone.replace(/\D/g, '')
  return '•'.repeat(Math.max(digits.length - 4, 0)) + digits.slice(-4)
}

/** Same rule as `normalize_phone`: `+<digits>`, bare 10 digits and 0 + 10 digits get +91. */
export function normalisePhone(raw: string): string | null {
  let s = raw.trim().replace(/[\s\-().]/g, '')
  if (s.startsWith('00')) s = `+${s.slice(2)}`
  if (!/^\+?\d+$/.test(s)) return null
  let digits = s.replace(/^\+/, '')
  if (!s.startsWith('+')) {
    if (digits.length === 10) digits = `91${digits}`
    else if (digits.length === 11 && digits.startsWith('0')) digits = `91${digits.slice(1)}`
  }
  if (digits.length < 8 || digits.length > 15) return null
  return `+${digits}`
}
