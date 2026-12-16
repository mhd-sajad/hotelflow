import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-react'
import { AnimatePresence } from 'motion/react'
import { m } from 'motion/react'
import { useSyncExternalStore } from 'react'
import { cn } from '@/lib/utils'
import { DURATION, EASE_OUT } from './motion-presets'
import { dismissToast, getToasts, subscribeToasts, type ToastTone } from './toast-store'

const icon: Record<ToastTone, typeof Info> = { success: CheckCircle2, error: AlertTriangle, info: Info }
const tone: Record<ToastTone, string> = {
  success: 'border-success/40 [&_svg.tone]:text-success-ink',
  error: 'border-error/40 [&_svg.tone]:text-error-ink',
  info: 'border-line [&_svg.tone]:text-accent-ink',
}

/**
 * Shows the toasts from `toast()`: bottom-centre on phones (above the safe area), bottom-right
 * on wide screens. One polite live region reads them out; each has a close button. Slides up
 * 200 ms; fade only with reduced motion (MotionConfig).
 */
export function Toaster() {
  const list = useSyncExternalStore(subscribeToasts, getToasts, getToasts)
  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed inset-x-0 bottom-0 z-50 flex flex-col items-center gap-2 p-4 pb-[max(1rem,env(safe-area-inset-bottom))] sm:items-end"
    >
      <AnimatePresence initial={false}>
        {list.map((t) => {
          const Icon = icon[t.tone]
          return (
            <m.div
              key={t.id}
              role={t.tone === 'error' ? 'alert' : 'status'}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8, transition: { duration: DURATION.fast } }}
              transition={{ duration: DURATION.base, ease: EASE_OUT }}
              className={cn('pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-lg border bg-surface p-3 text-sm text-ink shadow-card-hover', tone[t.tone])}
            >
              <Icon className="tone mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p className="font-semibold">{t.title}</p>
                {t.description && <p className="mt-0.5 text-muted">{t.description}</p>}
              </div>
              <button
                type="button"
                aria-label="Dismiss"
                onClick={() => dismissToast(t.id)}
                className="-m-1 inline-flex size-7 shrink-0 cursor-pointer items-center justify-center rounded-md text-muted transition-colors duration-150 hover:bg-surface-2 hover:text-ink"
              >
                <X className="size-4" />
              </button>
            </m.div>
          )
        })}
      </AnimatePresence>
    </div>
  )
}
