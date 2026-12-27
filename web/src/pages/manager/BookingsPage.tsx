/** Bookings tab (SPEC §11.1): list/filter, check-in, check-out, cancel. Phones masked (SEC-08). */
import { Search } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { api, type Booking, type BookingFilter, type BookingStatus } from '@/api'
import { BookingStatusBadge } from '@/components/badges'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Empty, ErrorBox } from '@/components/ui/feedback'
import { Skeleton } from '@/components/ui/skeleton'
import { toast } from '@/components/ui/toast-store'
import { Input, Select } from '@/components/ui/form'
import { Table, Td, Th } from '@/components/ui/table'
import { formatDate } from '@/lib/dates'
import { bookingStatusText, partyText } from '@/lib/labels'
import { formatInr } from '@/lib/money'
import { cn } from '@/lib/utils'
import { useLive, useManager, useManagerData } from './context'

type Action = 'check-in' | 'check-out' | 'cancel'
const STATUSES: BookingStatus[] = ['confirmed', 'checked_in', 'completed', 'cancelled', 'no_show']

export function BookingsPage() {
  const { slug, token, handleError } = useManager()
  const [params, setParams] = useSearchParams()
  const [filter, setFilter] = useState<BookingFilter>({ q: '', status: '' })
  const [confirm, setConfirm] = useState<{ booking: Booking; action: Action } | null>(null)
  const [actionError, setActionError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const { data, error, loading, reload } = useManagerData((s, t) => api.listBookings(s, t, filter), [filter.q, filter.status, filter.from, filter.to])
  useLive((e) => (e.type === 'booking' || e.type === 'resync') && reload())
  const highlight = params.get('id')

  async function run() {
    if (!confirm) return
    setBusy(true)
    setActionError(null)
    try {
      await api.bookingAction(slug, token, confirm.booking.id, confirm.action)
      toast({ title: DONE_LABEL[confirm.action], description: `${confirm.booking.reference}, ${confirm.booking.guest_name}`, tone: 'success' })
      setConfirm(null)
      reload()
    } catch (e) {
      handleError(e)
      setActionError(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <PageHeader title="Bookings" description="All stays. Phone numbers show only the last 4 digits." />
      <div className="mb-4 grid grid-cols-2 items-end gap-2 sm:flex sm:flex-wrap">
        <div className="relative col-span-2 sm:w-auto">
          <Search className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted" aria-hidden="true" />
          <Input aria-label="Search" placeholder="Reference or guest name" className="w-full pl-8 sm:w-64" value={filter.q} onChange={(e) => setFilter((f) => ({ ...f, q: e.target.value }))} />
        </div>
        <Select aria-label="Status" className="col-span-2 w-full sm:w-40" value={filter.status} onChange={(e) => setFilter((f) => ({ ...f, status: e.target.value as BookingStatus | '' }))}>
          <option value="">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {bookingStatusText(s)}
            </option>
          ))}
        </Select>
        <label className="flex min-w-0 flex-col gap-1 text-xs text-muted">
          Staying from
          <Input type="date" className="w-full sm:w-40" value={filter.from ?? ''} onChange={(e) => setFilter((f) => ({ ...f, from: e.target.value || undefined }))} />
        </label>
        <label className="flex min-w-0 flex-col gap-1 text-xs text-muted">
          to
          <Input type="date" className="w-full sm:w-40" value={filter.to ?? ''} onChange={(e) => setFilter((f) => ({ ...f, to: e.target.value || undefined }))} />
        </label>
        {highlight && (
          <Button variant="ghost" size="sm" onClick={() => setParams({})}>
            Clear highlight
          </Button>
        )}
      </div>
      <ErrorBox error={error} onRetry={reload} className="mb-3" />
      {loading && !data && (
        <div className="flex flex-col gap-2">
          <span className="sr-only" role="status">
            Loading…
          </span>
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-16 w-full rounded-lg" />
          ))}
        </div>
      )}
      {data && data.length === 0 && <Empty>No bookings match.</Empty>}
      {data && data.length > 0 && (
        // Phones and small tablets: one bordered list, no sideways scrolling (Day 6 QA).
        <ul className="flex flex-col gap-3 lg:hidden">
          {data.map((b) => (
            <li
              key={b.id}
              className={cn(
                'rounded-xl border bg-surface p-4 text-sm shadow-card transition-colors duration-200',
                highlight === b.id ? 'border-primary bg-primary-soft' : 'border-line',
              )}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate font-display text-lg leading-tight font-semibold">{b.guest_name}</p>
                  <p className="num mt-0.5 text-xs text-muted">
                    {b.reference}, {b.channel}, {b.phone_masked}
                  </p>
                </div>
                <BookingStatusBadge status={b.status} />
              </div>
              <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
                <dt className="text-muted">Room</dt>
                <dd className="min-w-0">
                  {b.room_type} {b.room_number}
                </dd>
                <dt className="text-muted">Stay</dt>
                <dd className="min-w-0">
                  {formatDate(b.check_in)} to {formatDate(b.check_out)}
                </dd>
                <dt className="text-muted">Guests</dt>
                <dd className="min-w-0">{partyText(b.adults, b.children)}</dd>
                {b.extras.length > 0 && (
                  <>
                    <dt className="text-muted">Extras</dt>
                    <dd className="min-w-0">{b.extras.map((e) => `${e.name} × ${e.quantity}`).join(', ')}</dd>
                  </>
                )}
              </dl>
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
                <span className="num text-base font-semibold">{formatInr(b.price_total)}</span>
                <span className="flex flex-wrap gap-1">
                  <Actions booking={b} onAction={(action) => setConfirm({ booking: b, action })} />
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}
      {data && data.length > 0 && (
        <Table className="rounded-xl border border-line bg-surface shadow-card max-lg:hidden">
          <thead>
            <tr>
              <Th>Reference</Th>
              <Th>Guest</Th>
              <Th>Room</Th>
              <Th>Stay</Th>
              <Th>Extras</Th>
              <Th className="text-right">Total</Th>
              <Th>Status</Th>
              <Th>
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {data.map((b) => (
              <tr key={b.id} className={cn('transition-colors duration-200 hover:bg-surface-2/60', highlight === b.id && 'bg-primary-soft hover:bg-primary-soft')}>
                <Td className="font-mono text-xs whitespace-nowrap">
                  {b.reference}
                  <div className="font-sans text-muted">{b.channel}</div>
                </Td>
                <Td>
                  {b.guest_name}
                  <div className="text-xs text-muted">{b.phone_masked}</div>
                </Td>
                <Td>
                  {b.room_type} {b.room_number}
                </Td>
                <Td>
                  <span className="whitespace-nowrap">{formatDate(b.check_in)} →</span>{' '}
                  <span className="whitespace-nowrap">{formatDate(b.check_out)}</span>
                  <div className="text-xs text-muted">{partyText(b.adults, b.children)}</div>
                </Td>
                <Td className="text-xs">{b.extras.length ? b.extras.map((e) => `${e.name} × ${e.quantity}`).join(', ') : '—'}</Td>
                <Td className="num text-right">{formatInr(b.price_total)}</Td>
                <Td>
                  <BookingStatusBadge status={b.status} />
                </Td>
                <Td>
                  <div className="flex flex-col items-end gap-1">
                    <Actions booking={b} onAction={(action) => setConfirm({ booking: b, action })} />
                  </div>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <Dialog open={!!confirm} onClose={() => setConfirm(null)} title={confirm ? `${ACTION_LABEL[confirm.action]} ${confirm.booking.reference}?` : ''}>
        {confirm && (
          <div className="flex flex-col gap-3 text-sm">
            <p>
              {confirm.booking.guest_name}, {confirm.booking.room_type} {confirm.booking.room_number}, {formatDate(confirm.booking.check_in)} →{' '}
              {formatDate(confirm.booking.check_out)}.
            </p>
            <ErrorBox error={actionError} />
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConfirm(null)}>
                Back
              </Button>
              <Button variant={confirm.action === 'cancel' ? 'destructive' : 'default'} disabled={busy} onClick={() => void run()}>
                {ACTION_LABEL[confirm.action]}
              </Button>
            </div>
          </div>
        )}
      </Dialog>
    </div>
  )
}

const ACTION_LABEL: Record<Action, string> = { 'check-in': 'Check in', 'check-out': 'Check out', cancel: 'Cancel booking' }
const DONE_LABEL: Record<Action, string> = { 'check-in': 'Guest checked in', 'check-out': 'Guest checked out', cancel: 'Booking cancelled' }

/** Front-desk actions for one booking: check in or cancel a confirmed stay, check out a guest. */
function Actions({ booking: b, onAction }: { booking: Booking; onAction: (a: Action) => void }) {
  if (b.status === 'confirmed')
    return (
      <>
        <Button size="sm" variant="outline" className="whitespace-nowrap" onClick={() => onAction('check-in')}>
          Check in
        </Button>
        <Button size="sm" variant="ghost" className="text-error-ink" onClick={() => onAction('cancel')}>
          Cancel
        </Button>
      </>
    )
  if (b.status === 'checked_in')
    return (
      <Button size="sm" variant="outline" className="whitespace-nowrap" onClick={() => onAction('check-out')}>
        Check out
      </Button>
    )
  return null
}
