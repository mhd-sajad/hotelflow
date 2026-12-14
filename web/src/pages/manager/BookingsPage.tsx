/** Bookings tab (SPEC §11.1): list/filter, check-in, check-out, cancel. Phones masked (SEC-08). */
import { Search } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { api, type Booking, type BookingFilter, type BookingStatus } from '@/api'
import { BookingStatusBadge } from '@/components/badges'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Empty, ErrorBox, Loading } from '@/components/ui/feedback'
import { Input, Select } from '@/components/ui/form'
import { Table, Td, Th } from '@/components/ui/table'
import { formatDate } from '@/lib/dates'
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
  useLive((e) => e.type === 'booking' && reload())
  const highlight = params.get('id')

  async function run() {
    if (!confirm) return
    setBusy(true)
    setActionError(null)
    try {
      await api.bookingAction(slug, token, confirm.booking.id, confirm.action)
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
      <div className="mb-4 flex flex-wrap items-end gap-2">
        <div className="relative">
          <Search className="absolute top-2.5 left-2.5 size-4 text-slate-400" />
          <Input aria-label="Search" placeholder="Reference or guest name" className="w-64 pl-8" value={filter.q} onChange={(e) => setFilter((f) => ({ ...f, q: e.target.value }))} />
        </div>
        <Select aria-label="Status" className="w-40" value={filter.status} onChange={(e) => setFilter((f) => ({ ...f, status: e.target.value as BookingStatus | '' }))}>
          <option value="">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s.replace('_', ' ')}
            </option>
          ))}
        </Select>
        <label className="text-xs text-slate-500">
          Staying from
          <Input type="date" className="w-40" value={filter.from ?? ''} onChange={(e) => setFilter((f) => ({ ...f, from: e.target.value || undefined }))} />
        </label>
        <label className="text-xs text-slate-500">
          to
          <Input type="date" className="w-40" value={filter.to ?? ''} onChange={(e) => setFilter((f) => ({ ...f, to: e.target.value || undefined }))} />
        </label>
        {highlight && (
          <Button variant="ghost" size="sm" onClick={() => setParams({})}>
            Clear highlight
          </Button>
        )}
      </div>
      <ErrorBox error={error} />
      {loading && !data && <Loading />}
      {data && data.length === 0 && <Empty>No bookings match.</Empty>}
      {data && data.length > 0 && (
        <Table>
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
              <tr key={b.id} className={cn(highlight === b.id && 'bg-amber-50')}>
                <Td className="font-mono text-xs">
                  {b.reference}
                  <div className="font-sans text-slate-500">{b.channel}</div>
                </Td>
                <Td>
                  {b.guest_name}
                  <div className="text-xs text-slate-500">{b.phone_masked}</div>
                </Td>
                <Td>
                  {b.room_type} {b.room_number}
                </Td>
                <Td className="whitespace-nowrap">
                  {formatDate(b.check_in)} → {formatDate(b.check_out)}
                  <div className="text-xs text-slate-500">
                    {b.adults} adult{b.adults > 1 ? 's' : ''}
                    {b.children ? `, ${b.children} children` : ''}
                  </div>
                </Td>
                <Td className="text-xs">{b.extras.length ? b.extras.map((e) => `${e.name} × ${e.quantity}`).join(', ') : '—'}</Td>
                <Td className="text-right tabular-nums">{formatInr(b.price_total)}</Td>
                <Td>
                  <BookingStatusBadge status={b.status} />
                </Td>
                <Td className="whitespace-nowrap">
                  {b.status === 'confirmed' && (
                    <>
                      <Button size="sm" variant="outline" onClick={() => setConfirm({ booking: b, action: 'check-in' })}>
                        Check in
                      </Button>{' '}
                      <Button size="sm" variant="ghost" className="text-red-700" onClick={() => setConfirm({ booking: b, action: 'cancel' })}>
                        Cancel
                      </Button>
                    </>
                  )}
                  {b.status === 'checked_in' && (
                    <Button size="sm" variant="outline" onClick={() => setConfirm({ booking: b, action: 'check-out' })}>
                      Check out
                    </Button>
                  )}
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
