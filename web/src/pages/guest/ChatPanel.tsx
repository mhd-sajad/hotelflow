/**
 * The chat itself (SPEC §11): greeting + starter buttons, messages, room cards the agent
 * suggests, read-back with yes/no chips, confirmation card. Used by the guest page and by the
 * signup wizard's test-chat step.
 *
 * One message at a time (SPEC §5.7): input and chips are disabled while a reply is pending, so
 * a double click can't send "yes" twice; if it did, the API dedupes `client_message_id`.
 */
import { Bot, RotateCcw, Send, UserRound } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, type HotelPublic } from '@/api'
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

export function ChatPanel({ hotel, className, persist = true }: { hotel: HotelPublic; className?: string; persist?: boolean }) {
  const [chat, setChat] = useState<StoredChat>(() => (persist ? loadChat(hotel.slug) : { conversation_id: null, items: [] }))
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)
  const chatRef = useRef(chat)
  useEffect(() => {
    chatRef.current = chat
  }, [chat])

  useEffect(() => {
    if (persist) saveChat(hotel.slug, chat)
  }, [chat, hotel.slug, persist])

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [chat.items.length, busy])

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
          { id: res.message_id, role: 'agent', text: res.reply, response: res },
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
    <section className={cn('flex min-h-0 min-w-0 flex-col bg-white', className)} aria-label="Chat">
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-2">
        <div className="flex items-center gap-2">
          <span className="flex size-8 items-center justify-center rounded-full bg-brand-600 text-white">
            <Bot className="size-4" />
          </span>
          <div>
            <p className="text-sm font-semibold leading-tight">{hotel.name} receptionist</p>
            <p className="text-xs text-slate-500">AI assistant · replies in your language</p>
          </div>
        </div>
        <Button variant="ghost" size="sm" onClick={() => void newChat()} disabled={busy || chat.items.length === 0}>
          <RotateCcw /> New chat
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-4" aria-live="polite">
        <div className="mx-auto flex max-w-2xl flex-col gap-3">
          <AgentBubble>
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
                <AgentBubble>{item.text}</AgentBubble>
                {item.response && item.response.suggested_room_type_ids.length > 0 && (
                  <div className="-mx-3 flex gap-2 overflow-x-auto px-3 pb-1 pl-13">
                    {item.response.suggested_room_type_ids.map((id) => {
                      const r = roomsById.get(id)
                      return r ? <RoomCard key={id} room={r} compact /> : null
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
                    <ConfirmationCard booking={item.response.booking} />
                  </div>
                )}
                {item.response?.handoff && <p className="pl-10 text-xs text-amber-700">The hotel team has been notified.</p>}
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
            <div className="flex items-center gap-2 pl-10 text-sm text-slate-500">
              <Spinner className="size-4" /> Typing…
            </div>
          )}
          <div ref={bottom} />
        </div>
      </div>

      <form onSubmit={onSubmit} className="flex gap-2 border-t border-slate-200 p-3">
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
          className="h-10 flex-1 rounded-full border border-slate-300 px-4 text-sm focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-100"
        />
        <Button type="submit" size="icon" className="size-10 rounded-full" disabled={busy || !text.trim()} aria-label="Send">
          <Send />
        </Button>
      </form>
    </section>
  )
}

function AgentBubble({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-end gap-2">
      <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-brand-100 text-brand-700">
        <Bot className="size-4" />
      </span>
      <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-bl-sm bg-slate-100 px-3 py-2 text-sm">{children}</p>
    </div>
  )
}

function GuestBubble({ item, onRetry, disabled }: { item: ChatItem; onRetry: () => void; disabled: boolean }) {
  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex items-end gap-2">
        <p className={cn('max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-brand-600 px-3 py-2 text-sm text-white', item.status === 'sending' && 'opacity-70')}>{item.text}</p>
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-600">
          <UserRound className="size-4" />
        </span>
      </div>
      {item.status === 'failed' && (
        <p className="mr-10 text-xs text-red-700">
          {item.error ?? 'Not sent.'}{' '}
          <button type="button" className="font-medium underline" onClick={onRetry} disabled={disabled}>
            Retry
          </button>
        </p>
      )}
    </div>
  )
}
