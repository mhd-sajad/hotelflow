import { Logo } from '@/components/Logo'
import { FOOTER, REPO_URL } from '@/content/home'

export function SiteFooter() {
  return (
    <footer className="border-t border-line bg-surface pb-[env(safe-area-inset-bottom)]">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-10 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <Logo className="size-11" />
          <div>
            <p className="font-display text-xl leading-tight font-semibold">HotelFlow</p>
            <p className="text-sm text-muted">{FOOTER.tagline}</p>
          </div>
        </div>
        <div className="text-sm sm:text-right">
          <a href={REPO_URL} target="_blank" rel="noreferrer" className="font-medium text-accent-ink underline underline-offset-4 hover:decoration-2">
            {FOOTER.repo}
          </a>
          <p className="mt-1.5 text-muted">{FOOTER.builtBy}</p>
        </div>
      </div>
    </footer>
  )
}
