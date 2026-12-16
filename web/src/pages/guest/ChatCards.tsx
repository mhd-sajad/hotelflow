/** Cards inside the guest chat: read-back (BR-20) and confirmation (BR-73, §11). */
import { CalendarDays, CheckCircle2, ClipboardCheck, Clock, Users, XCircle } from 'lucide-react'
import { m, useReducedMotion } from 'motion/react'
import type { BookingConfirmation, PendingActionView, PriceQuote, QuoteExtra } from '@/api'
import { formatDate, formatTime } from '@/lib/dates'
import { formatInr } from '@/lib/money'
import { cn } from '@/lib/utils'
import { Monogram } from '@/components/Monogram'
import { DURATION, EASE_OUT } from '@/components/ui/motion-presets'

const UNIT: Record<QuoteExtra['unit'], string> = {
  per_stay: 'per stay',
  per_night: 'per night',
  per_guest_per_night: 'per guest per night',
}

function party(adults: number, children: number) {
  return `${adults} adult${adults === 1 ? '' : 's'}${children ? `, ${children} ${children === 1 ? 'child' : 'children'}` : ''}`
}

function Stay({ checkIn, checkOut, adults, kids, roomType }: { checkIn: string; checkOut: string; adults: number | null; kids: number | null; roomType: string | null }) {
  // A cancel read-back may carry only the dates: show what the API sent, nothing invented.
  const who = [roomType, adults === null ? null : party(adults, kids ?? 0)].filter(Boolean).join(', ')
  return (
    <dl className="grid grid-cols-[auto_1fr] items-start gap-x-2 gap-y-1 text-sm">
      <dt className="mt-0.5">
        <CalendarDays className="size-4 text-muted" />
        <span className="sr-only">Dates</span>
      </dt>
      <dd>
        <span className="font-medium">{formatDate(checkIn)}</span> to <span className="font-medium">{formatDate(checkOut)}</span>
      </dd>
      {who && (
        <>
          <dt className="mt-0.5">
            <Users className="size-4 text-muted" />
            <span className="sr-only">Room and guests</span>
          </dt>
          <dd>{who}</dd>
        </>
      )}
    </dl>
  )
}

/** Room line + one line per extra + total, all amounts from the API. */
export function PriceLines({ quote, extras, total }: { quote: Pick<PriceQuote, 'nights' | 'room_total'> & { nightly_price?: string | null }; extras: QuoteExtra[]; total: string }) {
  return (
    <table className="w-full text-sm">
      <tbody>
        <tr>
          <td className="py-0.5">
            Room: {quote.nights} night{quote.nights === 1 ? '' : 's'}
            {quote.nightly_price && ` × ${formatInr(quote.nightly_price)}`}
          </td>
          <td className="num py-0.5 text-right">{formatInr(quote.room_total)}</td>
        </tr>
        {extras.map((e) => (
          <tr key={e.key}>
            <td className="py-0.5">
              {e.name} <span className="num text-muted">({e.quantity} × {formatInr(e.unit_price)} {UNIT[e.unit]})</span>
            </td>
            <td className="num py-0.5 text-right">{formatInr(e.total_price)}</td>
          </tr>
        ))}
        <tr className="border-t border-line font-semibold">
          <td className="pt-1.5">Total (pay at hotel)</td>
          <td className="num pt-1.5 text-right">{formatInr(total)}</td>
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
    <div
      className={cn(
        'w-full max-w-sm overflow-hidden rounded-xl border bg-primary-soft transition-[border-color,opacity] duration-200',
        active ? 'border-primary shadow-card' : 'border-line opacity-80',
      )}
      aria-label="Booking read-back"
    >
      <div className="flex items-start gap-2 px-3.5 pt-3">
        <ClipboardCheck className="mt-0.5 size-4.5 shrink-0 text-accent-ink" aria-hidden="true" />
        <div className="min-w-0">
          <p className="font-semibold text-accent-ink">{ACTION_TITLE[action.type]}</p>
          {(action.reference || action.guest_name) && (
            <p className="text-sm">
              {action.reference && (
                <>
                  Booking <span className="num font-medium">{action.reference}</span>
                  {action.guest_name && ', '}
                </>
              )}
              {action.guest_name}
            </p>
          )}
        </div>
      </div>
      <div className="px-3.5 pt-2.5 pb-3">
        <Stay checkIn={action.check_in} checkOut={action.check_out} adults={action.adults} kids={action.children} roomType={action.room_type} />
        {action.quote && (
          <div className="mt-2.5 rounded-lg border border-line bg-surface px-3 py-2">
            <PriceLines quote={action.quote} extras={action.quote.extras} total={action.quote.price_total} />
            {action.quote.previous_price_total && (
              <p className="num mt-1 text-xs text-muted">Your current booking total is {formatInr(action.quote.previous_price_total)}.</p>
            )}
          </div>
        )}
        <p className="mt-2.5 flex items-center gap-1 text-xs text-muted">
          <Clock className="size-3.5 shrink-0" aria-hidden="true" />
          {active ? 'Nothing is saved until you say yes.' : 'This read-back is no longer waiting for an answer.'}
        </p>
      </div>
    </div>
  )
}

/**
 * A short success tick on a booking that was just confirmed (not on a restored chat): the
 * circle pops and the check draws in once, 250 ms. Static when motion is reduced.
 */
function SuccessTick({ play }: { play: boolean }) {
  const reduce = useReducedMotion()
  if (!play || reduce) return <CheckCircle2 className="size-4 text-success-ink" aria-hidden="true" />
  return (
    <m.svg
      viewBox="0 0 24 24"
      className="size-4 text-success-ink"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      initial={{ scale: 0.6, opacity: 0 }}
      animate={{ scale: 1, opacity: 1 }}
      transition={{ duration: DURATION.fast, ease: EASE_OUT, delay: 0.1 }}
    >
      <circle cx="12" cy="12" r="10" />
      <m.path
        d="m9 12 2 2 4-4"
        initial={{ pathLength: 0 }}
        animate={{ pathLength: 1 }}
        transition={{ duration: DURATION.slow, ease: EASE_OUT, delay: 0.22 }}
      />
    </m.svg>
  )
}

/**
 * Confirmation styled as the hotel's key card: monogram, magnetic stripe and the HF reference
 * large enough to read out at the desk. Cancelled bookings get a plain card in the error tone.
 */
export function ConfirmationCard({ booking, hotelName, celebrate = false }: { booking: BookingConfirmation; hotelName: string; celebrate?: boolean }) {
  const cancelled = booking.action === 'cancel'
  if (cancelled) {
    return (
      <div className="w-full max-w-sm rounded-xl border border-error/40 bg-error-soft p-3.5" aria-label="Booking cancelled">
        <p className="mb-1 flex items-center gap-1.5 font-semibold text-error-ink">
          <XCircle className="size-5" aria-hidden="true" /> Booking cancelled
        </p>
        <p className="mb-2 text-sm">
          Reference <span className="num font-semibold">{booking.reference}</span>
        </p>
        <Stay checkIn={booking.check_in} checkOut={booking.check_out} adults={booking.adults} kids={booking.children} roomType={booking.room_type} />
      </div>
    )
  }
  const title = booking.action === 'create' ? 'Booking confirmed' : booking.action === 'extend' ? 'Stay extended' : 'Booking changed'
  return (
    <div className="w-full max-w-sm" aria-label={title}>
      <div className="keycard relative overflow-hidden rounded-2xl border border-line bg-surface shadow-card">
        <div className="h-6 bg-stripe" aria-hidden="true" />
        <div className="flex items-start justify-between gap-3 px-4 pt-3">
          <div>
            <p className="font-display text-sm font-semibold">{hotelName}</p>
            <p className="mt-0.5 flex w-fit items-center gap-1 rounded-full bg-success-soft py-0.5 pr-2 pl-1 text-xs font-medium text-success-ink">
              <SuccessTick play={celebrate} /> {title}
            </p>
          </div>
          <Monogram name={hotelName} size="sm" />
        </div>
        <p className="px-4 pt-3 text-xs text-muted">Your reference</p>
        <p className="num px-4 font-display text-4xl font-semibold leading-tight tracking-wide" aria-label={`Reference ${booking.reference}`}>
          {booking.reference}
        </p>
        <p className="px-4 pt-1 text-sm">{booking.guest_name}</p>
        <div className="mx-4 mt-3 border-t border-dashed border-line-strong pt-3 pb-4">
          <Stay checkIn={booking.check_in} checkOut={booking.check_out} adults={booking.adults} kids={booking.children} roomType={booking.room_type} />
          <p className="mt-1 text-xs text-muted">
            Check-in from {formatTime(booking.checkin_time)}, checkout by {formatTime(booking.checkout_time)} (hotel time)
          </p>
        </div>
      </div>
      <div className="mt-2 rounded-xl border border-line bg-surface px-3.5 py-2.5 shadow-card">
        <PriceLines quote={booking} extras={booking.extras} total={booking.price_total} />
      </div>
      <p className="mt-2 text-xs text-muted">Keep your reference and phone number to change or cancel this booking.</p>
    </div>
  )
}
