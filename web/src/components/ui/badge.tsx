import { cva, type VariantProps } from 'class-variance-authority'
import type { HTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

// Status badges always carry a word; colour only supports it.
const badgeVariants = cva('inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold', {
  variants: {
    tone: {
      neutral: 'border-line bg-surface-2 text-ink',
      green: 'border-transparent bg-success-soft text-success-ink',
      red: 'border-transparent bg-error-soft text-error-ink',
      amber: 'border-transparent bg-primary-soft text-accent-ink',
      blue: 'border-line-strong bg-surface text-ink',
      violet: 'border-line bg-surface text-muted',
    },
  },
  defaultVariants: { tone: 'neutral' },
})

export type BadgeTone = NonNullable<VariantProps<typeof badgeVariants>['tone']>

export function Badge({ className, tone, ...p }: HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...p} />
}
