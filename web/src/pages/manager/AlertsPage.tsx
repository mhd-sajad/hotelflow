/** Alerts tab (SPEC §11.1, BR-41): hand-off alerts, open → taken → resolved, updated live. */
import { useState } from 'react'
import { Link } from 'react-router'
import { api, type Alert, type AlertStatus } from '@/api'
import { AlertLevelBadge, AlertStatusBadge } from '@/components/badges'
import { ALERT_LEVEL_ORDER, alertLevel, phoneText, reasonText } from '@/lib/labels'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Empty, ErrorBox } from '@/components/ui/feedback'
import { SkeletonText } from '@/components/ui/skeleton'
import { Tabs } from '@/components/ui/tabs'
import { tabPanelProps } from '@/components/ui/tabs-a11y'
import { toast } from '@/components/ui/toast-store'
import { formatDateTime } from '@/lib/dates'
import { cn } from '@/lib/utils'
import { useLive, useManager, useManagerData } from './context'

const TABS: AlertStatus[] = ['open', 'taken', 'resolved']
const TAB_LABEL: Record<AlertStatus, string> = { open: 'Open', taken: 'Taken', resolved: 'Resolved' }
const NEXT: Partial<Record<AlertStatus, [AlertStatus, string]>> = { open: ['taken', 'Take'], taken: ['resolved', 'Resolve'] }

export function AlertsPage() {
  const { slug, token, timezone, handleError } = useManager()
  const [tab, setTab] = useState<AlertStatus>('open')
  const [actionError, setActionError] = useState<unknown>(null)
  const { data, error, loading, reload, setData } = useManagerData((s, t) => api.listAlerts(s, t))
  useLive((e) => (e.type === 'alert' || e.type === 'resync') && reload())

  async function move(a: Alert, status: AlertStatus) {
    setActionError(null)
    try {
      const updated = await api.updateAlert(slug, token, a.id, status)
      setData((list) => list?.map((x) => (x.id === a.id ? updated : x)))
      toast({ title: status === 'taken' ? 'Alert taken' : 'Alert resolved', description: reasonText(a.reason), tone: 'success' })
    } catch (e) {
      handleError(e)
      setActionError(e)
    }
  }

  // Urgent first, then needs action, then information; the server's order within a level.
  const shown = (data?.filter((a) => a.status === tab) ?? []).sort(
    (a, b) => ALERT_LEVEL_ORDER[alertLevel(a.reason)] - ALERT_LEVEL_ORDER[alertLevel(b.reason)],
  )
  return (
    <div>
      <PageHeader title="Alerts" description="Hand-offs from the guest agent. Take an alert to call the guest, then resolve it." />
      <Tabs
        id="alerts"
        label="Alert status"
        className="mb-4"
        value={tab}
        onChange={setTab}
        items={TABS.map((t) => ({ value: t, label: TAB_LABEL[t], count: data?.filter((a) => a.status === t).length ?? 0 }))}
      />
      <ErrorBox error={error ?? actionError} onRetry={error ? reload : undefined} className="mb-3" />
      <div {...tabPanelProps('alerts', tab)} className="flex flex-col gap-2 rounded-lg focus-visible:outline-offset-4">
        {loading && !data && (
          <>
            <span className="sr-only" role="status">
              Loading…
            </span>
            {[0, 1].map((i) => (
              <Card key={i}>
                <CardContent className="pt-4">
                  <SkeletonText lines={3} />
                </CardContent>
              </Card>
            ))}
          </>
        )}
        {data && shown.length === 0 && <Empty>No {tab} alerts.</Empty>}
        {shown.map((a) => (
          <Card key={a.id} className={cn('transition-colors duration-200', a.status === 'open' && alertLevel(a.reason) === 'urgent' && 'border-error/50')}>
            <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-4">
              <div className="min-w-0 flex-1 basis-64">
                <p className="mb-1 flex flex-wrap items-center gap-2">
                  <AlertLevelBadge reason={a.reason} /> <AlertStatusBadge status={a.status} />
                </p>
                <p className="font-medium">{reasonText(a.reason)}</p>
                <p className="text-sm text-ink">{a.summary}</p>
                {a.callback_phone && (
                  <p className="text-sm">
                    Call back:{' '}
                    <a href={`tel:${a.callback_phone}`} className="num font-medium text-accent-ink hover:underline">
                      {phoneText(a.callback_phone)}
                    </a>
                  </p>
                )}
                <p className="text-xs text-muted">
                  {formatDateTime(a.created_at, timezone)}
                  {a.conversation_id && (
                    <>
                      {', '}
                      <Link to={`../conversations?id=${a.conversation_id}`} relative="path" className="text-accent-ink hover:underline">
                        read the transcript
                      </Link>
                    </>
                  )}
                </p>
              </div>
              {NEXT[a.status] && (
                <Button size="sm" variant={a.status === 'open' ? 'default' : 'outline'} onClick={() => void move(a, NEXT[a.status]![0])}>
                  {NEXT[a.status]![1]}
                </Button>
              )}
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  )
}
