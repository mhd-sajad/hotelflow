import { AnimatePresence } from 'motion/react'
import { m } from 'motion/react'
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { buttonVariants } from './button-variants'
import { popIn } from './motion-presets'

export type DropdownItem = { label: ReactNode; onSelect: () => void; icon?: ReactNode; destructive?: boolean; disabled?: boolean }

/**
 * Menu button (WAI-ARIA menu button pattern). Enter, Space or ArrowDown opens it on the first
 * item; arrows, Home and End move; Esc or Tab closes and focus returns to the button; a click
 * outside closes it. The menu pops in over 180 ms (`popIn`) and flips to the other side when it
 * would leave the screen.
 */
export function Dropdown({
  label,
  trigger,
  items,
  align = 'end',
  variant = 'outline',
  size = 'default',
  className,
}: {
  /** Accessible name; also the button text when `trigger` is not given. */
  label: string
  trigger?: ReactNode
  items: DropdownItem[]
  align?: 'start' | 'end'
  variant?: 'outline' | 'ghost' | 'secondary'
  size?: 'default' | 'sm' | 'icon'
  className?: string
}) {
  const [open, setOpen] = useState(false)
  // The side the menu hangs from; flipped when the preferred side would leave the screen.
  const [side, setSide] = useState(align)
  const button = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const id = useId()

  const focusItem = (i: number) => {
    const all = [...(menu.current?.querySelectorAll<HTMLButtonElement>('[role=menuitem]:not([disabled])') ?? [])]
    if (!all.length) return
    all[(i + all.length) % all.length].focus()
  }
  const close = (refocus = true) => {
    setOpen(false)
    if (refocus) button.current?.focus()
  }

  useEffect(() => {
    if (!open) return
    const frame = requestAnimationFrame(() => {
      const b = button.current?.getBoundingClientRect()
      const w = menu.current?.offsetWidth ?? 0
      if (b) setSide(align === 'end' ? (b.right - w < 8 ? 'start' : 'end') : b.left + w > window.innerWidth - 8 ? 'end' : 'start')
      focusItem(0)
    })
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node
      if (!menu.current?.contains(t) && !button.current?.contains(t)) setOpen(false)
    }
    document.addEventListener('pointerdown', onDown)
    return () => {
      cancelAnimationFrame(frame)
      document.removeEventListener('pointerdown', onDown)
    }
  }, [open, align])

  const onMenuKey = (e: KeyboardEvent) => {
    const all = [...(menu.current?.querySelectorAll<HTMLButtonElement>('[role=menuitem]:not([disabled])') ?? [])]
    const i = all.indexOf(document.activeElement as HTMLButtonElement)
    if (e.key === 'ArrowDown') focusItem(i + 1)
    else if (e.key === 'ArrowUp') focusItem(i - 1)
    else if (e.key === 'Home') focusItem(0)
    else if (e.key === 'End') focusItem(all.length - 1)
    else if (e.key === 'Escape') close()
    else if (e.key === 'Tab') return close(false)
    else return
    e.preventDefault()
  }

  return (
    <div className={cn('relative inline-block', className)}>
      <button
        ref={button}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-label={trigger ? label : undefined}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' && !open) {
            e.preventDefault()
            setOpen(true)
          }
        }}
        className={buttonVariants({ variant, size })}
      >
        {trigger ?? label}
      </button>
      <AnimatePresence>
        {open && (
          <m.div
            ref={menu}
            id={id}
            role="menu"
            aria-label={label}
            onKeyDown={onMenuKey}
            variants={popIn}
            initial="hidden"
            animate="show"
            exit="hidden"
            className={cn(
              'absolute z-40 mt-1.5 min-w-44 max-w-[calc(100vw-2rem)] rounded-lg border border-line bg-surface p-1 shadow-card-hover',
              side === 'end' ? 'right-0 origin-top-right' : 'left-0 origin-top-left',
            )}
          >
            {items.map((it, i) => (
              <button
                key={i}
                type="button"
                role="menuitem"
                tabIndex={-1}
                disabled={it.disabled}
                onClick={() => {
                  close()
                  it.onSelect()
                }}
                className={cn(
                  'flex w-full cursor-pointer items-center gap-2 rounded-md px-3 py-2 text-left text-sm transition-colors duration-150 hover:bg-surface-2 focus-visible:bg-surface-2 focus-visible:outline-none disabled:cursor-default disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0',
                  it.destructive ? 'text-error-ink' : 'text-ink',
                )}
              >
                {it.icon}
                {it.label}
              </button>
            ))}
          </m.div>
        )}
      </AnimatePresence>
    </div>
  )
}
