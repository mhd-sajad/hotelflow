/** Pure helpers for the inventory forms (room types, rooms, extras). */
import type { ExtraUnit } from '@/api'

/** "3500", "3,500.5" → "3500.50"; null if not a positive amount with at most 2 decimals. */
export function parsePrice(raw: string): string | null {
  const s = raw.replace(/[,\s₹]/g, '')
  if (!/^\d+(\.\d{1,2})?$/.test(s)) return null
  const [whole, frac = ''] = s.split('.')
  return `${Number(whole)}.${frac.padEnd(2, '0')}`
}

/** "Airport pickup" → "airport_pickup" (extras.key, unique per hotel). */
export function extraKey(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_|_$/g, '')
}

export const UNIT_LABEL: Record<ExtraUnit, string> = {
  per_stay: 'Per stay',
  per_night: 'Per night',
  per_guest_per_night: 'Per guest per night',
}

/** "101-103, 201" → ["101","102","103","201"]. */
export function expandRoomNumbers(raw: string): string[] | null {
  const out: string[] = []
  for (const part of raw.split(',').map((p) => p.trim()).filter(Boolean)) {
    const m = /^([A-Za-z]*)(\d+)\s*-\s*\1?(\d+)$/.exec(part)
    if (m) {
      const [, prefix, a, b] = m
      if (Number(b) < Number(a) || Number(b) - Number(a) > 200) return null
      for (let n = Number(a); n <= Number(b); n++) out.push(`${prefix}${String(n).padStart(a.length, '0')}`)
    } else if (/^[A-Za-z0-9-]{1,10}$/.test(part)) out.push(part)
    else return null
  }
  return new Set(out).size === out.length ? out : null
}
