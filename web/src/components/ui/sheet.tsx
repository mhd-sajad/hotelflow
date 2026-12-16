import { X } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { Button } from './button'
import { useReturnFocus } from './use-return-focus'

/**
 * Side panel on the native <dialog> element: slides in from the right on wide screens, a
 * full-width sheet on phones (< 640 px). Esc, the close button or a click on the backdrop
 * closes it, and focus goes back to the element that opened it (e.g. the room tag).
 * Styles: `.hf-sheet` in index.css (slide 250 ms; fade only with reduced motion).
 */
export function Sheet({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  className,
}: {
  open: boolean
  onClose: () => void
  title: string
  description?: ReactNode
  children: ReactNode
  /** Actions pinned to the bottom of the panel. */
  footer?: ReactNode
  className?: string
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useReturnFocus(open)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}
      aria-label={title}
      className={cn(
        'hf-sheet fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-full border-l border-line bg-surface p-0 text-ink shadow-xl backdrop:bg-backdrop/50 sm:max-w-md',
        className,
      )}
    >
      {open && (
        <div className="flex h-full flex-col pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]">
          <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
            <div className="min-w-0">
              <h2 className="text-xl font-semibold">{title}</h2>
              {description && <div className="mt-0.5 text-sm text-muted">{description}</div>}
            </div>
            <Button variant="ghost" size="icon" aria-label="Close" onClick={onClose} className="-mr-2 shrink-0">
              <X />
            </Button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
          {footer && <div className="flex flex-wrap gap-2 border-t border-line px-5 py-4">{footer}</div>}
        </div>
      )}
    </dialog>
  )
}
