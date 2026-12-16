/**
 * Housekeeping page `/{hotel}/housekeeping` (owner, 15 Dec: read-only staff view). Today's
 * departures and arrivals by room number, and the state of every room tonight. No guest names
 * or phones (SEC-08): the API leaves them out. Housekeeping and manager logins both open it.
 * The live feed is manager-only, so the page refreshes every minute and on demand.
 */
import { ArrowDownToLine, ArrowUpFromLine, CircleCheck, LogOut, RefreshCw, User, Wrench, type LucideIcon } from 'lucide-react'
import { useEffect } from 'react'
import { Link, useParams } from 'react-router'
import { api, ApiError, type HousekeepingMove, type HousekeepingRoom } from '@/api'
import { MockBanner } from '@/components/MockBanner'
import { Monogram } from '@/components/Monogram'
import { ThemeToggle } from '@/components/ThemeToggle'
import { Button } from '@/components/ui/button'
import { Empty, ErrorBox } from '@/components/ui/feedback'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { StickyHeader } from '@/components/ui/sticky-header'
import { useAuth } from '@/lib/auth'
import { formatDate, formatTime } from '@/lib/dates'
import { partyText } from '@/lib/labels'
import { useAsync } from '@/lib/useAsync'
import { cn } from '@/lib/utils'
import { Login } from '@/pages/manager/ManagerLayout'

const STATE_TEXT: Record<HousekeepingRoom['state'], string> = { free: 'Free', booked: 'Occupied', out_of_service: 'Out of service' }
const TAG: Record<HousekeepingRoom['state'], string> = {
  free: 'border-success/50 bg-surface',
  booked: 'border-error bg-error-soft',
  out_of_service: 'border-dashed border-line-strong bg-surface-2 text-muted',
}
const STATE_INK: Record<HousekeepingRoom['state'], string> = { free: 'text-success-ink', booked: 'text-error-ink', out_of_service: 'text-muted' }
const MOVE_STATUS: Record<string, string> = {
  confirmed: 'expected',
  checked_in: 'checked in',
  completed: 'checked out',
}

const STATE_ICON: Record<HousekeepingRoom['state'], LucideIcon> = { free: CircleCheck, booked: User, out_of_service: Wrench }

export function HousekeepingPage() {
  const { hotel: slug = '' } = useParams()
  const { session, signOut } = useAuth()
  if (!session || session.hotel_slug !== slug) return <Login slug={slug} title="Staff sign-in" />
  return <Today slug={slug} token={session.access_token} signOut={signOut} />
}

function Today({ slug, token, signOut }: { slug: string; token: string; signOut: () => void }) {
  const hotel = useAsync(() => api.getHotelPublic(slug), [slug])
  const { data, error, loading, reload } = useAsync(() => api.getHousekeepingToday(slug, token), [slug, token])

  useEffect(() => {
    if (error instanceof ApiError && error.status === 401) signOut()
  }, [error, signOut])
  useEffect(() => {
    const t = setInterval(reload, 60_000)
    return () => clearInterval(t)
  }, [reload])

  const name = hotel.data?.name ?? slug
  const floors = new Map<number, HousekeepingRoom[]>()
  for (const r of data?.rooms ?? []) floors.set(r.floor, [...(floors.get(r.floor) ?? []), r])
  const count = (s: HousekeepingRoom['state']) => data?.rooms.filter((r) => r.state === s).length ?? 0

  return (
    <div className="flex min-h-dvh flex-col">
      <MockBanner />
      <StickyHeader className="flex items-center gap-2 px-4 py-2.5">
        <Link to={`/${slug}`} className="flex min-w-0 flex-1 items-center gap-2.5" title="Open the guest page">
          <Monogram name={name} size="sm" />
          <span className="truncate font-display text-lg font-semibold">{name}</span>
        </Link>
        <ThemeToggle />
        <Button variant="ghost" size="icon" aria-label="Sign out" onClick={signOut}>
          <LogOut />
        </Button>
      </StickyHeader>
      <main className="mx-auto w-full max-w-4xl min-w-0 flex-1 p-4 md:p-6">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-3xl font-semibold">Housekeeping today</h1>
            {data && (
              <p className="mt-1 text-sm text-muted">
                {formatDate(data.date)}. Checkout by <span className="num">{formatTime(data.checkout_time)}</span>, check-in from{' '}
                <span className="num">{formatTime(data.checkin_time)}</span>.
              </p>
            )}
          </div>
          <Button variant="outline" size="sm" onClick={reload} disabled={loading}>
            <RefreshCw className={cn(loading && 'motion-safe:animate-spin')} /> Refresh
          </Button>
        </div>
        <ErrorBox error={error} />
        {!data && loading && (
          <div className="flex flex-col gap-6">
            <span className="sr-only" role="status">
              Loading…
            </span>
            <div className="grid gap-6 md:grid-cols-2">
              {[0, 1].map((i) => (
                <div key={i} className="rounded-xl border border-line bg-surface p-4">
                  <Skeleton className="mb-3 h-5 w-28" />
                  <SkeletonText lines={2} />
                </div>
              ))}
            </div>
            <Skeleton className="h-48 w-full rounded-2xl" />
          </div>
        )}
        {data && (
          <div className="flex flex-col gap-6">
            <div className="grid gap-6 md:grid-cols-2">
              <MoveList title="Departures" icon={ArrowUpFromLine} empty="No departures today." moves={data.departures} />
              <MoveList title="Arrivals" icon={ArrowDownToLine} empty="No arrivals today." moves={data.arrivals} />
            </div>
            <section aria-labelledby="hk-rooms">
              <h2 id="hk-rooms" className="text-xl font-semibold">
                Rooms tonight
              </h2>
              <p className="mb-3 text-sm text-muted" aria-live="polite">
                <span className="num">{count('booked')}</span> occupied, <span className="num">{count('free')}</span> free,{' '}
                <span className="num">{count('out_of_service')}</span> out of service.
              </p>
              <div className="rounded-2xl border-2 border-brass/60 bg-surface-2 p-3 sm:p-5">
                {[...floors]
                  .sort(([a], [b]) => a - b)
                  .map(([floor, rooms]) => (
                    <div key={floor} className="mb-3 last:mb-0">
                      <p className="mb-1 text-xs text-muted">{floor === 0 ? 'Ground floor' : `Floor ${floor}`}</p>
                      <div className="relative">
                        <div className="absolute inset-x-0 top-1.5 h-1 rounded-full bg-brass/70" aria-hidden="true" />
                        <ul className="relative flex flex-wrap gap-2.5">
                          {rooms.map((r) => (
                            <li
                              key={r.room_id}
                                              className={cn(
                                'relative flex h-[84px] w-[86px] flex-col items-center rounded-t-lg rounded-b-2xl border-2 px-1 pt-5 pb-1.5 transition-colors duration-200',
                                TAG[r.state],
                              )}
                            >
                              <span className="absolute top-1 left-1/2 size-2.5 -translate-x-1/2 rounded-full border-2 border-brass bg-surface-2" aria-hidden="true" />
                              <span className="num font-display text-xl leading-none font-semibold">{r.number}</span>
                              <span className={cn('mt-1 text-center text-[11px] leading-tight font-semibold', STATE_INK[r.state])}>
                                <StateIcon state={r.state} />
                                {STATE_TEXT[r.state]}
                              </span>
                              <span className="mt-0.5 max-w-full truncate text-[11px] leading-tight text-muted">{r.room_type}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    </div>
                  ))}
              </div>
            </section>
          </div>
        )}
      </main>
    </div>
  )
}

function StateIcon({ state }: { state: HousekeepingRoom['state'] }) {
  const Icon = STATE_ICON[state]
  return <Icon className="mr-0.5 inline size-3 align-[-2px]" aria-hidden="true" />
}

function MoveList({ title, icon: Icon, empty, moves }: { title: string; icon: LucideIcon; empty: string; moves: HousekeepingMove[] }) {
  return (
    <section>
      <h2 className="mb-2 flex items-center gap-2 text-xl font-semibold">
        <Icon className="size-4 text-accent-ink" aria-hidden="true" />
        {title}
        <span className="num rounded-full bg-surface-2 px-2 py-0.5 font-sans text-xs font-semibold text-muted">{moves.length}</span>
      </h2>
      {moves.length === 0 ? (
        <Empty>{empty}</Empty>
      ) : (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface shadow-card">
          {moves.map((m, i) => (
            <li key={`${m.room_number}-${i}`} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 px-4 py-2.5 text-sm">
              <span className="min-w-0">
                <span className="num font-display text-lg font-semibold">Room {m.room_number}</span>{' '}
                <span className="text-muted">
                  {m.room_type}, {partyText(m.adults, m.children)}
                </span>
              </span>
              <span className="whitespace-nowrap text-muted">{MOVE_STATUS[m.status] ?? m.status.replace('_', ' ')}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
