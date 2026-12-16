import { useEffect, useState, type RefObject } from 'react'

/**
 * True once `target` (default: the window) has scrolled past `threshold` px. Passive listener,
 * one read per animation frame.
 */
export function useScrolled(target?: RefObject<HTMLElement | null>, threshold = 4): boolean {
  const [scrolled, setScrolled] = useState(false)
  useEffect(() => {
    const el = target?.current ?? null
    const read = () => (el ? el.scrollTop : window.scrollY) > threshold
    let frame = 0
    const onScroll = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => setScrolled(read()))
    }
    onScroll()
    const src: HTMLElement | Window = el ?? window
    src.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      cancelAnimationFrame(frame)
      src.removeEventListener('scroll', onScroll)
    }
  }, [target, threshold])
  return scrolled
}
