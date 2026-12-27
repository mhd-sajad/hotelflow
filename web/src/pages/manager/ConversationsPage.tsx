/**
 * Conversations tab (SPEC §11.1): summary, outcome, actions and transcript. Outcome and actions
 * come from the tool log on the server (BR-43); the page only shows them.
 */
import { CheckCircle2, XCircle } from 'lucide-react'
import { useSearchParams } from 'react-router'
import { api } from '@/api'
import { OutcomeBadge } from '@/components/badges'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, ErrorBox, Loading } from '@/components/ui/feedback'
import { formatDateTime } from '@/lib/dates'
import { cn } from '@/lib/utils'
import { useLive, useManager, useManagerData } from './context'

export function ConversationsPage() {
  const { timezone } = useManager()
  const [params, setParams] = useSearchParams()
  const selectedId = params.get('id')
  const list = useManagerData((s, t) => api.listConversations(s, t))
  const detail = useManagerData((s, t) => (selectedId ? api.getConversation(s, t, selectedId) : Promise.resolve(null)), [selectedId])
  useLive((e) => {
    if (e.type === 'resync') {
      list.reload()
      detail.reload()
    }
    if (e.type === 'conversation') {
      list.reload()
      if (e.conversation.id === selectedId) detail.reload()
    }
  })

  return (
    <div>
      <PageHeader title="Conversations" description="Every guest chat with its summary. Outcomes and actions come from the tool log." />
      <ErrorBox error={list.error} onRetry={list.reload} className="mb-3" />
      <div className="grid gap-4 lg:grid-cols-[minmax(280px,380px)_1fr]">
        <div className="flex flex-col gap-2">
          {list.loading && !list.data && <Loading />}
          {list.data?.length === 0 && <Empty>No conversations yet.</Empty>}
          {list.data?.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => setParams({ id: c.id })}
              aria-current={c.id === selectedId || undefined}
              className={cn(
                'cursor-pointer rounded-lg border bg-surface p-3 text-left transition-[background-color,border-color,box-shadow] duration-200 hover:bg-surface-2',
                c.id === selectedId ? 'border-primary shadow-card ring-1 ring-primary' : 'border-line',
              )}
            >
              <div className="mb-1 flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5">
                  <OutcomeBadge outcome={c.outcome} />
                  {c.status === 'active' && <Badge tone="blue">Live</Badge>}
                </span>
                <span className="text-xs text-muted">{formatDateTime(c.last_message_at, timezone)}</span>
              </div>
              <p className="line-clamp-2 text-sm">{c.summary ?? 'In progress…'}</p>
              {c.guest_phone_masked && <p className="mt-1 text-xs text-muted">Phone {c.guest_phone_masked}</p>}
            </button>
          ))}
        </div>
        <div>
          {!selectedId && <Empty>Select a conversation to see its summary and transcript.</Empty>}
          {selectedId && detail.loading && !detail.data && <Loading />}
          <ErrorBox error={detail.error} onRetry={detail.reload} className="mb-3" />
          {detail.data && (
            <div className="flex flex-col gap-4">
              <Card>
                <CardHeader className="flex-row items-center justify-between">
                  <CardTitle>Summary</CardTitle>
                  <OutcomeBadge outcome={detail.data.outcome} />
                </CardHeader>
                <CardContent className="text-sm">
                  <p>{detail.data.summary ?? 'The summary is written when the conversation ends (30 minutes idle or the guest closes the chat).'}</p>
                  <p className="mt-2 text-xs text-muted">
                    Started {formatDateTime(detail.data.started_at, timezone)} by {detail.data.channel}.
                    {detail.data.guest_phone_masked && <> Guest phone <span className="num">{detail.data.guest_phone_masked}</span>.</>}
                  </p>
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>Actions (tool log)</CardTitle>
                </CardHeader>
                <CardContent>
                  {detail.data.actions.length === 0 ? (
                    <Empty>No tools were called.</Empty>
                  ) : (
                    <ol className="flex flex-col gap-1 text-sm">
                      {detail.data.actions.map((a, i) => (
                        <li key={i} className="flex items-center gap-2">
                          {a.ok ? <CheckCircle2 className="size-4 text-success-ink" /> : <XCircle className="size-4 text-error-ink" />}
                          <span className="min-w-0">{a.summary}</span>
                          <span className="ml-auto text-xs text-muted">{formatDateTime(a.created_at, timezone)}</span>
                        </li>
                      ))}
                    </ol>
                  )}
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>Transcript</CardTitle>
                </CardHeader>
                <CardContent className="flex flex-col gap-2">
                  {detail.data.transcript.map((m, i) => (
                    <div key={i} className={cn('max-w-[85%] rounded-lg px-3 py-2 text-sm', m.role === 'user' ? 'self-end bg-primary-soft' : 'self-start bg-surface-2')}>
                      <p className="mb-0.5 text-xs text-muted">
                        <span className="font-medium">{m.role === 'user' ? 'Guest' : 'Receptionist'}</span> {formatDateTime(m.created_at, timezone)}
                      </p>
                      {m.content}
                    </div>
                  ))}
                </CardContent>
              </Card>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
