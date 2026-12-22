import { Logo } from '@/components/Logo'
import { DOCS_URL, FOOTER, REPO_URL } from '@/content/home'

const LINK = 'font-medium text-accent-ink underline underline-offset-4 hover:decoration-2'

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
          <p className="flex flex-wrap gap-x-5 gap-y-1.5 sm:justify-end">
            <a href={REPO_URL} target="_blank" rel="noreferrer" className={LINK}>
              {FOOTER.repo}
            </a>
            <a href={DOCS_URL} target="_blank" rel="noreferrer" className={LINK}>
              {FOOTER.docs}
            </a>
          </p>
          <p className="mt-1.5 text-muted">{FOOTER.builtBy}</p>
        </div>
      </div>
    </footer>
  )
}
