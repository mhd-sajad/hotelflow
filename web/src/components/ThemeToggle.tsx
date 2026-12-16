import { Moon, Sun } from 'lucide-react'
import { useTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'

/** Header switch between light and dark (remembered; system setting until first use). */
export function ThemeToggle({ className }: { className?: string }) {
  const [theme, setTheme] = useTheme()
  const dark = theme === 'dark'
  return (
    <button
      type="button"
      onClick={() => setTheme(dark ? 'light' : 'dark')}
      aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
      title={dark ? 'Light theme' : 'Dark theme'}
      className={cn(
        'relative inline-flex size-9 cursor-pointer items-center justify-center rounded-full text-muted transition-colors duration-200 hover:bg-surface-2 hover:text-ink',
        className,
      )}
    >
      {/* Both icons stay mounted; the new one turns in, the old one turns out (CSS, 250 ms). */}
      <Sun
        aria-hidden="true"
        className={cn('absolute size-4.5 transition-[opacity,transform] duration-250 ease-out', dark ? 'rotate-0 opacity-100' : '-rotate-90 scale-75 opacity-0')}
      />
      <Moon
        aria-hidden="true"
        className={cn('absolute size-4.5 transition-[opacity,transform] duration-250 ease-out', dark ? 'rotate-90 scale-75 opacity-0' : 'rotate-0 opacity-100')}
      />
    </button>
  )
}
