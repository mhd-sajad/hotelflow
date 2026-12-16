import { useRef, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

export type TabItem<T extends string> = { value: T; label: ReactNode; count?: number }

/**
 * Segmented tabs (WAI-ARIA tabs pattern): arrow keys, Home and End move between tabs and select
 * them; only the selected tab is in the Tab order. The selected tab is a raised surface; colours
 * and shadow ease over 200 ms.
 */
export function Tabs<T extends string>({
  id,
  label,
  items,
  value,
  onChange,
  className,
}: {
  id: string
  /** Accessible name of the tab list. */
  label: string
  items: TabItem<T>[]
  value: T
  onChange: (v: T) => void
  className?: string
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const onKey = (e: KeyboardEvent, i: number) => {
    const last = items.length - 1
    const next = e.key === 'ArrowRight' ? (i === last ? 0 : i + 1) : e.key === 'ArrowLeft' ? (i === 0 ? last : i - 1) : e.key === 'Home' ? 0 : e.key === 'End' ? last : -1
    if (next < 0) return
    e.preventDefault()
    onChange(items[next].value)
    refs.current[next]?.focus()
  }
  return (
    <div role="tablist" aria-label={label} className={cn('inline-flex max-w-full gap-1 overflow-x-auto rounded-lg bg-surface-2 p-1', className)}>
      {items.map((t, i) => {
        const selected = t.value === value
        return (
          <button
            key={t.value}
            ref={(el) => {
              refs.current[i] = el
            }}
            type="button"
            role="tab"
            id={`${id}-tab-${t.value}`}
            aria-selected={selected}
            aria-controls={`${id}-panel-${t.value}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(t.value)}
            onKeyDown={(e) => onKey(e, i)}
            className={cn(
              'inline-flex shrink-0 cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium transition-[background-color,color,box-shadow] duration-200 ease-out',
              selected ? 'bg-surface text-ink shadow-card' : 'text-muted hover:bg-surface/60 hover:text-ink',
            )}
          >
            {t.label}
            {t.count !== undefined && <span className="num rounded-full bg-surface-2 px-1.5 text-xs text-muted">{t.count}</span>}
          </button>
        )
      })}
    </div>
  )
}
