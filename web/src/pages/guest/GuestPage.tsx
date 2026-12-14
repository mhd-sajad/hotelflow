/**
 * Guest page `/{hotel}` (SPEC §11): the guest's only page, no login.
 * Desktop: split screen, hotel header + room-type cards left, chat right.
 * Mobile: full-screen chat with a collapsible room-cards strip at the top.
 */
import { BedDouble, ChevronDown, Clock } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useParams } from 'react-router'
import { api, ApiError } from '@/api'
import { MockBanner } from '@/components/MockBanner'
import { RoomCard } from '@/components/RoomCard'
import { ErrorBox, Loading } from '@/components/ui/feedback'
import { formatTime } from '@/lib/dates'
import { useAsync } from '@/lib/useAsync'
import { cn } from '@/lib/utils'
import { NotFound } from '@/pages/NotFound'
import { ChatPanel } from './ChatPanel'

export function GuestPage() {
  const { hotel: slug = '' } = useParams()
  const { data: hotel, error, loading } = useAsync(() => api.getHotelPublic(slug), [slug])
  const [roomsOpen, setRoomsOpen] = useState(false)
  useEffect(() => {
    if (hotel) document.title = `${hotel.name} · Chat with reception`
  }, [hotel])

  if (loading && !hotel) return <Loading />
  if (error instanceof ApiError && error.status === 404) return <NotFound what="hotel" />
  if (error || !hotel) return <ErrorBox error={error} className="m-6" />

  return (
    <div className="flex h-dvh flex-col">
      <MockBanner />
      <div className="flex min-h-0 flex-1 lg:grid lg:grid-cols-[minmax(340px,420px)_1fr]">
        {/* Desktop left column */}
        <aside className="hidden min-h-0 flex-col border-r border-slate-200 bg-slate-50 lg:flex">
          <header className="border-b border-slate-200 bg-white p-5">
            <h1 className="text-2xl font-bold">{hotel.name}</h1>
            <p className="mt-1 text-sm text-slate-600">{hotel.tagline}</p>
            <p className="mt-2 flex items-center gap-1.5 text-xs text-slate-500">
              <Clock className="size-3.5" /> Check-in from {formatTime(hotel.checkin_time)} · Checkout by {formatTime(hotel.checkout_time)}
            </p>
          </header>
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">Our rooms</h2>
            {hotel.room_types.map((r) => (
              <RoomCard key={r.id} room={r} />
            ))}
          </div>
        </aside>

        {/* Mobile header + collapsible room strip, then chat */}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <div className="border-b border-slate-200 bg-white lg:hidden">
            <div className="flex items-center justify-between px-4 py-2">
              <h1 className="text-lg font-bold">{hotel.name}</h1>
              <button
                type="button"
                className="flex items-center gap-1 text-sm font-medium text-brand-700"
                aria-expanded={roomsOpen}
                aria-controls="room-strip"
                onClick={() => setRoomsOpen((o) => !o)}
              >
                <BedDouble className="size-4" /> Rooms
                <ChevronDown className={cn('size-4 transition-transform', roomsOpen && 'rotate-180')} />
              </button>
            </div>
            {roomsOpen && (
              <div id="room-strip" className="flex gap-2 overflow-x-auto px-4 pb-3">
                {hotel.room_types.map((r) => (
                  <RoomCard key={r.id} room={r} compact />
                ))}
              </div>
            )}
          </div>
          <ChatPanel hotel={hotel} className="min-h-0 flex-1" />
        </div>
      </div>
    </div>
  )
}
