/**
 * Dashboard tab (SPEC §11.1): arrivals/departures, occupancy, open alerts (live), today's
 * numbers, recent conversations with outcome badges, "Missing info" banner, link + QR code.
 */
import {
  AlertTriangle,
  ArrowDownToLine,
  ArrowUpFromLine,
  Bell,
  CalendarPlus,
  CalendarX2,
  ChevronRight,
  ClipboardList,
  Copy,
  Headset,
  type LucideIcon,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { api, type Alert, type Booking } from '@/api'
import { AlertLevelBadge, OutcomeBadge } from '@/components/badges'
import { PageHeader } from '@/components/PageHeader'
import { QrCode } from '@/components/QrCode'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, ErrorBox } from '@/components/ui/feedback'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { toast } from '@/components/ui/toast-store'
import { formatDate, formatDateTime } from '@/lib/dates'
import { ALERT_LEVEL_ORDER, alertLevel, partyText, phoneText, plural, reasonText } from '@/lib/labels'
import { guestUrl } from '@/lib/links'
import { useLive, useManager, useManagerData } from './context'

export function Dashboard() {
  const { slug, timezone: tz } = useManager()
  const { data, error, loading, reload } = useManagerData((s, t) => api.getDashboard(s, t))
  useLive(() => reload())

  if (loading && !data) return <DashboardSkeleton />
  if (!data) return <ErrorBox error={error} onRetry={reload} />
  const { booked, available, out_of_service: oos } = data.occupancy
  const total = booked + available
  const pct = total ? Math.round((100 * booked) / total) : 0
  const url = guestUrl(slug)
  const alerts = [...data.open_alerts].sort((a, b) => ALERT_LEVEL_ORDER[alertLevel(a.reason)] - ALERT_LEVEL_ORDER[alertLevel(b.reason)])

  async function copy() {
    try {
      await navigator.clipboard.writeText(url)
      toast({ title: 'Link copied', tone: 'success' })
    } catch {
      toast({ title: "Couldn't copy the link", description: 'Select it and copy it by hand.', tone: 'error' })
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <PageHeader title="Dashboard" description={formatDate(data.date)} />
      {data.missing_info_count > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary/40 bg-primary-soft px-4 py-3 text-sm text-ink">
          <span className="flex items-center gap-2.5">
            <AlertTriangle className="size-4 shrink-0 text-accent-ink" aria-hidden="true" />
            <span>
              <span className="font-semibold text-accent-ink">Missing info:</span> your policy document doesn't cover{' '}
              {plural(data.missing_info_count, 'common guest question')}.
            </span>
          </span>
          <Link to="documents" className={buttonVariants({ size: 'sm', variant: 'outline' })}>
            Answer now
          </Link>
        </div>
      )}

      <section aria-label="Tonight and today" className="grid gap-5 rounded-xl border border-line bg-surface p-5 shadow-card lg:grid-cols-[minmax(260px,1fr)_1.3fr] lg:gap-8">
        <div className="flex flex-col gap-3">
          <div className="flex items-end justify-between gap-3">
            <div>
              <p className="text-sm text-muted">Occupancy tonight</p>
              <p className="num font-display text-5xl leading-none font-semibold">{pct}%</p>
            </div>
            <Link to="grid" className="inline-flex items-center gap-0.5 text-sm text-accent-ink hover:underline">
              Room rack <ChevronRight className="size-4" aria-hidden="true" />
            </Link>
          </div>
          {/* Booked share of bookable rooms; the sentence below says the same in words. */}
          <div className="flex h-3 overflow-hidden rounded-full bg-success-soft ring-1 ring-line ring-inset" aria-hidden="true">
            <div className="h-full rounded-full bg-error transition-[width] duration-250 ease-out" style={{ width: `${pct}%` }} />
          </div>
          <p className="text-sm">
            <span className="num font-semibold text-error-ink">{booked}</span> booked, <span className="num font-semibold text-success-ink">{available}</span> free
            {oos > 0 && (
              <>
                , <span className="num font-semibold text-muted">{oos}</span> out of service
              </>
            )}
            <span className="text-muted"> ({plural(total, 'bookable room')})</span>
          </p>
        </div>
        <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4 lg:grid-cols-2 lg:content-center 2xl:grid-cols-4">
          <Stat icon={CalendarPlus} label="Chat bookings today" value={data.today.chat_bookings} />
          <Stat icon={CalendarX2} label="Cancellations today" value={data.today.cancellations} />
          <Stat icon={Headset} label="Hand-offs today" value={data.today.handoffs} />
          <Stat icon={ClipboardList} label="Pending requests" value={data.today.pending_requests} />
        </dl>
      </section>

      <div className="grid gap-5 lg:grid-cols-3">
        <StayList title="Arrivals today" icon={ArrowDownToLine} items={data.arrivals} empty="No arrivals today." />
        <StayList title="Departures today" icon={ArrowUpFromLine} items={data.departures} empty="No departures today." />
        <Card className="flex flex-col">
          <ListHeader icon={Bell} title="Open alerts" count={alerts.length} to="alerts" linkText="All alerts" />
          <CardContent className="flex-1">
            {alerts.length === 0 ? (
              <Empty>No open alerts.</Empty>
            ) : (
              <ul className="flex flex-col gap-2">
                {alerts.map((a) => (
                  <AlertRow key={a.id} alert={a} tz={tz} />
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <ListHeader title="Recent conversations" to="conversations" linkText="All conversations" />
        <CardContent>
          {data.recent_conversations.length === 0 ? (
            <Empty>No conversations yet.</Empty>
          ) : (
            <ul className="-mx-2 flex flex-col">
              {data.recent_conversations.map((c) => (
                <li key={c.id} className="border-b border-line last:border-b-0">
                  <Link
                    to={`conversations?id=${c.id}`}
                    className="group flex flex-wrap items-start gap-x-3 gap-y-1 rounded-md px-2 py-3 transition-colors duration-200 hover:bg-surface-2"
                  >
                    <OutcomeBadge outcome={c.outcome} />
                    <p className="min-w-0 flex-1 basis-48 text-sm text-ink">{c.summary ?? 'Conversation in progress…'}</p>
                    <span className="num flex items-center gap-1 text-xs text-muted">
                      {formatDateTime(c.last_message_at, tz)}
                      <ChevronRight className="size-3.5 transition-transform duration-200 group-hover:translate-x-0.5" aria-hidden="true" />
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Your guest link</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-6">
          <QrCode url={url} filename={`${slug}-qr.png`} />
          <div className="flex min-w-0 flex-1 basis-64 flex-col gap-3 text-sm">
            <p>Share this link on your website, Google listing, WhatsApp, or print the QR code for reception and rooms.</p>
            <div className="flex flex-wrap items-center gap-2">
              <code className="min-w-0 break-all rounded-md bg-surface-2 px-2 py-1">{url}</code>
              <Button variant="outline" size="sm" onClick={() => void copy()}>
                <Copy /> Copy
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}

function Stat({ icon: Icon, label, value }: { icon: LucideIcon; label: string; value: number | null }) {
  return (
    <div className="flex flex-col gap-1 rounded-lg bg-surface-2/70 p-3">
      <dt className="flex items-center gap-1.5 text-muted">
        <Icon className="size-4 shrink-0 text-accent-ink" aria-hidden="true" />
        <span className="min-w-0">{label}</span>
      </dt>
      <dd className="num font-display text-3xl leading-none font-semibold">
        {value ?? <span className="font-sans text-sm font-normal text-muted">Coming soon</span>}
      </dd>
    </div>
  )
}

function ListHeader({ icon: Icon, title, count, to, linkText }: { icon?: LucideIcon; title: string; count?: number; to?: string; linkText?: string }) {
  return (
    <CardHeader className="flex-row items-center justify-between gap-2">
      <CardTitle className="flex items-center gap-2">
        {Icon && <Icon className="size-4 text-accent-ink" aria-hidden="true" />} {title}
        {count !== undefined && <span className="num rounded-full bg-surface-2 px-2 py-0.5 font-sans text-xs font-semibold text-muted">{count}</span>}
      </CardTitle>
      {to && (
        <Link to={to} className="shrink-0 text-sm text-accent-ink hover:underline">
          {linkText}
        </Link>
      )}
    </CardHeader>
  )
}

function AlertRow({ alert: a, tz }: { alert: Alert; tz: string }) {
  const urgent = alertLevel(a.reason) === 'urgent'
  return (
    <li className={urgent ? 'rounded-lg border border-error/40 bg-error-soft p-3 text-sm' : 'rounded-lg border border-line bg-surface-2/60 p-3 text-sm'}>
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <AlertLevelBadge reason={a.reason} />
        <span className="num text-xs text-muted">{formatDateTime(a.created_at, tz)}</span>
      </div>
      <p className="font-medium">{reasonText(a.reason)}</p>
      <p className="text-ink">{a.summary}</p>
      {a.callback_phone && (
        <p className="mt-1">
          Call back:{' '}
          <a href={`tel:${a.callback_phone}`} className="num font-medium text-accent-ink hover:underline">
            {phoneText(a.callback_phone)}
          </a>
        </p>
      )}
    </li>
  )
}

function StayList({ title, icon, items, empty }: { title: string; icon: LucideIcon; items: Booking[]; empty: ReactNode }) {
  return (
    <Card className="flex flex-col">
      <ListHeader icon={icon} title={title} count={items.length} />
      <CardContent className="flex-1">
        {items.length === 0 ? (
          <Empty>{empty}</Empty>
        ) : (
          <ul className="flex flex-col text-sm">
            {items.map((b) => (
              <li key={b.id} className="flex items-center gap-3 border-b border-line py-2.5 last:border-b-0">
                <span className="num flex size-11 shrink-0 flex-col items-center justify-center rounded-md border border-line bg-surface-2 font-display text-base leading-none font-semibold">
                  <span className="sr-only">Room </span>
                  {b.room_number}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{b.guest_name}</span>
                  <span className="block truncate text-xs text-muted">
                    {b.room_type}, {partyText(b.adults, b.children)}
                  </span>
                </span>
                <span className="num shrink-0 text-xs text-muted">{b.reference}</span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

function DashboardSkeleton() {
  return (
    <div className="flex flex-col gap-5">
      <span className="sr-only" role="status">
        Loading…
      </span>
      <Skeleton className="h-9 w-48" />
      <Skeleton className="h-40 w-full rounded-xl" />
      <div className="grid gap-5 lg:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <div key={i} className="rounded-xl border border-line bg-surface p-5">
            <Skeleton className="mb-4 h-5 w-32" />
            <SkeletonText lines={3} />
          </div>
        ))}
      </div>
    </div>
  )
}
