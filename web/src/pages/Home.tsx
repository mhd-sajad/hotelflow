/**
 * Homepage `/` (SPEC §11): product intro, listed hotels, "Create your hotel".
 * The hero is the real guest chat of the first demo hotel (not persisted), so a visitor can try
 * the receptionist before signing up.
 */
import { ArrowRight } from 'lucide-react'
import { Link } from 'react-router'
import { api } from '@/api'
import { MockBanner } from '@/components/MockBanner'
import { Monogram } from '@/components/Monogram'
import { ThemeToggle } from '@/components/ThemeToggle'
import { buttonVariants } from '@/components/ui/button-variants'
import { ErrorBox, Loading } from '@/components/ui/feedback'
import { useAsync } from '@/lib/useAsync'
import { ChatPanel } from '@/pages/guest/ChatPanel'

const DEMO_SLUG = 'sunrise-inn'

export function Home() {
  const { data: hotels, error, loading } = useAsync(() => api.listHotels(), [])
  const demo = useAsync(() => api.getHotelPublic(DEMO_SLUG), [])
  return (
    <div className="min-h-dvh bg-bg">
      <MockBanner />
      <header className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-4">
        <Link to="/" className="font-display text-xl font-semibold">
          HotelFlow
        </Link>
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <Link to="/signup" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
            Create your hotel
          </Link>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 pb-16">
        <section className="grid items-center gap-10 py-8 lg:grid-cols-[1fr_minmax(0,460px)] lg:py-14">
          <div>
            <h1 className="text-4xl leading-tight font-semibold sm:text-5xl">A front desk that never closes.</h1>
            <p className="mt-4 max-w-xl text-lg text-muted">
              Your guests chat with a receptionist that books, changes and cancels rooms, answers from your own policy
              document, and calls your team when a person is needed. It reads every booking back and saves it only
              after the guest says yes.
            </p>
            <p className="mt-3 max-w-xl text-muted">Set up your hotel in under ten minutes. Try the desk on the right first.</p>
            <div className="mt-6 flex flex-wrap items-center gap-3">
              <Link to="/signup" className={buttonVariants({ size: 'lg' })}>
                Create your hotel <ArrowRight />
              </Link>
              <Link to={`/${DEMO_SLUG}`} className={buttonVariants({ variant: 'ghost', size: 'lg' })}>
                Open the full guest page
              </Link>
            </div>
          </div>

          <figure className="overflow-hidden rounded-2xl border border-line bg-surface shadow-card" aria-label="Live demo of the guest chat">
            {demo.data ? (
              <ChatPanel hotel={demo.data} persist={false} className="h-[480px]" />
            ) : demo.error ? (
              <ErrorBox error={demo.error} className="m-4" />
            ) : (
              <div className="flex h-[480px] items-center justify-center">
                <Loading />
              </div>
            )}
            <figcaption className="border-t border-line bg-surface-2 px-4 py-2 text-xs text-muted">
              Live demo with Sunrise Inn. Try “Book a room for this weekend”.
            </figcaption>
          </figure>
        </section>

        <section className="mt-6">
          <h2 className="mb-3 text-2xl font-semibold">Hotels at the desk</h2>
          {loading && <Loading />}
          <ErrorBox error={error} />
          <ul className="divide-y divide-line border-y border-line">
            {hotels?.map((h) => (
              <li key={h.slug} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-4">
                <Monogram name={h.name} />
                <div className="min-w-0 flex-1">
                  <p className="font-display text-lg font-semibold leading-tight">{h.name}</p>
                  {(h.tagline || h.city_or_type) && (
                    <p className="text-sm text-muted">
                      {h.tagline} {h.city_or_type && <span className="whitespace-nowrap">({h.city_or_type})</span>}
                    </p>
                  )}
                </div>
                <div className="flex gap-2">
                  <Link to={`/${h.slug}`} className={buttonVariants({ size: 'sm' })}>
                    Chat with reception
                  </Link>
                  <Link to={`/${h.slug}/manager`} className={buttonVariants({ variant: 'ghost', size: 'sm' })}>
                    Manager portal
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </main>
    </div>
  )
}
