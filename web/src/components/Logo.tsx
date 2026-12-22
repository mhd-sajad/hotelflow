import { Link } from 'react-router'
import { LOGO_BARS, LOGO_RADIUS } from '@/lib/logo'
import { cn } from '@/lib/utils'

/**
 * HotelFlow's own mark: a brass serif H on a deep-green rounded square, drawn as shapes (no font).
 * Decorative by default; pass `title` where it stands alone. Not to be confused with `Monogram`,
 * which is a hotel's initials.
 */
export function Logo({ title, className }: { title?: string; className?: string }) {
  return (
    <svg
      viewBox="0 0 64 64"
      className={cn('size-7 shrink-0', className)}
      {...(title ? { role: 'img', 'aria-label': title } : { 'aria-hidden': true })}
    >
      <rect width="64" height="64" rx={LOGO_RADIUS} className="fill-logo" />
      <g className="fill-brass">
        {LOGO_BARS.map((b) => (
          <rect key={`${b.x}-${b.y}-${b.width}`} {...b} />
        ))}
      </g>
    </svg>
  )
}

/** Logo + "HotelFlow", linked to the homepage: site header, signup, portal menu and footer. */
export function LogoLink({ size = 'md', className }: { size?: 'sm' | 'md'; className?: string }) {
  return (
    <Link
      to="/"
      className={cn(
        'inline-flex w-fit items-center rounded-md font-display font-semibold',
        size === 'sm' ? 'gap-2 text-base' : 'gap-2.5 text-xl',
        className,
      )}
    >
      <Logo className={size === 'sm' ? 'size-6' : 'size-8'} />
      HotelFlow
    </Link>
  )
}
