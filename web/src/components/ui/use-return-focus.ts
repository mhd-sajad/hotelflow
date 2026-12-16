import { useEffect, useRef } from 'react'

/**
 * Remembers what had focus when `open` turns true and puts focus back there when it turns false
 * (Esc, close button or backdrop). Browsers do this for <dialog> unevenly, so we do it ourselves.
 */
export function useReturnFocus(open: boolean): void {
  const opener = useRef<HTMLElement | null>(null)
  useEffect(() => {
    if (open) {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      return
    }
    const el = opener.current
    opener.current = null
    if (el && el.isConnected) el.focus({ preventScroll: true })
  }, [open])
}
