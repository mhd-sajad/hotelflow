import type { HTMLAttributes, TdHTMLAttributes, ThHTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

/** `className` styles the scroll wrapper (e.g. `max-lg:hidden`); the table is always full width. */
export const Table = ({ className, ...p }: HTMLAttributes<HTMLTableElement>) => (
  <div className={cn('overflow-x-auto', className)}>
    <table className="w-full text-left text-sm" {...p} />
  </div>
)
export const Th = ({ className, ...p }: ThHTMLAttributes<HTMLTableCellElement>) => (
  <th className={cn('border-b border-line px-3 py-2 text-xs font-medium text-muted', className)} {...p} />
)
export const Td = ({ className, ...p }: TdHTMLAttributes<HTMLTableCellElement>) => (
  <td className={cn('border-b border-line px-3 py-2 align-top', className)} {...p} />
)
