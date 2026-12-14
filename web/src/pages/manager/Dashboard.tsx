/**
 * Dashboard tab (SPEC §11.1): arrivals/departures, occupancy, open alerts (live), today's
 * numbers, recent conversations with outcome badges, "Missing info" banner, link + QR code.
 */
import { AlertTriangle, ArrowDownToLine, ArrowUpFromLine, Bell, Copy } from 'lucide-react'
import { Link } from 'react-router'
import { api, type Booking } from '@/api'
import { OutcomeBadge } from '@/components/badges'
import { reasonText } from '@/lib/labels'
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
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <span className="flex items-center gap-2">
            <AlertTriangle className="size-4" /> Missing info: your policy document doesn't cover {data.missing_info_count} common guest question{data.missing_info_count > 1 ? 's' : ''}.
          </span>
          <Link to="documents" className={buttonVariants({ size: 'sm', variant: 'outline' })}>
            Answer now
          </Link>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Occupancy tonight" value={`${pct}%`} sub={`${data.occupancy.booked} of ${total} rooms · ${data.occupancy.out_of_service} out of service`} />
        <Stat label="Chat bookings today" value={data.today.chat_bookings} />
        <Stat label="Cancellations today" value={data.today.cancellations} />
        <Stat label="Hand-offs today" value={data.today.handoffs} sub={`Pending requests: ${data.today.pending_requests ?? '— (coming soon)'}`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <StayList title="Arrivals today" icon={<ArrowDownToLine className="size-4" />} items={data.arrivals} />
        <StayList title="Departures today" icon={<ArrowUpFromLine className="size-4" />} items={data.departures} />
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <Bell className="size-4" /> Open alerts
            </CardTitle>
            <Link to="alerts" className="text-sm text-brand-700 hover:underline">
              All alerts
            </Link>
          </CardHeader>
          <CardContent>
            {data.open_alerts.length === 0 ? (
              <Empty>No open alerts.</Empty>
            ) : (
              <ul className="flex flex-col gap-2">
                {data.open_alerts.map((a) => (
                  <li key={a.id} className="rounded-md border border-red-200 bg-red-50 p-2 text-sm">
                    <p className="font-medium capitalize text-red-900">{reasonText(a.reason)}</p>
                    <p className="text-slate-700">{a.summary}</p>
                    <p className="text-xs text-slate-500">{formatDateTime(a.created_at, tz)}</p>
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
          <Link to="conversations" className="text-sm text-brand-700 hover:underline">
            All conversations
          </Link>
        </CardHeader>
        <CardContent>
          <div className="flex gap-3 overflow-x-auto pb-1">
            {data.recent_conversations.map((c) => (
              <Link key={c.id} to={`conversations?id=${c.id}`} className="w-64 shrink-0 rounded-lg border border-slate-200 p-3 hover:bg-slate-50">
                <div className="mb-1 flex items-center justify-between">
                  <OutcomeBadge outcome={c.outcome} />
                  <span className="text-xs text-slate-500">{formatDateTime(c.last_message_at, tz)}</span>
                </div>
                <p className="line-clamp-3 text-sm text-slate-700">{c.summary ?? 'Conversation in progress…'}</p>
              </Link>
            ))}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Your guest link</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-6">
          <QrCode url={url} filename={`${slug}-qr.png`} />
          <div className="flex flex-col gap-2 text-sm">
            <p>Share this link on your website, Google listing, WhatsApp, or print the QR code for reception and rooms.</p>
            <div className="flex items-center gap-2">
              <code className="rounded bg-slate-100 px-2 py-1">{url}</code>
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

function Stat({ label, value, sub }: { label: string; value: number | string; sub?: string }) {
  return (
    <Card>
      <CardContent className="pt-4">
        <p className="text-sm text-slate-500">{label}</p>
        <p className="mt-1 text-3xl font-bold tabular-nums">{value}</p>
        {sub && <p className="mt-1 text-xs text-slate-500">{sub}</p>}
      </CardContent>
    </Card>
  )
}

function StayList({ title, icon, items }: { title: string; icon: React.ReactNode; items: Booking[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {icon} {title} <span className="text-slate-400">({items.length})</span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? (
          <Empty>None today.</Empty>
        ) : (
          <ul className="divide-y divide-slate-100 text-sm">
            {items.map((b) => (
              <li key={b.id} className="flex justify-between py-1.5">
                <span>
                  {b.guest_name} <span className="text-slate-500">· {b.reference}</span>
                </span>
                <span className="text-slate-600">
                  {b.room_type} {b.room_number}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
