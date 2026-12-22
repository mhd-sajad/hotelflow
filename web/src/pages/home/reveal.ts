/** Homepage motion helpers (hotelflow-ui skill, "Motion"). Used sparingly: text never waits long. */
import { useEffect, useRef, useState, type CSSProperties, type TransitionEvent } from 'react'
import { cn } from '@/lib/utils'

/** CSS entrance for content on screen at load (index.css `hf-pop-in`, 250 ms; off with reduced motion). */
export const ENTER = 'motion-safe:animate-[hf-pop-in_var(--dur-slow)_var(--ease-out)_both]'
export const delay = (ms: number): CSSProperties => ({ animationDelay: `${ms}ms` })

type RevealState = 'shown' | 'waiting'

/**
 * Scroll reveal that fails open: the element renders visible; after mount, if it starts below
 * the fold and motion is allowed, it waits (faded) until it scrolls into view.
 */
export function useReveal<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [state, setState] = useState<RevealState>('shown')
  const [waited, setWaited] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof IntersectionObserver === 'undefined') return
    if (!window.matchMedia('(prefers-reduced-motion: no-preference)').matches) return
    if (el.getBoundingClientRect().top < window.innerHeight * 0.9) return
    setState('waiting')
    setWaited(true)
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setState('shown')
          io.disconnect()
        }
      },
      { rootMargin: '0px 0px -10% 0px' },
    )
    io.observe(el)
    // Never leave content hidden if the observer does not fire (e.g. printing, odd browsers).
    const t = window.setTimeout(() => setState('shown'), 6000)
    return () => {
      io.disconnect()
      window.clearTimeout(t)
    }
  }, [])
  const waiting = state === 'waiting'
  /** Stagger delay for child `i`, only while the reveal plays (hovers stay instant). */
  const delayFor = (i: number, base = 80): CSSProperties | undefined =>
    waited && !waiting ? { transitionDelay: `${base + i * 60}ms` } : undefined
  return { ref, waiting, delayFor }
}

/** Drop a stagger delay once the reveal has played, so later hovers start at once. */
export const clearDelay = (e: TransitionEvent<HTMLElement>) => {
  if (e.target === e.currentTarget) e.currentTarget.style.transitionDelay = ''
}

/** Classes for a revealed block: 250 ms fade + 12 px rise. */
export const reveal = (waiting: boolean) =>
  cn('transition-[opacity,translate,scale,box-shadow,border-color] duration-[250ms] ease-out', waiting && 'translate-y-3 opacity-0')
