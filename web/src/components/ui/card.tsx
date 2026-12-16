import type { HTMLAttributes } from 'react'
import { cn } from '@/lib/utils'
import { cardInteractive } from './card-variants'

type Div = HTMLAttributes<HTMLDivElement>

/** `interactive`: the whole card is clickable (hover lift, see `cardInteractive`). */
export const Card = ({ className, interactive, ...p }: Div & { interactive?: boolean }) => (
  <div className={cn('rounded-xl border border-line bg-surface shadow-card', interactive && cardInteractive, className)} {...p} />
)
export const CardHeader = ({ className, ...p }: Div) => <div className={cn('flex flex-col gap-1 p-5 pb-2', className)} {...p} />
export const CardTitle = ({ className, ...p }: HTMLAttributes<HTMLHeadingElement>) => (
  <h3 className={cn('font-display text-lg font-semibold leading-tight', className)} {...p} />
)
export const CardDescription = ({ className, ...p }: HTMLAttributes<HTMLParagraphElement>) => (
  <p className={cn('text-sm text-muted', className)} {...p} />
)
export const CardContent = ({ className, ...p }: Div) => <div className={cn('p-5 pt-2', className)} {...p} />
