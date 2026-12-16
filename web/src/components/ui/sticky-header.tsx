import type { HTMLAttributes, RefObject } from 'react'
import { cn } from '@/lib/utils'
import { useScrolled } from './use-scrolled'

type Props = HTMLAttributes<HTMLDivElement> & {
  /** The element that scrolls under the header, when it is not the window (e.g. the chat list). */
  scrollRef?: RefObject<HTMLElement | null>
  /** `sticky` (default) sticks inside its scroll parent; `static` only changes look on scroll. */
  position?: 'sticky' | 'static'
}

/**
 * Page header: transparent at the top; after scrolling, translucent ivory (light) or deep green
 * (dark) with blur, a thin border and a light shadow. Solid when the browser has no
 * backdrop-filter or the person asks for reduced transparency. Styles: `.hf-header` in index.css.
 *
 * The outer <header> carries only the look and the phone safe-area padding; `className`,
 * children and other props go on the inner <div>, so padding/layout utilities there work
 * (the `.hf-header` padding is unlayered CSS and would override them on the same element).
 */
export function StickyHeader({ scrollRef, position = 'sticky', className, children, ...p }: Props) {
  const scrolled = useScrolled(scrollRef)
  return (
    <header data-scrolled={scrolled || undefined} className={cn('hf-header z-30', position === 'sticky' && 'sticky top-0')}>
      <div className={className} {...p}>
        {children}
      </div>
    </header>
  )
}
