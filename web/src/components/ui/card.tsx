import type { HTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

type Div = HTMLAttributes<HTMLDivElement>

export const Card = ({ className, ...p }: Div) => (
  <div className={cn('rounded-xl border border-line bg-surface shadow-card', className)} {...p} />
)
export const CardHeader = ({ className, ...p }: Div) => <div className={cn('flex flex-col gap-1 p-5 pb-2', className)} {...p} />
export const CardTitle = ({ className, ...p }: HTMLAttributes<HTMLHeadingElement>) => (
  <h3 className={cn('font-display text-lg font-semibold leading-tight', className)} {...p} />
)
export const CardDescription = ({ className, ...p }: HTMLAttributes<HTMLParagraphElement>) => (
  <p className={cn('text-sm text-muted', className)} {...p} />
)
export const CardContent = ({ className, ...p }: Div) => <div className={cn('p-5 pt-2', className)} {...p} />
