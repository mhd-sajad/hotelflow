import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

/** shadcn/ui class helper: merge Tailwind classes, later ones win. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs))
}

/** Random id for `client_message_id` (SPEC §5.8). */
export function newId(): string {
  return crypto.randomUUID()
}
