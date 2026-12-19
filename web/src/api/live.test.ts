import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { connectLive, HIDDEN_CLOSE_MS, type SocketLike, type Visibility } from './live'

class FakeSocket implements SocketLike {
  onopen: ((ev: unknown) => void) | null = null
  onmessage: ((ev: { data: unknown }) => void) | null = null
  onclose: ((ev: { code: number }) => void) | null = null
  closed = false
  close(code = 1000) {
    if (this.closed) return
    this.closed = true
    this.onclose?.({ code })
  }
  serverOpens() {
    this.onopen?.({})
  }
  serverDrops(code = 1006) {
    this.closed = true
    this.onclose?.({ code })
  }
}

function fakeVisibility(hidden = false) {
  const listeners = new Set<() => void>()
  const v: Visibility & { set(h: boolean): void } = {
    hidden: () => hidden,
    onChange: (f) => {
      listeners.add(f)
      return () => listeners.delete(f)
    },
    set(h: boolean) {
      hidden = h
      for (const f of listeners) f()
    },
  }
  return v
}

describe('connectLive', () => {
  let sockets: FakeSocket[]
  const open = () => {
    const s = new FakeSocket()
    sockets.push(s)
    return s
  }
  beforeEach(() => {
    sockets = []
    vi.useFakeTimers()
  })
  afterEach(() => vi.useRealTimers())

  it('closes after 15 minutes hidden and reconnects with a resync when visible', () => {
    const vis = fakeVisibility()
    const onResync = vi.fn()
    const stop = connectLive({ open, onEvent: () => {}, onResync, visibility: vis })
    sockets[0].serverOpens()

    vis.set(true)
    vi.advanceTimersByTime(HIDDEN_CLOSE_MS - 1000)
    expect(sockets[0].closed).toBe(false) // still within 15 minutes
    vi.advanceTimersByTime(1000)
    expect(sockets[0].closed).toBe(true)
    vi.advanceTimersByTime(10 * 60_000)
    expect(sockets).toHaveLength(1) // paused: no reconnect while hidden

    vis.set(false)
    expect(sockets).toHaveLength(2)
    sockets[1].serverOpens()
    expect(onResync).toHaveBeenCalledTimes(1)
    stop()
    expect(sockets[1].closed).toBe(true)
  })

  it('keeps the socket when the tab comes back within 15 minutes', () => {
    const vis = fakeVisibility()
    connectLive({ open, onEvent: () => {}, visibility: vis })
    vis.set(true)
    vi.advanceTimersByTime(5 * 60_000)
    vis.set(false)
    vi.advanceTimersByTime(HIDDEN_CLOSE_MS)
    expect(sockets).toHaveLength(1)
    expect(sockets[0].closed).toBe(false)
  })

  it('a tab opened in the background also closes after 15 minutes', () => {
    const vis = fakeVisibility(true)
    connectLive({ open, onEvent: () => {}, visibility: vis })
    vi.advanceTimersByTime(HIDDEN_CLOSE_MS)
    expect(sockets[0].closed).toBe(true)
  })

  it('reconnects after a drop with backoff and asks for a resync', () => {
    const onResync = vi.fn()
    connectLive({ open, onEvent: () => {}, onResync })
    sockets[0].serverOpens()
    sockets[0].serverDrops()
    vi.advanceTimersByTime(999)
    expect(sockets).toHaveLength(1)
    vi.advanceTimersByTime(1)
    expect(sockets).toHaveLength(2)
    sockets[1].serverDrops() // never opened: next wait doubles
    vi.advanceTimersByTime(1999)
    expect(sockets).toHaveLength(2)
    vi.advanceTimersByTime(1)
    sockets[2].serverOpens()
    expect(onResync).toHaveBeenCalledTimes(1)
  })

  it('stops for good when the login expired (1008)', () => {
    const onExpired = vi.fn()
    const vis = fakeVisibility()
    connectLive({ open, onEvent: () => {}, onExpired, visibility: vis })
    sockets[0].serverDrops(1008)
    vi.advanceTimersByTime(60_000)
    vis.set(true)
    vis.set(false)
    expect(onExpired).toHaveBeenCalledTimes(1)
    expect(sockets).toHaveLength(1)
  })

  it('passes server events through', () => {
    const onEvent = vi.fn()
    connectLive({ open, onEvent })
    sockets[0].onmessage?.({ data: JSON.stringify({ type: 'alert', alert: { id: 'a' } }) })
    expect(onEvent).toHaveBeenCalledWith({ type: 'alert', alert: { id: 'a' } })
  })
})
