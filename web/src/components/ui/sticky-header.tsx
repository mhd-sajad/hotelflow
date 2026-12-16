import type { HTMLAttributes, RefObject } from 'react'
import { cn } from '@/lib/utils'
import { useScrolled } from './use-scrolled'

type Props = HTMLAttributes<HTMLElement> & {
  /** The element that scrolls under the header, when it is not the window (e.g. the chat list). */
  scrollRef?: RefObject<HTMLElement | null>
  /** `sticky` (default) sticks inside its scroll parent; `static` only changes look on scroll. */
  position?: 'sticky' | 'static'
}

/**
 * Page header: transparent at the top; after scrolling, translucent ivory (light) or deep green
 * (dark) with blur, a thin border and a light shadow. Solid when the browser has no
 * backdrop-filter or the person asks for reduced transparency. Pads for phone safe areas.
 * Styles: `.hf-header` in index.css.
 */
export function StickyHeader({ scrollRef, position = 'sticky', className, ...p }: Props) {
  const scrolled = useScrolled(scrollRef)
  return (
    <header
      data-scrolled={scrolled || undefined}
      className={cn('hf-header z-30', position === 'sticky' && 'sticky top-0', className)}
      {...p}
    />
  )
}
