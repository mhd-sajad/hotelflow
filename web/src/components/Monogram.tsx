import { initials } from '@/lib/initials'
import { cn } from '@/lib/utils'

/**
 * The hotel's monogram seal: the receptionist's avatar and the mark on the key card.
 * Spectral initials inside a double ring, like an embossed crest on hotel stationery.
 */
export function Monogram({ name, size = 'md', className }: { name: string; size?: 'sm' | 'md' | 'lg'; className?: string }) {
  const dims = { sm: 'size-8 text-[0.8rem]', md: 'size-10 text-base', lg: 'size-14 text-xl' }[size]
  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-full border-2 border-primary bg-surface font-display font-semibold tracking-wide text-ink shadow-[inset_0_0_0_2px_var(--surface),inset_0_0_0_3px_var(--primary)]',
        dims,
        className,
      )}
    >
      {initials(name)}
    </span>
  )
}
