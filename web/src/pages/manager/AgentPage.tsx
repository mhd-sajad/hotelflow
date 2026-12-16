/** Manager agent tab (SPEC §5.10, §11.1): read-only analytics chat. */
import { Send } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { api } from '@/api'
import { Markdown } from '@/components/Markdown'
import { Monogram } from '@/components/Monogram'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { ErrorBox, Spinner } from '@/components/ui/feedback'
import { Input } from '@/components/ui/form'
import { cn } from '@/lib/utils'
import { useManager } from './context'

const EXAMPLES = ['What is occupancy tonight?', 'Revenue this month?', 'Any open alerts?', 'How many extras did we sell?']

export function AgentPage() {
  const { slug, token, handleError, hotelName } = useManager()
  const [messages, setMessages] = useState<{ role: 'me' | 'agent'; text: string }[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function ask(q: string) {
    const m = q.trim()
    if (!m || busy) return
    setMessages((x) => [...x, { role: 'me', text: m }])
    setText('')
    setBusy(true)
    setError(null)
    try {
      const history = messages.map((x) => ({ role: x.role === 'me' ? ('user' as const) : ('assistant' as const), content: x.text }))
      const r = await api.managerChat(slug, token, m, history)
      setMessages((x) => [...x, { role: 'agent', text: r.reply }])
    } catch (e) {
      handleError(e)
      setError(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex max-w-3xl flex-col">
      <PageHeader title="Ask about your hotel" description="Ask about occupancy, bookings, revenue, alerts and extras. Read-only: changes go through the other tabs." />
      <Card>
        <CardContent className="flex flex-col gap-3 pt-4">
          {messages.length === 0 && (
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((q) => (
                <Button key={q} variant="outline" size="sm" className="rounded-full" onClick={() => void ask(q)}>
                  {q}
                </Button>
              ))}
            </div>
          )}
          {messages.map((m, i) => (
            <div key={i} className={cn('flex gap-2', m.role === 'me' && 'justify-end')}>
              {m.role === 'agent' && <Monogram name={hotelName} size="sm" />}
              <div className={cn('min-w-0 max-w-[85%] rounded-lg px-3 py-2 text-sm', m.role === 'me' ? 'whitespace-pre-wrap bg-primary text-on-primary' : 'bg-surface-2')}>
                {m.role === 'agent' ? <Markdown text={m.text} /> : m.text}
              </div>
            </div>
          ))}
          {busy && <Spinner />}
          <ErrorBox error={error} />
          <form
            className="flex gap-2"
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              void ask(text)
            }}
          >
            <Input aria-label="Question" value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask a question about your hotel…" />
            <Button type="submit" size="icon" aria-label="Ask" disabled={busy || !text.trim()}>
              <Send />
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
