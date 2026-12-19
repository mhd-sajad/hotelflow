/**
 * The manager portal's live connection (WS /api/{hotel}/live) with reconnects and an idle close.
 *
 * - Drops reconnect with backoff (1 s doubling to 30 s); code 1008 (login expired or refused)
 *   ends the feed and calls `onExpired`.
 * - A tab hidden for `hiddenCloseMs` (15 minutes) closes its socket, so a forgotten tab doesn't
 *   keep the API replica awake on Azure (owner, 19 Dec; docs/deployment.md §3). It reconnects as
 *   soon as the tab is visible again.
 * - After any reconnect, `onResync` runs: events sent while the socket was closed were missed,
 *   so the pages reload what they show.
 *
 * Everything the browser provides is passed in, so the logic runs in unit tests without a DOM.
 */
import type { LiveEvent } from './types'

export const HIDDEN_CLOSE_MS = 15 * 60_000
const FIRST_RETRY_MS = 1000
const MAX_RETRY_MS = 30_000

export interface SocketLike {
  onopen: ((ev: unknown) => void) | null
  onmessage: ((ev: { data: unknown }) => void) | null
  onclose: ((ev: { code: number }) => void) | null
  close(code?: number): void
}

export interface Visibility {
  hidden(): boolean
  /** Calls `f` on every visibility change; returns the unsubscribe function. */
  onChange(f: () => void): () => void
}

export interface LiveOptions {
  open: () => SocketLike
  onEvent: (e: LiveEvent) => void
  onExpired?: () => void
  onResync?: () => void
  visibility?: Visibility
  hiddenCloseMs?: number
}

export function documentVisibility(): Visibility | undefined {
  if (typeof document === 'undefined') return undefined
  return {
    hidden: () => document.visibilityState === 'hidden',
    onChange: (f) => {
      document.addEventListener('visibilitychange', f)
      return () => document.removeEventListener('visibilitychange', f)
    },
  }
}

/** Starts the connection; returns the function that stops it for good. */
export function connectLive(opts: LiveOptions): () => void {
  const hiddenCloseMs = opts.hiddenCloseMs ?? HIDDEN_CLOSE_MS
  let ws: SocketLike | null = null
  let stopped = false // unsubscribed or login expired: never reconnect
  let paused = false // closed because the tab was hidden too long
  let connectedOnce = false
  let retry: ReturnType<typeof setTimeout> | undefined
  let idle: ReturnType<typeof setTimeout> | undefined

  const connect = (delay: number) => {
    const socket = opts.open()
    ws = socket
    socket.onopen = () => {
      if (connectedOnce) opts.onResync?.()
      connectedOnce = true
      delay = FIRST_RETRY_MS
    }
    socket.onmessage = (m) => opts.onEvent(JSON.parse(String(m.data)) as LiveEvent)
    socket.onclose = (e) => {
      if (ws !== socket) return // an old socket closing after a pause/resume
      ws = null
      if (e.code === 1008) {
        stopped = true
        opts.onExpired?.()
        return
      }
      if (stopped || paused) return
      retry = setTimeout(() => connect(Math.min(delay * 2, MAX_RETRY_MS)), delay)
    }
  }

  const pause = () => {
    paused = true
    clearTimeout(retry)
    const socket = ws
    ws = null
    socket?.close(1000)
  }

  const onVisibility = () => {
    if (stopped || !opts.visibility) return
    if (opts.visibility.hidden()) {
      clearTimeout(idle)
      idle = setTimeout(pause, hiddenCloseMs)
      return
    }
    clearTimeout(idle)
    if (paused) {
      paused = false
      connect(FIRST_RETRY_MS)
    }
  }

  const offVisibility = opts.visibility?.onChange(onVisibility)
  connect(FIRST_RETRY_MS)
  if (opts.visibility?.hidden()) onVisibility() // opened in a background tab

  return () => {
    stopped = true
    clearTimeout(retry)
    clearTimeout(idle)
    offVisibility?.()
    const socket = ws
    ws = null
    socket?.close()
  }
}
