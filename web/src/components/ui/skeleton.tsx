import { cn } from '@/lib/utils'

/**
 * Grey placeholder in the shape of content that is loading. A soft shimmer runs only when
 * motion is allowed (`.hf-skeleton` in index.css). Hidden from screen readers: pair it with a
 * visible or `sr-only` "Loading…" text.
 */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn('hf-skeleton rounded-md bg-surface-2', className)} />
}

/** A few lines of text; the last one shorter. */
export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div aria-hidden="true" className={cn('flex flex-col gap-2', className)}>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cn('h-3.5', i === lines - 1 && lines > 1 ? 'w-2/3' : 'w-full')} />
      ))}
    </div>
  )
}
