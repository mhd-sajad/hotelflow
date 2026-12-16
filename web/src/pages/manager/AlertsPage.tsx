/** Alerts tab (SPEC §11.1, BR-41): hand-off alerts, open → taken → resolved, updated live. */
import { useState } from 'react'
import { Link } from 'react-router'
import { api, type Alert, type AlertStatus } from '@/api'
import { AlertStatusBadge } from '@/components/badges'
import { phoneText, reasonText } from '@/lib/labels'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Empty, ErrorBox, Loading } from '@/components/ui/feedback'
import { formatDateTime } from '@/lib/dates'
import { cn } from '@/lib/utils'
import { useLive, useManager, useManagerData } from './context'

const TABS: AlertStatus[] = ['open', 'taken', 'resolved']
const NEXT: Partial<Record<AlertStatus, [AlertStatus, string]>> = { open: ['taken', 'Take'], taken: ['resolved', 'Resolve'] }

export function AlertsPage() {
  const { slug, token, timezone, handleError } = useManager()
  const [tab, setTab] = useState<AlertStatus>('open')
  const [actionError, setActionError] = useState<unknown>(null)
  const { data, error, loading, reload, setData } = useManagerData((s, t) => api.listAlerts(s, t))
  useLive((e) => e.type === 'alert' && reload())

  async function move(a: Alert, status: AlertStatus) {
    setActionError(null)
    try {
      const updated = await api.updateAlert(slug, token, a.id, status)
      setData((list) => list?.map((x) => (x.id === a.id ? updated : x)))
    } catch (e) {
      handleError(e)
      setActionError(e)
    }
  }

  const shown = data?.filter((a) => a.status === tab) ?? []
  return (
    <div>
      <PageHeader title="Alerts" description="Hand-offs from the guest agent. Take an alert to call the guest, then resolve it." />
      <div className="mb-4 flex gap-1 rounded-lg bg-surface-2 p-1" role="tablist">
        {TABS.map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            type="button"
            onClick={() => setTab(t)}
            className={cn('flex-1 rounded-md px-3 py-1.5 text-sm capitalize', tab === t ? 'bg-surface font-medium shadow-sm' : 'text-muted')}
          >
            {t} ({data?.filter((a) => a.status === t).length ?? 0})
          </button>
        ))}
      </div>
      <ErrorBox error={error ?? actionError} className="mb-3" />
      {loading && !data && <Loading />}
      {data && shown.length === 0 && <Empty>No {tab} alerts.</Empty>}
      <div className="flex flex-col gap-2">
        {shown.map((a) => (
          <Card key={a.id}>
            <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-4">
              <div className="min-w-0">
                <p className="flex items-center gap-2 font-medium capitalize">
                  {reasonText(a.reason)} <AlertStatusBadge status={a.status} />
                </p>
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
