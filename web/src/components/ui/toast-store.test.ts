import { afterEach, describe, expect, it, vi } from 'vitest'
import { MAX_TOASTS, dismissToast, getToasts, subscribeToasts, toast } from './toast-store'

afterEach(() => {
  getToasts().forEach((t) => dismissToast(t.id))
  vi.useRealTimers()
})

describe('toast store', () => {
  it('adds a toast, tells subscribers and keeps at most MAX_TOASTS', () => {
    const seen = vi.fn()
    const off = subscribeToasts(seen)
    for (let i = 0; i < MAX_TOASTS + 2; i++) toast({ title: `t${i}`, duration: 0 })
    off()
    expect(seen).toHaveBeenCalledTimes(MAX_TOASTS + 2)
    expect(getToasts().map((t) => t.title)).toEqual(['t2', 't3', 't4'])
    expect(getToasts()[0].tone).toBe('info')
  })

  it('hides itself after its duration; errors stay longer', () => {
    vi.useFakeTimers()
    toast({ title: 'saved', tone: 'success' })
    toast({ title: 'failed', tone: 'error' })
    vi.advanceTimersByTime(4000)
    expect(getToasts().map((t) => t.title)).toEqual(['failed'])
    vi.advanceTimersByTime(2000)
    expect(getToasts()).toEqual([])
  })

  it('dismiss of an unknown id changes nothing', () => {
    const id = toast({ title: 'x', duration: 0 })
    const before = getToasts()
    dismissToast(id + 999)
    expect(getToasts()).toBe(before)
  })
})
