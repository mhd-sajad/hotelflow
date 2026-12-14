/**
 * Rooms (grid) tab (SPEC §11.1, AC-13), drawn as the key rack behind a reception desk: one key
 * tag per room, one rail per floor, grouped by type, for any night (default tonight). Every tag
 * says its state in words (Free, Booked with the guest's name, Out of service); colour only
 * repeats it. A live booking event reloads the rack, so a chat booking flips its tag live.
 */
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { api, type Booking, type RoomGridTile } from '@/api'
import { BookingStatusBadge } from '@/components/badges'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Dialog } from '@/components/ui/dialog'
import { ErrorBox, Loading } from '@/components/ui/feedback'
import { Input } from '@/components/ui/form'
import { addDays, formatDate, hotelToday } from '@/lib/dates'
import { formatInr } from '@/lib/money'
import { cn } from '@/lib/utils'
import { useLive, useManager, useManagerData } from './context'

const TAG: Record<RoomGridTile['state'], string> = {
  free: 'border-success/50 bg-surface hover:bg-success-soft',
  booked: 'border-error bg-error-soft hover:brightness-[0.97]',
  out_of_service: 'border-dashed border-line-strong bg-surface-2 text-muted hover:bg-line',
}
const STATE_INK: Record<RoomGridTile['state'], string> = {
  free: 'text-success-ink',
  booked: 'text-error-ink',
  out_of_service: 'text-muted',
}
const STATE_TEXT = { free: 'Free', booked: 'Booked', out_of_service: 'Out of service' }

export function RoomGridPage() {
  const { slug, token, timezone, handleError } = useManager()
  const [date, setDate] = useState(() => hotelToday(timezone))
  const [flash, setFlash] = useState<string | null>(null)
  const [selected, setSelected] = useState<RoomGridTile | null>(null)
  const { data, error, loading, reload } = useManagerData((s, t) => api.getRoomGrid(s, t, date), [date])

  useLive((e) => {
    if (e.type === 'booking') {
      reload()
      setFlash(e.booking.room_id)
      setTimeout(() => setFlash(null), 3000)
    }
  })

  const groups = new Map<string, Map<number, RoomGridTile[]>>()
  for (const r of data?.rooms ?? []) {
    const byFloor = groups.get(r.room_type) ?? new Map<number, RoomGridTile[]>()
    byFloor.set(r.floor, [...(byFloor.get(r.floor) ?? []), r])
    groups.set(r.room_type, byFloor)
  }
  const counts = { free: 0, booked: 0, out_of_service: 0 }
  for (const r of data?.rooms ?? []) counts[r.state] += 1

  async function setStatus(tile: RoomGridTile, status: 'ready' | 'out_of_service') {
    try {
      const rooms = await api.listRooms(slug, token)
      const room = rooms.find((r) => r.id === tile.room_id)!
      await api.updateRoom(slug, token, room.id, { ...room, status })
      setSelected(null)
      reload()
    } catch (e) {
      handleError(e)
    }
  }

  return (
    <div>
      <PageHeader
        title="Rooms"
        description={`Night of ${formatDate(date)}`}
        actions={
          <>
            <Button variant="outline" size="icon" aria-label="Previous night" onClick={() => setDate((d) => addDays(d, -1))}>
              <ChevronLeft />
            </Button>
            <Input type="date" aria-label="Night" value={date} onChange={(e) => e.target.value && setDate(e.target.value)} className="w-40" />
            <Button variant="outline" size="icon" aria-label="Next night" onClick={() => setDate((d) => addDays(d, 1))}>
              <ChevronRight />
            </Button>
            <Button variant="ghost" onClick={() => setDate(hotelToday(timezone))}>
              Tonight
            </Button>
          </>
        }
      />
      <p className="mb-4 text-sm" aria-live="polite">
        <span className="num font-semibold text-success-ink">{counts.free} free</span>,{' '}
        <span className="num font-semibold text-error-ink">{counts.booked} booked</span>,{' '}
        <span className="num font-semibold text-muted">{counts.out_of_service} out of service</span>
      </p>
      <ErrorBox error={error} />
      {loading && !data && <Loading />}
      {data && (
        <div className="rounded-2xl border-2 border-brass/60 bg-surface-2 p-3 sm:p-5">
          {[...groups].map(([type, floors]) => (
            <section key={type} className="mb-5 last:mb-0">
              <h2 className="mb-2 text-lg font-semibold">{type}</h2>
              {[...floors]
                .sort(([a], [b]) => a - b)
                .map(([floor, tiles]) => (
                  <div key={floor} className="mb-3 last:mb-0">
                    <p className="mb-1 text-xs text-muted">{floor === 0 ? 'Ground floor' : `Floor ${floor}`}</p>
                    {/* The rail the keys hang from */}
                    <div className="relative">
                      <div className="absolute inset-x-0 top-1.5 h-1 rounded-full bg-brass/70" aria-hidden="true" />
                      <ul className="relative flex flex-wrap gap-2.5">
                        {tiles.map((t) => (
                          <li key={t.room_id}>
                            <button
                              type="button"
                              onClick={() => setSelected(t)}
                              aria-label={`Room ${t.number}: ${STATE_TEXT[t.state]}${t.guest_name ? `, ${t.guest_name}` : ''}`}
                              className={cn(
                                'relative flex h-[92px] w-[86px] cursor-pointer flex-col items-center rounded-t-lg rounded-b-2xl border-2 px-1 pt-5 pb-1.5 transition-colors',
                                TAG[t.state],
                                flash === t.room_id && 'ring-4 ring-primary motion-safe:animate-pulse',
                              )}
                            >
                              <span className="absolute top-1 left-1/2 size-2.5 -translate-x-1/2 rounded-full border-2 border-brass bg-surface-2" aria-hidden="true" />
                              <span className="num font-display text-xl leading-none font-semibold">{t.number}</span>
                              <span className={cn('mt-1 text-[11px] leading-tight font-semibold', STATE_INK[t.state])}>{STATE_TEXT[t.state]}</span>
                              {t.guest_name && <span className="mt-0.5 max-w-full truncate text-[11px] leading-tight">{t.guest_name}</span>}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>
                ))}
            </section>
          ))}
        </div>
      )}
      <Dialog open={!!selected} onClose={() => setSelected(null)} title={selected ? `Room ${selected.number}, ${selected.room_type}` : ''}>
        {selected && <TileDetail tile={selected} date={date} onStatus={(s) => void setStatus(selected, s)} />}
      </Dialog>
    </div>
  )
}

function TileDetail({ tile, date, onStatus }: { tile: RoomGridTile; date: string; onStatus: (s: 'ready' | 'out_of_service') => void }) {
  const { data: bookings } = useManagerData(
    (s, t) => (tile.booking_id ? api.listBookings(s, t, { from: date, to: addDays(date, 1) }) : Promise.resolve([] as Booking[])),
    [tile.booking_id, date],
  )
  if (tile.state === 'free') {
    return (
      <div className="flex flex-col gap-3 text-sm">
        <p>This room is free for the night of {formatDate(date)}.</p>
        <Button variant="outline" onClick={() => onStatus('out_of_service')}>
          Mark out of service
        </Button>
      </div>
    )
  }
  if (tile.state === 'out_of_service') {
    return (
      <div className="flex flex-col gap-3 text-sm">
        <p>This room is out of service and can't be booked.</p>
        <Button onClick={() => onStatus('ready')}>Mark ready</Button>
      </div>
    )
  }
  const b = bookings?.find((x) => x.id === tile.booking_id)
  if (!b) return <Loading />
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p className="flex items-center gap-2 text-base font-semibold">
        {b.reference} <BookingStatusBadge status={b.status} />
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted">Guest</dt>
        <dd>{b.guest_name}</dd>
        <dt className="text-muted">Phone</dt>
        <dd className="num">{b.phone_masked}</dd>
        <dt className="text-muted">Stay</dt>
        <dd>
          {formatDate(b.check_in)} to {formatDate(b.check_out)}
        </dd>
        <dt className="text-muted">Guests</dt>
        <dd>
          {b.adults} adult{b.adults > 1 ? 's' : ''}
          {b.children ? `, ${b.children} children` : ''}
        </dd>
        <dt className="text-muted">Booked via</dt>
        <dd>{b.channel}</dd>
      </dl>
      {b.extras.length > 0 && <p>Extras: {b.extras.map((e) => `${e.name} × ${e.quantity}`).join(', ')}</p>}
      <p className="font-medium">
        Total <span className="num">{formatInr(b.price_total)}</span>, paid at the hotel
      </p>
      <Link to={`../bookings?id=${b.id}`} relative="path" className={buttonVariants({ variant: 'outline', size: 'sm', className: 'mt-2 self-start' })}>
        Open in bookings
      </Link>
    </div>
  )
}
