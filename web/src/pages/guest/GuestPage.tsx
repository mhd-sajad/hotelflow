/**
 * Guest page `/{hotel}` (SPEC §11): the guest's only page, no login.
 * Desktop: split screen, the hotel's front desk on the left (monogram, times, room list with
 * photos) and the chat on the right. Mobile: full-screen chat with a collapsible room strip.
 */
import { ChevronDown } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useParams } from 'react-router'
import { api, ApiError } from '@/api'
import { MockBanner } from '@/components/MockBanner'
import { Monogram } from '@/components/Monogram'
import { RoomCard } from '@/components/RoomCard'
import { ThemeToggle } from '@/components/ThemeToggle'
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
    if (hotel) document.title = `${hotel.name}: front desk`
  }, [hotel])

  if (loading && !hotel) return <Loading />
  if (error instanceof ApiError && error.status === 404) return <NotFound what="hotel" />
  if (error || !hotel) return <ErrorBox error={error} className="m-6" />

  return (
    <div className="fixed inset-0 flex flex-col overflow-hidden bg-bg">
      <MockBanner />
      <div className="flex min-h-0 flex-1 lg:grid lg:grid-cols-[minmax(360px,440px)_1fr]">
        {/* Desktop: the front desk column */}
        <aside className="hidden min-h-0 flex-col border-r border-line lg:flex">
          <header className="flex items-start gap-4 px-6 pt-6 pb-5">
            <Monogram name={hotel.name} size="lg" />
            <div className="min-w-0 flex-1">
              <h1 className="text-3xl leading-tight font-semibold">{hotel.name}</h1>
              {hotel.tagline && <p className="mt-1 text-muted">{hotel.tagline}</p>}
            </div>
            <ThemeToggle />
          </header>
          <dl className="mx-6 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line text-sm">
            <div className="bg-surface px-3 py-2">
              <dt className="text-xs text-muted">Check-in from</dt>
              <dd className="num font-semibold">{formatTime(hotel.checkin_time)}</dd>
            </div>
            <div className="bg-surface px-3 py-2">
              <dt className="text-xs text-muted">Checkout by</dt>
              <dd className="num font-semibold">{formatTime(hotel.checkout_time)}</dd>
            </div>
          </dl>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 pt-6 pb-8">
            <h2 className="mb-3 text-lg font-semibold">Our rooms</h2>
            <div className="space-y-7">
              {hotel.room_types.map((r) => (
                <RoomCard key={r.id} room={r} />
              ))}
            </div>
          </div>
        </aside>

        {/* Mobile header + collapsible room strip, then chat */}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <div className="border-b border-line bg-surface lg:hidden">
            <div className="flex items-center gap-3 px-4 py-2">
              <Monogram name={hotel.name} />
              <div className="min-w-0 flex-1">
                <h1 className="truncate text-lg leading-tight font-semibold">{hotel.name}</h1>
                <p className="num text-xs text-muted">
                  Check-in {formatTime(hotel.checkin_time)}, checkout {formatTime(hotel.checkout_time)}
                </p>
              </div>
              <button
                type="button"
                className="flex h-9 items-center gap-1 rounded-full px-2 text-sm font-medium text-accent-ink hover:bg-surface-2"
                aria-expanded={roomsOpen}
                aria-controls="room-strip"
                onClick={() => setRoomsOpen((o) => !o)}
              >
                Rooms
                <ChevronDown className={cn('size-4 transition-transform', roomsOpen && 'rotate-180')} />
              </button>
              <ThemeToggle />
            </div>
            {roomsOpen && (
              <div id="room-strip" className="flex gap-2 overflow-x-auto px-4 pb-3">
                {hotel.room_types.map((r) => (
                  <RoomCard key={r.id} room={r} layout="tile" />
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
