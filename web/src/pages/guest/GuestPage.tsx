/**
 * Guest page `/{hotel}` (SPEC §11): the guest's only page, no login.
 * Desktop: split screen, the hotel's front desk on the left (monogram, times, room list with
 * photos) and the chat on the right. Mobile: full-screen chat with a collapsible room strip.
 */
import { ChevronDown } from 'lucide-react'
import { AnimatePresence, m } from 'motion/react'
import { useEffect, useState } from 'react'
import { useParams } from 'react-router'
import { api, ApiError } from '@/api'
import { MockBanner } from '@/components/MockBanner'
import { Monogram } from '@/components/Monogram'
import { RoomCard } from '@/components/RoomCard'
import { ThemeToggle } from '@/components/ThemeToggle'
import { ErrorBox } from '@/components/ui/feedback'
import { transition } from '@/components/ui/motion-presets'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { StickyHeader } from '@/components/ui/sticky-header'
import { formatTime } from '@/lib/dates'
import { useAsync } from '@/lib/useAsync'
import { cn } from '@/lib/utils'
import { NotFound } from '@/pages/NotFound'
import { ChatPanel } from './ChatPanel'

export function GuestPage() {
  const { hotel: slug = '' } = useParams()
  const { data: hotel, error, loading, reload } = useAsync(() => api.getHotelPublic(slug), [slug])
  const [roomsOpen, setRoomsOpen] = useState(false)
  useEffect(() => {
    if (hotel) document.title = `${hotel.name}: front desk`
  }, [hotel])

  if (loading && !hotel) return <GuestPageSkeleton />
  if (error instanceof ApiError && error.status === 404) return <NotFound what="hotel" />
  if (error || !hotel) return <ErrorBox error={error} onRetry={reload} className="m-6" />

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
          <StickyHeader position="static" className="border-b border-line lg:hidden">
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
                className="flex h-9 items-center gap-1 rounded-full px-3 text-sm font-medium text-accent-ink transition-colors duration-200 hover:bg-surface-2"
                aria-expanded={roomsOpen}
                aria-controls="room-strip"
                onClick={() => setRoomsOpen((o) => !o)}
              >
                Rooms
                <ChevronDown className={cn('size-4 transition-transform duration-200', roomsOpen && 'rotate-180')} />
              </button>
              <ThemeToggle />
            </div>
            <AnimatePresence initial={false}>
              {roomsOpen && (
                <m.div
                  key="rooms"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: 'auto', opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={transition}
                  className="overflow-hidden"
                >
                  <ul id="room-strip" className="flex snap-x snap-mandatory scroll-pl-4 gap-2.5 overflow-x-auto px-4 pt-1 pb-3" aria-label="Our rooms">
                    {hotel.room_types.map((r) => (
                      <li key={r.id} className="snap-start">
                        <RoomCard room={r} layout="tile" />
                      </li>
                    ))}
                  </ul>
                </m.div>
              )}
            </AnimatePresence>
          </StickyHeader>
          <ChatPanel hotel={hotel} className="min-h-0 flex-1" />
        </div>
      </div>
    </div>
  )
}

/** Loading state in the page's own shape (front desk column + chat), not a bare spinner. */
function GuestPageSkeleton() {
  return (
    <div className="fixed inset-0 flex flex-col bg-bg lg:grid lg:grid-cols-[minmax(360px,440px)_1fr]">
      <span className="sr-only" role="status">
        Loading…
      </span>
      <div className="hidden flex-col gap-5 border-r border-line p-6 lg:flex">
        <div className="flex items-center gap-4">
          <Skeleton className="size-14 rounded-full" />
          <SkeletonText lines={2} className="flex-1" />
        </div>
        <Skeleton className="h-14 w-full rounded-lg" />
        <Skeleton className="aspect-[16/10] w-full rounded-lg" />
        <SkeletonText lines={2} />
      </div>
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex items-center gap-3 border-b border-line px-4 py-3 lg:hidden">
          <Skeleton className="size-10 rounded-full" />
          <SkeletonText lines={2} className="flex-1" />
        </div>
        <div className="flex flex-1 flex-col gap-3 bg-surface p-4">
          <div className="mx-auto flex w-full max-w-2xl items-end gap-2">
            <Skeleton className="size-8 shrink-0 rounded-full" />
            <Skeleton className="h-16 w-3/4 max-w-md rounded-2xl" />
          </div>
        </div>
        <div className="border-t border-line bg-surface p-3">
          <Skeleton className="h-11 w-full rounded-full" />
        </div>
      </div>
    </div>
  )
}
