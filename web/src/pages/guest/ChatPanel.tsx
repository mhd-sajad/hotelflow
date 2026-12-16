/**
 * The chat itself (SPEC §11): greeting + starter buttons, messages, room cards the agent
 * suggests, read-back with yes/no chips, confirmation card. Used by the guest page and by the
 * signup wizard's test-chat step.
 *
 * One message at a time (SPEC §5.7): input and chips are disabled while a reply is pending, so
 * a double click can't send "yes" twice; if it did, the API dedupes `client_message_id`.
 */
import { RotateCcw, Send } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, type HotelPublic } from '@/api'
import { Markdown } from '@/components/Markdown'
import { Monogram } from '@/components/Monogram'
import { RoomCard } from '@/components/RoomCard'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/feedback'
import { cn, newId } from '@/lib/utils'
import { ConfirmationCard, ReadBackCard } from './ChatCards'
import { clearChat, loadChat, saveChat, type ChatItem, type StoredChat } from './chatStore'

const STARTERS = ['Book a room', 'Manage my booking', 'Ask a question']

function errorText(e: unknown): string {
  if (e instanceof ApiError && e.status === 429) return 'Too many messages. Please wait a moment.'
  if (e instanceof ApiError) return e.message
  return 'Connection problem.'
}

export function ChatPanel({
  hotel,
  className,
  persist = true,
  showHeader = true,
}: {
  hotel: HotelPublic
  className?: string
  persist?: boolean
  showHeader?: boolean
}) {
  const [chat, setChat] = useState<StoredChat>(() => (persist ? loadChat(hotel.slug) : { conversation_id: null, items: [] }))
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const scroller = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const chatRef = useRef(chat)
  useEffect(() => {
    chatRef.current = chat
  }, [chat])

  useEffect(() => {
    if (persist) saveChat(hotel.slug, chat)
  }, [chat, hotel.slug, persist])

  // Keep the newest message in view by scrolling only the chat's own scroller. scrollIntoView()
  // also scrolled every ancestor (the window, overflow-hidden boxes), which showed a blank
  // area under the page on long chats (Day 6 QA). Cards and photos that finish loading later
  // change the height, so follow size changes too while the reader is near the bottom.
  useEffect(() => {
    const el = scroller.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [chat.items.length, busy])
  useEffect(() => {
    const el = scroller.current
    const inner = content.current
    if (!el || !inner || typeof ResizeObserver === 'undefined') return
    let lastHeight = inner.offsetHeight
    const ro = new ResizeObserver(() => {
      const grew = inner.offsetHeight - lastHeight
      lastHeight = inner.offsetHeight
      const nearBottom = el.scrollHeight - grew - el.scrollTop - el.clientHeight < 120
      if (grew > 0 && nearBottom) el.scrollTo({ top: el.scrollHeight })
    })
    ro.observe(inner)
    return () => ro.disconnect()
  }, [])

  const update = (f: (c: StoredChat) => StoredChat) => setChat((c) => f(c))

  async function deliver(item: ChatItem) {
    setBusy(true)
    update((c) => ({ ...c, items: c.items.map((i) => (i.id === item.id ? { ...i, status: 'sending', error: undefined } : i)) }))
    try {
      const res = await api.sendChat(hotel.slug, {
        conversation_id: chatRef.current.conversation_id,
        client_message_id: item.client_message_id!,
        message: item.text,
      })
      update((c) => ({
        conversation_id: res.conversation_id,
        items: [
          ...c.items.map((i) => (i.id === item.id ? { ...i, status: undefined } : i)),
          { id: res.message_id ?? `${item.client_message_id}:reply`, role: 'agent', text: res.reply, response: res },
        ],
      }))
    } catch (e) {
      update((c) => ({ ...c, items: c.items.map((i) => (i.id === item.id ? { ...i, status: 'failed', error: errorText(e) } : i)) }))
    } finally {
      setBusy(false)
    }
  }

  function send(message: string) {
    const m = message.trim()
    if (!m || busy) return
    const item: ChatItem = { id: newId(), role: 'guest', text: m, client_message_id: newId(), status: 'sending' }
    update((c) => ({ ...c, items: [...c.items, item] }))
    setText('')
    void deliver(item)
  }

  async function newChat() {
    const id = chat.conversation_id
    setChat({ conversation_id: null, items: [] })
    if (persist) clearChat(hotel.slug)
    // Closing the chat triggers the summary (BR-42); a failure here doesn't block a new chat.
    if (id) await api.endChat(hotel.slug, id).catch(() => undefined)
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    send(text)
  }

  const lastAgent = [...chat.items].reverse().find((i) => i.role === 'agent')
  const pendingId = lastAgent?.response?.pending_action ? lastAgent.id : null
  const roomsById = new Map(hotel.room_types.map((r) => [r.id, r]))

  return (
    <section className={cn('flex min-h-0 min-w-0 flex-col bg-surface', className)} aria-label="Chat">
      {showHeader && (
        <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-1 lg:py-2">
          <div className="flex min-w-0 items-center gap-2.5">
            <Monogram name={hotel.name} className="max-lg:hidden" />
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold leading-tight max-lg:hidden">Front desk, {hotel.name}</p>
              <p className="text-xs text-muted">An AI receptionist. Write in any language.</p>
            </div>
          </div>
          <Button variant="ghost" size="sm" onClick={() => void newChat()} disabled={busy || chat.items.length === 0}>
            <RotateCcw /> New chat
          </Button>
        </div>
      )}

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-4" aria-live="polite">
        <div ref={content} className="mx-auto flex max-w-2xl flex-col gap-3">
          <AgentBubble name={hotel.name}>
            Hello! Welcome to {hotel.name}. I can book a room, help with an existing booking, or answer questions about the hotel. How can I help?
          </AgentBubble>
          {chat.items.length === 0 && (
            <div className="flex flex-wrap gap-2 pl-10">
              {STARTERS.map((s) => (
                <Button key={s} variant="outline" onClick={() => send(s)}>
                  {s}
                </Button>
              ))}
            </div>
          )}

          {chat.items.map((item) =>
            item.role === 'guest' ? (
              <GuestBubble key={item.id} item={item} onRetry={() => void deliver(item)} disabled={busy} />
            ) : (
              <div key={item.id} className="flex flex-col gap-2">
                <AgentBubble name={hotel.name}>
                  <Markdown text={item.text} />
                </AgentBubble>
                {item.response && item.response.suggested_room_type_ids.length > 0 && (
                  <div className="-mx-3 flex gap-2 overflow-x-auto px-3 pb-1 pl-10">
                    {item.response.suggested_room_type_ids.map((id) => {
                      const r = roomsById.get(id)
                      return r ? <RoomCard key={id} room={r} layout="tile" /> : null
                    })}
                  </div>
                )}
                {item.response?.pending_action && (
                  <div className="pl-10">
                    <ReadBackCard action={item.response.pending_action} active={item.id === pendingId} />
                  </div>
                )}
                {item.response?.booking && (
                  <div className="pl-10">
                    <ConfirmationCard booking={item.response.booking} hotelName={hotel.name} />
                  </div>
                )}
                {item.response?.handoff && <p className="pl-10 text-xs text-accent-ink">The hotel team has been notified.</p>}
                {item.id === lastAgent?.id && item.response && item.response.quick_replies.length > 0 && (
                  <div className="flex flex-wrap gap-2 pl-10" role="group" aria-label="Quick replies">
                    {item.response.quick_replies.map((q) => (
                      <Button
                        key={q}
                        size="sm"
                        variant={/^yes\b/i.test(q) ? 'default' : 'outline'}
                        className="rounded-full"
                        disabled={busy}
                        onClick={() => send(q)}
                      >
                        {q}
                      </Button>
                    ))}
                  </div>
                )}
              </div>
            ),
          )}
          {busy && (
            <div className="flex items-center gap-2 pl-10 text-sm text-muted">
              <Spinner className="size-4" /> Typing…
            </div>
          )}
        </div>
      </div>

      <form onSubmit={onSubmit} className="flex gap-2 border-t border-line p-3">
        <label htmlFor="chat-input" className="sr-only">
          Message
        </label>
        <input
          id="chat-input"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Type a message…"
          autoComplete="off"
          maxLength={2000}
          className="h-10 flex-1 rounded-full border border-line-strong px-4 text-sm bg-surface focus:border-focus focus:outline-none focus:ring-2 focus:ring-focus"
        />
        <Button type="submit" size="icon" className="size-10 rounded-full" disabled={busy || !text.trim()} aria-label="Send">
          <Send />
        </Button>
      </form>
    </section>
  )
}

function AgentBubble({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div className="flex items-end gap-2">
      <Monogram name={name} size="sm" />
      <div className="min-w-0 max-w-[85%] rounded-2xl rounded-bl-sm bg-surface-2 px-3 py-2 text-sm">{children}</div>
    </div>
  )
}

function GuestBubble({ item, onRetry, disabled }: { item: ChatItem; onRetry: () => void; disabled: boolean }) {
  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex items-end gap-2">
        <p className={cn('max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-primary px-3 py-2 text-sm text-on-primary', item.status === 'sending' && 'opacity-70')}>{item.text}</p>
      </div>
      {item.status === 'failed' && (
        <p className="text-xs text-error-ink">
          {item.error ?? 'Not sent.'}{' '}
          <button type="button" className="font-medium underline" onClick={onRetry} disabled={disabled}>
            Retry
          </button>
        </p>
      )}
    </div>
  )
}
