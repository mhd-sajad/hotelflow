/**
 * Dashboard tab (SPEC §11.1): arrivals/departures, occupancy, open alerts (live), today's
 * numbers, recent conversations with outcome badges, "Missing info" banner, link + QR code.
 */
import { AlertTriangle, ArrowDownToLine, ArrowUpFromLine, Bell, Copy } from 'lucide-react'
import { Link } from 'react-router'
import { api, type Booking } from '@/api'
import { OutcomeBadge } from '@/components/badges'
import { phoneText, reasonText } from '@/lib/labels'
import { PageHeader } from '@/components/PageHeader'
import { QrCode } from '@/components/QrCode'
import { guestUrl } from '@/lib/links'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, ErrorBox, Loading } from '@/components/ui/feedback'
import { formatDate, formatDateTime } from '@/lib/dates'
import { useLive, useManager, useManagerData } from './context'

export function Dashboard() {
  const { slug, timezone: tz } = useManager()
  const { data, error, loading, reload } = useManagerData((s, t) => api.getDashboard(s, t))
  useLive(() => reload())

  if (loading && !data) return <Loading />
  if (!data) return <ErrorBox error={error} />
  const total = data.occupancy.booked + data.occupancy.available
  const pct = total ? Math.round((100 * data.occupancy.booked) / total) : 0
  const url = guestUrl(slug)

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Dashboard" description={formatDate(data.date)} />
      {data.missing_info_count > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-primary bg-primary-soft p-3 text-sm text-accent-ink">
          <span className="flex items-center gap-2">
            <AlertTriangle className="size-4" /> Missing info: your policy document doesn't cover {data.missing_info_count} common guest question{data.missing_info_count > 1 ? 's' : ''}.
          </span>
          <Link to="documents" className={buttonVariants({ size: 'sm', variant: 'outline' })}>
            Answer now
          </Link>
        </div>
      )}

      <section aria-label="Tonight and today" className="flex flex-wrap items-stretch gap-x-10 gap-y-4 rounded-xl border border-line bg-surface p-5 shadow-card">
        <div>
          <p className="text-sm text-muted">Occupancy tonight</p>
          <p className="num font-display text-5xl leading-none font-semibold">{pct}%</p>
          <p className="mt-1 text-sm">
            <span className="num">{data.occupancy.booked}</span> of <span className="num">{total}</span> rooms booked
            {data.occupancy.out_of_service > 0 && (
              <>
                , <span className="num">{data.occupancy.out_of_service}</span> out of service
              </>
            )}
          </p>
        </div>
        <dl className="grid flex-1 grid-cols-2 content-center gap-x-8 gap-y-3 text-sm sm:grid-cols-4">
          {[
            ['Chat bookings today', data.today.chat_bookings],
            ['Cancellations today', data.today.cancellations],
            ['Hand-offs today', data.today.handoffs],
            ['Pending requests', data.today.pending_requests],
          ].map(([label, value]) => (
            <div key={label as string}>
              <dt className="text-muted">{label}</dt>
              <dd className="num text-2xl font-semibold">{value ?? <span className="text-sm font-normal text-muted">Coming soon</span>}</dd>
            </div>
          ))}
        </dl>
      </section>

      <div className="grid gap-4 lg:grid-cols-3">
        <StayList title="Arrivals today" icon={<ArrowDownToLine className="size-4" />} items={data.arrivals} />
        <StayList title="Departures today" icon={<ArrowUpFromLine className="size-4" />} items={data.departures} />
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <Bell className="size-4" /> Open alerts
            </CardTitle>
            <Link to="alerts" className="text-sm text-accent-ink hover:underline">
              All alerts
            </Link>
          </CardHeader>
          <CardContent>
            {data.open_alerts.length === 0 ? (
              <Empty>No open alerts.</Empty>
            ) : (
              <ul className="flex flex-col gap-2">
                {data.open_alerts.map((a) => (
                  <li key={a.id} className="rounded-md border border-error/40 bg-error-soft p-2 text-sm">
                    <p className="font-medium capitalize text-error-ink">{reasonText(a.reason)}</p>
                    <p className="text-ink">{a.summary}</p>
                    {a.callback_phone && (
                      <p>
                        Call back:{' '}
                        <a href={`tel:${a.callback_phone}`} className="num font-medium text-accent-ink hover:underline">
                          {phoneText(a.callback_phone)}
                        </a>
                      </p>
                    )}
                    <p className="text-xs text-muted">{formatDateTime(a.created_at, tz)}</p>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>Recent conversations</CardTitle>
          <Link to="conversations" className="text-sm text-accent-ink hover:underline">
            All conversations
          </Link>
        </CardHeader>
        <CardContent>
          <ul className="divide-y divide-line">
            {data.recent_conversations.map((c) => (
              <li key={c.id}>
                <Link to={`conversations?id=${c.id}`} className="-mx-2 flex flex-wrap items-start gap-x-3 gap-y-1 rounded-md px-2 py-2.5 hover:bg-surface-2">
                  <OutcomeBadge outcome={c.outcome} />
                  <p className="min-w-0 flex-1 text-sm text-ink">{c.summary ?? 'Conversation in progress…'}</p>
                  <span className="num text-xs text-muted">{formatDateTime(c.last_message_at, tz)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Your guest link</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-6">
          <QrCode url={url} filename={`${slug}-qr.png`} />
          <div className="flex min-w-0 flex-1 basis-64 flex-col gap-2 text-sm">
            <p>Share this link on your website, Google listing, WhatsApp, or print the QR code for reception and rooms.</p>
            <div className="flex flex-wrap items-center gap-2">
              <code className="min-w-0 break-all rounded bg-surface-2 px-2 py-1">{url}</code>
              <Button variant="outline" size="sm" onClick={() => void navigator.clipboard?.writeText(url)}>
                <Copy /> Copy
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}

function StayList({ title, icon, items }: { title: string; icon: React.ReactNode; items: Booking[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {icon} {title} <span className="text-muted">({items.length})</span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? (
          <Empty>None today.</Empty>
        ) : (
          <ul className="divide-y divide-line text-sm">
            {items.map((b) => (
              <li key={b.id} className="flex justify-between py-1.5">
                <span>
                  {b.guest_name} <span className="num text-muted">({b.reference})</span>
                </span>
                <span className="text-muted">
                  {b.room_type}, room {b.room_number}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
