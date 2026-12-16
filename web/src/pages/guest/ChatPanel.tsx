/**
 * The chat itself (SPEC §11): greeting + starter buttons, messages, room cards the agent
 * suggests, read-back with yes/no chips, confirmation card. Used by the guest page, the
 * homepage demo and the signup wizard's test-chat step.
 *
 * One message at a time (SPEC §5.7): input and chips are disabled while a reply is pending, so
 * a double click can't send "yes" twice; if it did, the API dedupes `client_message_id`.
 *
 * Motion (hotelflow-ui skill): only messages added after the chat is on screen fade in; a chat
 * restored from localStorage appears at once. The typing dots show only while a request is
 * really pending, and the connection indicator only reflects real answers (`connection.ts`).
 */
import { AlertCircle, ArrowUp, Bell, Clock, RotateCcw, RotateCw } from 'lucide-react'
import { AnimatePresence, m, useReducedMotion } from 'motion/react'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, type HotelPublic } from '@/api'
import { Markdown } from '@/components/Markdown'
import { Monogram } from '@/components/Monogram'
import { RoomCard } from '@/components/RoomCard'
import { Button } from '@/components/ui/button'
import { fadeIn, fadeUp } from '@/components/ui/motion-presets'
import { useScrolled } from '@/components/ui/use-scrolled'
import { cn, newId } from '@/lib/utils'
import { ConfirmationCard, ReadBackCard } from './ChatCards'
import { clearChat, loadChat, saveChat, type ChatItem, type StoredChat } from './chatStore'
import { connectionAfterError, sendErrorText, type ConnectionState } from './connection'

const STARTERS = ['Book a room', 'Manage my booking', 'Ask a question']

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
  // The panel is only rendered once the hotel came back from the API, so that is the first
  // real answer: "Connected". Later answers and network failures update it.
  const [connection, setConnection] = useState<ConnectionState>('connected')
  const scroller = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const scrolled = useScrolled(scroller)
  const chatRef = useRef(chat)
  // Items already on screen at mount (a restored chat) don't animate in.
  const [restored] = useState(() => new Set(chat.items.map((i) => i.id)))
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
      setConnection('connected')
      update((c) => ({
        conversation_id: res.conversation_id,
        items: [
          ...c.items.map((i) => (i.id === item.id ? { ...i, status: undefined } : i)),
          { id: res.message_id ?? `${item.client_message_id}:reply`, role: 'agent', text: res.reply, response: res },
        ],
      }))
    } catch (e) {
      setConnection(connectionAfterError(e))
      update((c) => ({ ...c, items: c.items.map((i) => (i.id === item.id ? { ...i, status: 'failed', error: sendErrorText(e) } : i)) }))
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
    input.current?.focus()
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
  const isNew = (id: string) => !restored.has(id)

  return (
    <section className={cn('flex min-h-0 min-w-0 flex-col bg-surface', className)} aria-label="Chat">
      {showHeader && (
        <div
          className={cn(
            'relative z-10 flex items-center justify-between gap-2 border-b px-4 py-1.5 transition-[border-color,box-shadow] duration-200 lg:py-2',
            scrolled ? 'border-line shadow-card' : 'border-line/60',
          )}
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <Monogram name={hotel.name} className="max-lg:hidden" />
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold leading-tight max-lg:hidden">Front desk, {hotel.name}</p>
              <ConnectionStatus state={connection} />
            </div>
          </div>
          <Button variant="ghost" size="sm" onClick={() => void newChat()} disabled={busy || chat.items.length === 0}>
            <RotateCcw /> New chat
          </Button>
        </div>
      )}

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 pt-4 pb-6" aria-live="polite">
        <div ref={content} className="mx-auto flex max-w-2xl flex-col gap-3">
          <AgentBubble name={hotel.name}>
            Hello! Welcome to {hotel.name}. I can book a room, help with an existing booking, or answer questions about the hotel. How can I help?
          </AgentBubble>
          <p className="pl-10 text-xs text-muted">An AI receptionist. Write in any language.</p>
          {chat.items.length === 0 && (
            <div className="flex flex-wrap gap-2 pl-10">
              {STARTERS.map((s) => (
                <Button key={s} variant="outline" className="rounded-full" onClick={() => send(s)}>
                  {s}
                </Button>
              ))}
            </div>
          )}

          {chat.items.map((item) => (
            <Entrance key={item.id} animate={isNew(item.id)}>
              {item.role === 'guest' ? (
                <GuestBubble item={item} onRetry={() => void deliver(item)} disabled={busy} />
              ) : (
                <div className="flex flex-col gap-2">
                  <AgentBubble name={hotel.name}>
                    <Markdown text={item.text} />
                  </AgentBubble>
                  {item.response && item.response.suggested_room_type_ids.length > 0 && (
                    <ul
                      className="-mx-3 flex snap-x snap-mandatory scroll-pl-10 gap-2.5 overflow-x-auto px-3 pt-0.5 pb-2 pl-10"
                      aria-label="Suggested rooms"
                    >
                      {item.response.suggested_room_type_ids.map((id) => {
                        const r = roomsById.get(id)
                        return r ? (
                          <li key={id} className="snap-start">
                            <RoomCard room={r} layout="tile" />
                          </li>
                        ) : null
                      })}
                    </ul>
                  )}
                  {item.response?.pending_action && (
                    <div className="pl-10">
                      <ReadBackCard action={item.response.pending_action} active={item.id === pendingId} />
                    </div>
                  )}
                  {item.response?.booking && (
                    <div className="pl-10">
                      <ConfirmationCard booking={item.response.booking} hotelName={hotel.name} celebrate={isNew(item.id)} />
                    </div>
                  )}
                  {item.response?.handoff && (
                    <p className="ml-10 flex w-fit items-center gap-1.5 rounded-full bg-primary-soft px-3 py-1 text-xs font-medium text-accent-ink">
                      <Bell className="size-3.5" aria-hidden="true" /> The hotel team has been notified.
                    </p>
                  )}
                  {item.id === lastAgent?.id && item.response && item.response.quick_replies.length > 0 && (
                    <div className="flex flex-wrap gap-2 pl-10" role="group" aria-label="Quick replies">
                      {item.response.quick_replies.map((q) => (
                        <Button
                          key={q}
                          size="sm"
                          variant={/^yes\b/i.test(q) ? 'default' : 'outline'}
                          className="h-9 rounded-full px-4 text-sm"
                          disabled={busy}
                          onClick={() => send(q)}
                        >
                          {q}
                        </Button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </Entrance>
          ))}
          <AnimatePresence>{busy && <TypingDots key="typing" name={hotel.name} />}</AnimatePresence>
        </div>
      </div>

      <form
        onSubmit={onSubmit}
        className="flex shrink-0 items-center gap-2 border-t border-line bg-surface px-3 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"
      >
        <label htmlFor="chat-input" className="sr-only">
          Message
        </label>
        <input
          ref={input}
          id="chat-input"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={busy ? 'Waiting for the reply…' : 'Type a message…'}
          autoComplete="off"
          enterKeyHint="send"
          maxLength={2000}
          className="h-11 min-w-0 flex-1 rounded-full border border-line-strong bg-surface px-4 text-base transition-[border-color,box-shadow] duration-200 placeholder:text-muted focus:border-focus focus:ring-2 focus:ring-focus focus:outline-none sm:text-sm"
        />
        <Button type="submit" size="icon" className="size-11 shrink-0 rounded-full" disabled={busy || !text.trim()} aria-label="Send">
          <ArrowUp className="size-5!" />
        </Button>
      </form>
    </section>
  )
}

/** Soft entrance for a message added while the chat is on screen; restored ones render as is. */
function Entrance({ animate, children }: { animate: boolean; children: ReactNode }) {
  if (!animate) return <div>{children}</div>
  return (
    <m.div variants={fadeUp} initial="hidden" animate="show">
      {children}
    </m.div>
  )
}

/** Real state: "Connected" after the hotel loaded or a reply arrived; never "Online" by default. */
function ConnectionStatus({ state }: { state: ConnectionState }) {
  const ok = state === 'connected'
  return (
    <p role="status" className={cn('flex items-center gap-1.5 text-xs', ok ? 'text-muted' : 'font-medium text-error-ink')}>
      <span aria-hidden="true" className={cn('size-2 rounded-full transition-colors duration-200', ok ? 'bg-success' : 'bg-error')} />
      {ok ? 'Connected' : 'Connection problem'}
    </p>
  )
}

/** Shown only while a sendChat request is pending; no invented "thinking" steps. */
function TypingDots({ name }: { name: string }) {
  const reduce = useReducedMotion()
  return (
    <m.div className="flex items-end gap-2" variants={fadeIn} initial="hidden" animate="show" exit="hidden">
      <Monogram name={name} size="sm" />
      <div className="flex h-9 items-center gap-1 rounded-2xl rounded-bl-sm bg-surface-2 px-3.5">
        {[0, 1, 2].map((i) =>
          reduce ? (
            <span key={i} className="size-1.5 rounded-full bg-muted" />
          ) : (
            <m.span
              key={i}
              className="size-1.5 rounded-full bg-muted"
              animate={{ y: [0, -3, 0], opacity: [0.45, 1, 0.45] }}
              transition={{ duration: 0.9, repeat: Infinity, ease: 'easeInOut', delay: i * 0.15 }}
            />
          ),
        )}
        <span className="sr-only">Waiting for the reply</span>
      </div>
    </m.div>
  )
}

function AgentBubble({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex items-end gap-2">
      <Monogram name={name} size="sm" />
      <div className="min-w-0 max-w-[85%] rounded-2xl rounded-bl-sm bg-surface-2 px-3.5 py-2.5 text-sm leading-relaxed">{children}</div>
    </div>
  )
}

function GuestBubble({ item, onRetry, disabled }: { item: ChatItem; onRetry: () => void; disabled: boolean }) {
  const failed = item.status === 'failed'
  const sending = item.status === 'sending'
  return (
    <div className="flex flex-col items-end gap-1">
      <p
        className={cn(
          'max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-primary px-3.5 py-2.5 text-sm leading-relaxed text-on-primary transition-opacity duration-200',
          sending && 'opacity-75',
          failed && 'opacity-60',
        )}
      >
        {item.text}
      </p>
      {sending && (
        <p className="flex items-center gap-1 text-xs text-muted">
          <Clock className="size-3" aria-hidden="true" /> Sending
        </p>
      )}
      {failed && (
        <div role="alert" className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1 text-xs text-error-ink">
          <span className="flex items-center gap-1">
            <AlertCircle className="size-3.5 shrink-0" aria-hidden="true" />
            {item.error ?? 'Not sent.'}
          </span>
          <Button type="button" variant="outline" size="sm" className="h-7 rounded-full px-2.5 text-xs" onClick={onRetry} disabled={disabled}>
            <RotateCw className="size-3.5!" /> Retry
          </Button>
        </div>
      )}
    </div>
  )
}
