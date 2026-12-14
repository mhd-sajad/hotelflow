/** Cards inside the guest chat: read-back (BR-20) and confirmation (BR-73, §11). */
import { CalendarDays, CheckCircle2, Clock, Users, XCircle } from 'lucide-react'
import type { BookingConfirmation, PendingActionView, PriceQuote, QuoteExtra } from '@/api'
import { formatDate, formatTime } from '@/lib/dates'
import { formatInr } from '@/lib/money'

const UNIT: Record<QuoteExtra['unit'], string> = {
  per_stay: 'per stay',
  per_night: 'per night',
  per_guest_per_night: 'per guest per night',
}

function party(adults: number, children: number) {
  return `${adults} adult${adults === 1 ? '' : 's'}${children ? `, ${children} ${children === 1 ? 'child' : 'children'}` : ''}`
}

function Stay({ checkIn, checkOut, adults, kids, roomType }: { checkIn: string; checkOut: string; adults: number; kids: number; roomType: string }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-1 text-sm">
      <CalendarDays className="mt-0.5 size-4 text-slate-400" />
      <dd>
        <span className="font-medium">{formatDate(checkIn)}</span> → <span className="font-medium">{formatDate(checkOut)}</span>
      </dd>
      <Users className="mt-0.5 size-4 text-slate-400" />
      <dd>
        {roomType} · {party(adults, kids)}
      </dd>
    </dl>
  )
}

/** Room line + one line per extra + total, all amounts from the API. */
export function PriceLines({ quote, extras, total }: { quote: Pick<PriceQuote, 'nights' | 'room_total'> & { nightly_price?: string }; extras: QuoteExtra[]; total: string }) {
  return (
    <table className="w-full text-sm">
      <tbody>
        <tr>
          <td className="py-0.5">
            Room: {quote.nights} night{quote.nights === 1 ? '' : 's'}
            {quote.nightly_price && ` × ${formatInr(quote.nightly_price)}`}
          </td>
          <td className="py-0.5 text-right tabular-nums">{formatInr(quote.room_total)}</td>
        </tr>
        {extras.map((e) => (
          <tr key={e.key}>
            <td className="py-0.5">
              {e.name} <span className="text-slate-500">({e.quantity} × {formatInr(e.unit_price)} {UNIT[e.unit]})</span>
            </td>
            <td className="py-0.5 text-right tabular-nums">{formatInr(e.total_price)}</td>
          </tr>
        ))}
        <tr className="border-t border-slate-200 font-semibold">
          <td className="pt-1.5">Total (pay at hotel)</td>
          <td className="pt-1.5 text-right tabular-nums">{formatInr(total)}</td>
        </tr>
      </tbody>
    </table>
  )
}

const ACTION_TITLE: Record<PendingActionView['type'], string> = {
  create: 'Please confirm your booking',
  change: 'Please confirm the change',
  extend: 'Please confirm the extension',
  cancel: 'Please confirm the cancellation',
}

export function ReadBackCard({ action, active }: { action: PendingActionView; active: boolean }) {
  return (
    <div className="w-full max-w-sm rounded-xl border border-brand-200 bg-brand-50 p-3" aria-label="Booking read-back">
      <p className="mb-2 font-semibold text-brand-900">{ACTION_TITLE[action.type]}</p>
      {action.reference && <p className="mb-1 text-sm">Booking {action.reference}</p>}
      <p className="mb-2 text-sm">{action.guest_name}</p>
      <Stay checkIn={action.check_in} checkOut={action.check_out} adults={action.adults} kids={action.children} roomType={action.room_type} />
      {action.quote && (
        <div className="mt-2 rounded-lg bg-white p-2">
          <PriceLines quote={action.quote} extras={action.quote.extras} total={action.quote.price_total} />
        </div>
      )}
      <p className="mt-2 flex items-center gap-1 text-xs text-slate-500">
        <Clock className="size-3.5" />
        {active ? 'Nothing is saved until you say yes.' : 'This read-back is no longer waiting for an answer.'}
      </p>
    </div>
  )
}

export function ConfirmationCard({ booking }: { booking: BookingConfirmation }) {
  const cancelled = booking.action === 'cancel'
  return (
    <div className={`w-full max-w-sm rounded-xl border p-3 ${cancelled ? 'border-red-200 bg-red-50' : 'border-emerald-200 bg-emerald-50'}`} aria-label="Booking confirmation">
      <p className={`mb-1 flex items-center gap-1.5 font-semibold ${cancelled ? 'text-red-900' : 'text-emerald-900'}`}>
        {cancelled ? <XCircle className="size-5" /> : <CheckCircle2 className="size-5" />}
        {cancelled ? 'Booking cancelled' : 'Booking confirmed'}
      </p>
      <p className="mb-2 text-sm">
        Reference <span className="rounded bg-white px-1.5 py-0.5 font-mono font-semibold">{booking.reference}</span>
      </p>
      <p className="mb-2 text-sm">{booking.guest_name}</p>
      <Stay checkIn={booking.check_in} checkOut={booking.check_out} adults={booking.adults} kids={booking.children} roomType={booking.room_type} />
      {!cancelled && (
        <>
          <p className="mt-1 text-xs text-slate-600">
            Check-in from {formatTime(booking.checkin_time)}, checkout by {formatTime(booking.checkout_time)} (hotel time)
          </p>
          <div className="mt-2 rounded-lg bg-white p-2">
            <PriceLines quote={booking} extras={booking.extras} total={booking.price_total} />
          </div>
          <p className="mt-2 text-xs text-slate-600">Keep your reference and phone number to change or cancel this booking.</p>
        </>
      )}
    </div>
  )
}
