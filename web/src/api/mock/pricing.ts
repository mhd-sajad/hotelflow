/**
 * Mock-only quote: nights × nightly price + each extra (BR-13, BR-70, BR-73), in integer paise.
 * The real price comes from `get_price_quote` on the server; this copy only lets mock mode show
 * realistic read-backs. Quantity per unit:
 *   per_stay → 1, per_night → nights, per_guest_per_night → (adults + children) × nights.
 */
import { nightsBetween } from '@/lib/dates'
import { fromPaise, toPaise } from '@/lib/money'
import type { Extra, PriceQuote, QuoteExtra, RoomTypePublic } from '../types'

export function extraQuantity(extra: Pick<Extra, 'unit'>, nights: number, guests: number): number {
  switch (extra.unit) {
    case 'per_stay':
      return 1
    case 'per_night':
      return nights
    case 'per_guest_per_night':
      return nights * guests
  }
}

export function quoteStay(
  roomType: RoomTypePublic,
  extras: Extra[],
  checkIn: string,
  checkOut: string,
  adults: number,
  children: number,
  extraKeys: string[],
): PriceQuote {
  const nights = nightsBetween(checkIn, checkOut)
  if (nights < 1) throw new Error('min_stay')
  const roomPaise = toPaise(roomType.nightly_price) * nights
  const lines: QuoteExtra[] = []
  for (const key of extraKeys) {
    const e = extras.find((x) => x.key === key && x.active)
    if (!e) throw new Error('unknown_extra')
    const quantity = extraQuantity(e, nights, adults + children)
    lines.push({
      key: e.key,
      name: e.name,
      unit: e.unit,
      count: e.unit === 'per_guest_per_night' ? adults + children : 1,
      nights,
      quantity,
      unit_price: e.price,
      total_price: fromPaise(toPaise(e.price) * quantity),
    })
  }
  const extrasPaise = lines.reduce((a, l) => a + toPaise(l.total_price), 0)
  return {
    room_type: roomType.name,
    nights,
    nightly_price: roomType.nightly_price,
    room_total: fromPaise(roomPaise),
    extras: lines,
    extras_total: fromPaise(extrasPaise),
    price_total: fromPaise(roomPaise + extrasPaise),
    currency: 'INR',
  }
}
