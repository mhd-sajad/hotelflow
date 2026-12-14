/** Manager portal context: slug, JWT, hotel time zone and the shared live connection. */
import { createContext, useContext, useEffect, useRef } from 'react'
import type { LiveEvent } from '@/api'
import { useAsync } from '@/lib/useAsync'

export interface ManagerCtx {
  slug: string
  token: string
  /** Display name, for the monogram (falls back to the slug until settings load). */
  hotelName: string
  /** Hotel time zone: every timestamp is shown in hotel time (BR-04). */
  timezone: string
  /** Subscribe to live events for this hotel; returns unsubscribe. */
  onLive: (f: (e: LiveEvent) => void) => () => void
  /** Call with an API error: a 401 signs the manager out. */
  handleError: (e: unknown) => void
}

export const ManagerContext = createContext<ManagerCtx | null>(null)

export function useManager(): ManagerCtx {
  const v = useContext(ManagerContext)
  if (!v) throw new Error('useManager outside ManagerLayout')
  return v
}

/** `useAsync` for a manager call: passes slug + token, signs out on 401/403. */
export function useManagerData<T>(load: (slug: string, token: string) => Promise<T>, deps: readonly unknown[] = []) {
  const { slug, token, handleError } = useManager()
  return useAsync(
    () =>
      load(slug, token).catch((e: unknown) => {
        handleError(e)
        throw e
      }),
    [slug, token, ...deps],
  )
}

/** Run `f` on every live event while the component is mounted. */
export function useLive(f: (e: LiveEvent) => void): void {
  const { onLive } = useManager()
  const ref = useRef(f)
  useEffect(() => {
    ref.current = f
  })
  useEffect(() => onLive((e) => ref.current(e)), [onLive])
}
