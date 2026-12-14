/**
 * Rooms (grid) tab (SPEC §11.1, AC-13): one tile per room, grouped by type and floor, for any
 * night (default tonight). Green = free, red = booked, grey = out of service. A live booking
 * event reloads the grid, so a chat booking turns its room red without a refresh.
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

const TILE: Record<RoomGridTile['state'], string> = {
  free: 'border-emerald-300 bg-emerald-100 text-emerald-900 hover:bg-emerald-200',
  booked: 'border-red-300 bg-red-500 text-white hover:bg-red-600',
  out_of_service: 'border-slate-300 bg-slate-200 text-slate-600 hover:bg-slate-300',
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
      <div className="mb-4 flex flex-wrap gap-4 text-sm">
        <Legend className="bg-emerald-100 border-emerald-300" label={`Free (${counts.free})`} />
        <Legend className="bg-red-500 border-red-300" label={`Booked (${counts.booked})`} />
        <Legend className="bg-slate-200 border-slate-300" label={`Out of service (${counts.out_of_service})`} />
      </div>
      <ErrorBox error={error} />
      {loading && !data && <Loading />}
      <div className="flex flex-col gap-6">
        {[...groups].map(([type, floors]) => (
          <section key={type}>
            <h2 className="mb-2 font-semibold">{type}</h2>
            {[...floors].sort(([a], [b]) => a - b).map(([floor, tiles]) => (
              <div key={floor} className="mb-2 flex items-center gap-3">
                <span className="w-16 shrink-0 text-xs text-slate-500">{floor === 0 ? 'Ground' : `Floor ${floor}`}</span>
                <div className="flex flex-wrap gap-2">
                  {tiles.map((t) => (
                    <button
                      key={t.room_id}
                      type="button"
                      onClick={() => setSelected(t)}
                      aria-label={`Room ${t.number}: ${STATE_TEXT[t.state]}${t.guest_name ? `, ${t.guest_name}` : ''}`}
                      className={cn(
                        'flex h-16 w-20 flex-col items-center justify-center rounded-lg border text-sm font-semibold transition-colors',
                        TILE[t.state],
                        flash === t.room_id && 'ring-4 ring-amber-400 animate-pulse',
                      )}
                    >
                      {t.number}
                      <span className="max-w-full truncate px-1 text-[10px] font-normal">{t.guest_name ?? STATE_TEXT[t.state]}</span>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </section>
        ))}
      </div>
      <Dialog open={!!selected} onClose={() => setSelected(null)} title={selected ? `Room ${selected.number} · ${selected.room_type}` : ''}>
        {selected && <TileDetail tile={selected} date={date} onStatus={(s) => void setStatus(selected, s)} />}
      </Dialog>
    </div>
  )
}

function Legend({ className, label }: { className: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={cn('size-4 rounded border', className)} /> {label}
    </span>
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
      <p>
        {b.guest_name} · {b.phone_masked}
      </p>
      <p>
        {formatDate(b.check_in)} → {formatDate(b.check_out)} · {b.adults} adult{b.adults > 1 ? 's' : ''}
        {b.children ? `, ${b.children} children` : ''}
      </p>
      {b.extras.length > 0 && <p>Extras: {b.extras.map((e) => `${e.name} × ${e.quantity}`).join(', ')}</p>}
      <p className="font-medium">Total {formatInr(b.price_total)} · pay at hotel · via {b.channel}</p>
      <Link to={`../bookings?id=${b.id}`} relative="path" className={buttonVariants({ variant: 'outline', size: 'sm', className: 'mt-2 self-start' })}>
        Open in bookings
      </Link>
    </div>
  )
}
