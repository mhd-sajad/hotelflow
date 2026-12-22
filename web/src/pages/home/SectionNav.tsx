/**
 * "On this page" menu of the homepage: plain anchor links that stay under the site header.
 * From 1024 px all sections show in one row; below that it is one slim button with the current
 * section's name that opens the list.
 */
import { ChevronDown } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { SECTIONS, type SectionId } from '@/content/home'
import { cn } from '@/lib/utils'

/** The section under the reading line (about a third down the screen), or null above the first. */
function useCurrentSection(): SectionId | null {
  const [current, setCurrent] = useState<SectionId | null>(null)
  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return
    const inView = new Set<string>()
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) inView.add(e.target.id)
          else inView.delete(e.target.id)
        }
        setCurrent(SECTIONS.findLast((s) => inView.has(s.id))?.id ?? null)
      },
      { rootMargin: '-30% 0px -69% 0px' },
    )
    for (const s of SECTIONS) {
      const el = document.getElementById(s.id)
      if (el) io.observe(el)
    }
    return () => io.disconnect()
  }, [])
  return current
}

export function SectionNav() {
  const current = useCurrentSection()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLElement>(null)
  const button = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      button.current?.focus()
    }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const label = SECTIONS.find((s) => s.id === current)?.label
  return (
    <nav
      ref={ref}
      aria-label="On this page"
      className="sticky top-[calc(env(safe-area-inset-top)+3.75rem)] z-20 border-y border-line bg-bg"
    >
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls="section-list"
        onClick={() => setOpen((o) => !o)}
        className="flex h-11 w-full cursor-pointer items-center justify-between gap-3 px-4 text-sm lg:hidden"
      >
        <span className="min-w-0 truncate">
          <span className="text-muted">On this page{label ? ': ' : ''}</span>
          {label && <span className="font-semibold">{label}</span>}
        </span>
        <ChevronDown aria-hidden="true" className={cn('size-4 shrink-0 transition-transform duration-200 ease-out', open && 'rotate-180')} />
      </button>
      <ul
        id="section-list"
        className={cn(
          'mx-auto max-w-6xl lg:flex lg:justify-between lg:px-4',
          'max-lg:absolute max-lg:inset-x-0 max-lg:top-full max-lg:grid max-lg:max-h-[70dvh] max-lg:grid-cols-2 max-lg:overflow-y-auto max-lg:border-b max-lg:border-line max-lg:bg-surface max-lg:p-2 max-lg:shadow-card-hover',
          !open && 'max-lg:hidden',
        )}
      >
        {SECTIONS.map((s) => (
          <li key={s.id}>
            <a
              href={`#${s.id}`}
              aria-current={current === s.id ? 'true' : undefined}
              onClick={() => setOpen(false)}
              className={cn(
                'block text-sm whitespace-nowrap transition-colors duration-200 hover:text-ink',
                'max-lg:rounded-md max-lg:px-3 max-lg:py-3 lg:-mb-px lg:border-b-2 lg:py-2.5',
                current === s.id
                  ? 'border-brass text-ink max-lg:bg-primary-soft max-lg:font-semibold'
                  : 'border-transparent text-muted max-lg:hover:bg-surface-2',
              )}
            >
              {s.label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  )
}
