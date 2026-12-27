/**
 * Rooms (grid) tab (SPEC §11.1, AC-13), drawn as the key rack behind a reception desk: one key
 * tag per room, one rail per floor, grouped by type, for any night (default tonight). Every tag
 * says its state in words (Free, Booked with the guest's name, Out of service); colour only
 * repeats it. A live booking event reloads the rack, so a chat booking flips its tag live.
 */
import { CircleCheck, ChevronLeft, ChevronRight, User, Wrench } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { api, type Booking, type RoomGridTile } from '@/api'
import { BookingStatusBadge } from '@/components/badges'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { ErrorBox } from '@/components/ui/feedback'
import { Sheet } from '@/components/ui/sheet'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { toast } from '@/components/ui/toast-store'
import { Input } from '@/components/ui/form'
import { addDays, formatDate, hotelToday } from '@/lib/dates'
import { formatInr } from '@/lib/money'
import { partyText } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useLive, useManager, useManagerData } from './context'

const TAG: Record<RoomGridTile['state'], string> = {
  free: 'border-success/60 bg-surface hover:bg-success-soft',
  booked: 'border-error bg-error-soft hover:border-error-ink',
  out_of_service: 'border-dashed border-line-strong bg-surface-2 text-muted hover:bg-line',
}
const STATE_ICON = { free: CircleCheck, booked: User, out_of_service: Wrench }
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
    if (e.type === 'resync') reload()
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
      toast({ title: status === 'ready' ? `Room ${tile.number} is ready` : `Room ${tile.number} is out of service`, tone: 'success' })
    } catch (e) {
      handleError(e)
      toast({ title: `Couldn't update room ${tile.number}`, description: e instanceof Error ? e.message : undefined, tone: 'error' })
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
      <ErrorBox error={error} onRetry={reload} className="mb-3" />
      {loading && !data && <RackSkeleton />}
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
                              aria-haspopup="dialog"
                              className={cn(
                                // A key swings a little on hover; state colours cross-fade (200 ms) when a booking flips it.
                                'relative flex h-[92px] w-[86px] origin-top cursor-pointer flex-col items-center rounded-t-lg rounded-b-2xl border-2 px-1 pt-5 pb-1.5 transition-[background-color,border-color,color,box-shadow,transform] duration-200 ease-out hover:shadow-card-hover motion-safe:hover:translate-y-0.5 motion-safe:hover:rotate-1',
                                TAG[t.state],
                                selected?.room_id === t.room_id && 'ring-2 ring-focus ring-offset-2 ring-offset-surface-2',
                                flash === t.room_id && 'ring-4 ring-primary motion-safe:animate-pulse',
                              )}
                            >
                              <span className="absolute top-1 left-1/2 size-2.5 -translate-x-1/2 rounded-full border-2 border-brass bg-surface-2" aria-hidden="true" />
                              <span className="num font-display text-xl leading-none font-semibold">{t.number}</span>
                              <span className={cn('mt-1 text-center text-[11px] leading-tight font-semibold', STATE_INK[t.state])}>
                                <StateIcon state={t.state} />
                                {STATE_TEXT[t.state]}
                              </span>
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
      <Sheet
        open={!!selected}
        onClose={() => setSelected(null)}
        title={selected ? `Room ${selected.number}` : ''}
        description={selected ? `${selected.room_type}, night of ${formatDate(date)}` : undefined}
      >
        {selected && <TileDetail tile={selected} date={date} onStatus={(s) => void setStatus(selected, s)} />}
      </Sheet>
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
      <div className="flex flex-col gap-4 text-sm">
        <StateBanner state="free" />
        <p>This room is free for the night of {formatDate(date)}.</p>
        <Button variant="outline" className="self-start" onClick={() => onStatus('out_of_service')}>
          <Wrench /> Mark out of service
        </Button>
      </div>
    )
  }
  if (tile.state === 'out_of_service') {
    return (
      <div className="flex flex-col gap-4 text-sm">
        <StateBanner state="out_of_service" />
        <p>This room is out of service and can't be booked.</p>
        <Button className="self-start" onClick={() => onStatus('ready')}>
          <CircleCheck /> Mark ready
        </Button>
      </div>
    )
  }
  const b = bookings?.find((x) => x.id === tile.booking_id)
  if (!b)
    return (
      <div className="flex flex-col gap-4">
        <StateBanner state="booked" />
        <span className="sr-only" role="status">
          Loading…
        </span>
        <SkeletonText lines={5} />
      </div>
    )
  return (
    <div className="flex flex-col gap-3 text-sm">
      <StateBanner state="booked" />
      <p className="flex flex-wrap items-center gap-2">
        <span className="num font-display text-2xl font-semibold">{b.reference}</span> <BookingStatusBadge status={b.status} />
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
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
          {partyText(b.adults, b.children)}
        </dd>
        <dt className="text-muted">Booked via</dt>
        <dd>{b.channel}</dd>
      </dl>
      {b.extras.length > 0 && <p>Extras: {b.extras.map((e) => `${e.name} × ${e.quantity}`).join(', ')}</p>}
      <p className="rounded-lg bg-surface-2 px-3 py-2 font-medium">
        Total <span className="num">{formatInr(b.price_total)}</span>, paid at the hotel
      </p>
      <Link to={`../bookings?id=${b.id}`} relative="path" className={buttonVariants({ variant: 'outline', size: 'sm', className: 'mt-1 self-start' })}>
        Open in bookings
      </Link>
    </div>
  )
}

function StateIcon({ state, className }: { state: RoomGridTile['state']; className?: string }) {
  const Icon = STATE_ICON[state]
  return <Icon className={cn('mr-0.5 inline size-3 shrink-0 align-[-2px]', className)} aria-hidden="true" />
}

/** The state again at the top of the side panel, in the same colour as the key tag. */
function StateBanner({ state }: { state: RoomGridTile['state'] }) {
  const tone = { free: 'bg-success-soft', booked: 'bg-error-soft', out_of_service: 'bg-surface-2 border border-dashed border-line-strong' }[state]
  return (
    <p className={cn('flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold', tone, STATE_INK[state])}>
      <StateIcon state={state} className="size-4" />
      {STATE_TEXT[state]}
    </p>
  )
}

function RackSkeleton() {
  return (
    <div className="rounded-2xl border-2 border-brass/40 bg-surface-2 p-3 sm:p-5">
      <span className="sr-only" role="status">
        Loading…
      </span>
      {[0, 1].map((g) => (
        <div key={g} className="mb-5 last:mb-0">
          <Skeleton className="mb-3 h-5 w-28 bg-line" />
          <div className="flex flex-wrap gap-2.5">
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-[92px] w-[86px] rounded-t-lg rounded-b-2xl bg-surface" />
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}
