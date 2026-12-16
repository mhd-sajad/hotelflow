/**
 * Homepage `/` (SPEC §11): product intro, listed hotels, "Create your hotel".
 * The hero is the real guest chat of the first demo hotel (not persisted), so a visitor can try
 * the receptionist before signing up.
 *
 * Motion (hotelflow-ui skill, "Motion"): everything here is on the page at load, so it is never
 * hidden by default. The hero text and chat use CSS entrances (`motion-safe:animate-…`, keyframes
 * only have a `from`, so a skipped animation leaves the content visible). Lower sections use
 * `useReveal`: it hides a section only after JS has run, only when it is below the fold and motion
 * is allowed, and shows it when it scrolls in.
 */
import { BellRing, CalendarCheck, FileText, MessagesSquare } from 'lucide-react'
import { useEffect, useRef, useState, type CSSProperties, type ReactNode, type TransitionEvent } from 'react'
import { Link } from 'react-router'
import { api } from '@/api'
import { MockBanner } from '@/components/MockBanner'
import { Monogram } from '@/components/Monogram'
import { ThemeToggle } from '@/components/ThemeToggle'
import { buttonVariants } from '@/components/ui/button-variants'
import { cardInteractive } from '@/components/ui/card-variants'
import { ErrorBox } from '@/components/ui/feedback'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { StickyHeader } from '@/components/ui/sticky-header'
import { useAsync } from '@/lib/useAsync'
import { cn } from '@/lib/utils'
import { ChatPanel } from '@/pages/guest/ChatPanel'

const DEMO_SLUG = 'sunrise-inn'

/** CSS entrance for content on screen at load (index.css `hf-pop-in`, 250 ms; off with reduced motion). */
const ENTER = 'motion-safe:animate-[hf-pop-in_var(--dur-slow)_var(--ease-out)_both]'
const delay = (ms: number): CSSProperties => ({ animationDelay: `${ms}ms` })

/** Photo credit for the section photo (web/public/rooms/LICENSES.md). */
const PHOTO = {
  src: '/rooms/suite.jpg',
  title: 'Deluxe Suite Living Room',
  page: 'https://commons.wikimedia.org/wiki/File:Deluxe_Suite_Living_Room_(5547319695).jpg',
  author: 'Matt @ PEK',
  licence: 'CC BY-SA 2.0',
  licenceUrl: 'https://creativecommons.org/licenses/by-sa/2.0',
}

const FEATURES = [
  {
    icon: CalendarCheck,
    title: 'Books, changes and cancels rooms',
    text: 'Prices and free rooms come from your own room list. Every booking is read back with exact dates and the total, and saved only after the guest says yes.',
  },
  {
    icon: FileText,
    title: 'Answers from your policy document',
    text: 'Upload your house rules PDF. Answers name the section they come from, and anything the document does not cover goes to your team.',
  },
  {
    icon: BellRing,
    title: 'Calls your team when a person is needed',
    text: 'A guest who asks for a person, a request the desk cannot handle or a late cancellation becomes an alert in your manager portal.',
  },
]

type RevealState = 'shown' | 'waiting'

/**
 * Scroll reveal that fails open: the element renders visible; after mount, if it starts below
 * the fold and motion is allowed, it waits (faded) until it scrolls into view.
 */
function useReveal<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [state, setState] = useState<RevealState>('shown')
  const [waited, setWaited] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof IntersectionObserver === 'undefined') return
    if (!window.matchMedia('(prefers-reduced-motion: no-preference)').matches) return
    if (el.getBoundingClientRect().top < window.innerHeight * 0.9) return
    setState('waiting')
    setWaited(true)
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setState('shown')
          io.disconnect()
        }
      },
      { rootMargin: '0px 0px -10% 0px' },
    )
    io.observe(el)
    // Never leave content hidden if the observer does not fire (e.g. printing, odd browsers).
    const t = window.setTimeout(() => setState('shown'), 6000)
    return () => {
      io.disconnect()
      window.clearTimeout(t)
    }
  }, [])
  const waiting = state === 'waiting'
  /** Stagger delay for child `i`, only while the reveal plays (hovers stay instant). */
  const delayFor = (i: number, base = 80): CSSProperties | undefined =>
    waited && !waiting ? { transitionDelay: `${base + i * 60}ms` } : undefined
  return { ref, waiting, delayFor }
}

/** Drop a stagger delay once the reveal has played, so later hovers start at once. */
const clearDelay = (e: TransitionEvent<HTMLElement>) => {
  if (e.target === e.currentTarget) e.currentTarget.style.transitionDelay = ''
}

/** Classes for a revealed block: 250 ms fade + 12 px rise. */
const reveal = (waiting: boolean) =>
  cn('transition-[opacity,translate,scale,box-shadow,border-color] duration-[250ms] ease-out', waiting && 'translate-y-3 opacity-0')

export function Home() {
  const { data: hotels, error, loading } = useAsync(() => api.listHotels(), [])
  const demo = useAsync(() => api.getHotelPublic(DEMO_SLUG), [])
  return (
    <div className="min-h-dvh bg-bg">
      <MockBanner />
      <StickyHeader className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3">
        <Link to="/" className="font-display text-xl font-semibold">
          HotelFlow
        </Link>
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <Link to="/signup" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
            Create your hotel
          </Link>
        </div>
      </StickyHeader>

      <main className="mx-auto max-w-6xl px-4 pb-20">
        <section className="grid items-center gap-10 py-8 lg:grid-cols-[1fr_minmax(0,460px)] lg:gap-14 lg:py-16">
          <div className="min-w-0">
            <span aria-hidden="true" className={cn('mb-5 block h-0.5 w-12 rounded-full bg-brass', ENTER)} />
            <h1 className={cn('text-4xl leading-[1.08] font-semibold text-balance sm:text-5xl lg:text-6xl', ENTER)} style={delay(40)}>
              A front desk that never closes.
            </h1>
            <p className={cn('mt-5 max-w-xl text-lg text-muted text-pretty', ENTER)} style={delay(100)}>
              Your guests chat with a receptionist that books, changes and cancels rooms, answers from your own policy
              document, and calls your team when a person is needed. It reads every booking back and saves it only after
              the guest says yes.
            </p>
            <p className={cn('mt-3 max-w-xl text-muted', ENTER)} style={delay(140)}>
              Set up your hotel in under ten minutes. <span className="hidden lg:inline">Try the desk on the right first.</span>
              <span className="lg:hidden">Try the desk below first.</span>
            </p>
            <div className={cn('mt-7 flex flex-wrap items-center gap-3', ENTER)} style={delay(180)}>
              <Link to="/signup" className={buttonVariants({ size: 'lg' })}>
                Create your hotel
              </Link>
              <Link to={`/${DEMO_SLUG}`} className={buttonVariants({ variant: 'ghost', size: 'lg' })}>
                <MessagesSquare /> Open the full guest page
              </Link>
            </div>
          </div>

          <figure
            className={cn('min-w-0 overflow-hidden rounded-2xl border border-line bg-surface shadow-card', ENTER)}
            style={delay(120)}
            aria-label="Live demo of the guest chat"
          >
            {demo.data ? (
              <ChatPanel hotel={demo.data} persist={false} className="h-[480px]" />
            ) : demo.error ? (
              <ErrorBox error={demo.error} className="m-4" />
            ) : (
              <ChatSkeleton />
            )}
            <figcaption className="border-t border-line bg-surface-2 px-4 py-2 text-xs text-muted">
              Live demo with Sunrise Inn. Try “Book a room for this weekend”.
            </figcaption>
          </figure>
        </section>

        <HowItWorks />

        <Hotels hotels={hotels} loading={loading} error={error} />
      </main>
    </div>
  )
}

function ChatSkeleton() {
  return (
    <div className="flex h-[480px] flex-col gap-4 p-4" role="status">
      <span className="sr-only">Loading the demo chat…</span>
      <div className="flex items-center gap-3">
        <Skeleton className="size-10 rounded-full" />
        <SkeletonText lines={2} className="w-40" />
      </div>
      <Skeleton className="h-16 w-3/4 rounded-2xl" />
      <Skeleton className="ml-auto h-10 w-1/2 rounded-2xl" />
      <div className="flex-1" />
      <Skeleton className="h-11 w-full rounded-xl" />
    </div>
  )
}

function HowItWorks() {
  const { ref, waiting, delayFor } = useReveal<HTMLElement>()
  return (
    <section ref={ref} aria-labelledby="how-title" className="mt-10 grid items-center gap-8 border-t border-line pt-12 lg:mt-6 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:gap-14 lg:pt-16">
      <figure className="min-w-0">
        <div className="overflow-hidden rounded-2xl border border-line bg-surface-2 shadow-card">
          <img
            src={PHOTO.src}
            alt="A hotel suite living room with sofas and warm lamps"
            width={960}
            height={600}
            loading="lazy"
            className={cn(
              'aspect-[16/10] w-full object-cover transition-[opacity,scale] duration-[250ms] ease-out',
              waiting && 'scale-[1.04] opacity-0',
            )}
          />
        </div>
        <figcaption className="mt-2 text-xs text-muted">
          Photo:{' '}
          <a href={PHOTO.page} target="_blank" rel="noreferrer" className="underline decoration-line-strong underline-offset-2 hover:text-ink">
            {PHOTO.title}
          </a>{' '}
          by {PHOTO.author},{' '}
          <a href={PHOTO.licenceUrl} target="_blank" rel="noreferrer" className="underline decoration-line-strong underline-offset-2 hover:text-ink">
            {PHOTO.licence}
          </a>
          . Sample room photo; the demo hotels are fictional.
        </figcaption>
      </figure>

      <div className={cn('min-w-0', reveal(waiting))}>
        <h2 id="how-title" className="text-3xl font-semibold sm:text-4xl">
          What the desk does for you
        </h2>
        <ul className="mt-6 flex flex-col gap-6">
          {FEATURES.map((f, i) => (
            <Item key={f.title} icon={<f.icon className="size-5" />} title={f.title} waiting={waiting} style={delayFor(i)}>
              {f.text}
            </Item>
          ))}
        </ul>
      </div>
    </section>
  )
}

function Item({ icon, title, children, waiting, style }: { icon: ReactNode; title: string; children: ReactNode; waiting: boolean; style?: CSSProperties }) {
  return (
    <li className={cn('flex gap-4', reveal(waiting))} style={style} onTransitionEnd={clearDelay}>
      <span aria-hidden="true" className="mt-0.5 inline-flex size-10 shrink-0 items-center justify-center rounded-full bg-primary-soft text-accent-ink">
        {icon}
      </span>
      <div className="min-w-0">
        <h3 className="text-lg font-semibold leading-snug">{title}</h3>
        <p className="mt-1 text-muted text-pretty">{children}</p>
      </div>
    </li>
  )
}

type HotelsProps = { hotels: Awaited<ReturnType<typeof api.listHotels>> | undefined; loading: boolean; error: unknown }

function Hotels({ hotels, loading, error }: HotelsProps) {
  const { ref, waiting, delayFor } = useReveal<HTMLElement>()
  return (
    <section ref={ref} aria-labelledby="hotels-title" className="mt-16 border-t border-line pt-12 lg:mt-20 lg:pt-16">
      <div className={reveal(waiting)}>
        <h2 id="hotels-title" className="text-3xl font-semibold sm:text-4xl">
          Hotels at the desk
        </h2>
        <p className="mt-2 text-muted">Chat with reception as a guest, or open the hotel's manager portal.</p>
      </div>
      <ErrorBox error={error} className="mt-6" />
      {loading && (
        <div role="status" className="mt-6 grid gap-4 sm:grid-cols-2">
          <span className="sr-only">Loading hotels…</span>
          {[0, 1].map((i) => (
            <div key={i} className="rounded-xl border border-line bg-surface p-5 shadow-card">
              <div className="flex items-center gap-4">
                <Skeleton className="size-14 rounded-full" />
                <SkeletonText lines={2} className="flex-1" />
              </div>
              <Skeleton className="mt-6 h-9 w-48" />
            </div>
          ))}
        </div>
      )}
      {hotels && (
        <ul className="mt-6 grid gap-4 sm:grid-cols-2">
          {hotels.map((h, i) => (
            <li
              key={h.slug}
              className={cn('relative flex flex-col rounded-xl border border-line bg-surface p-5 shadow-card', cardInteractive, reveal(waiting))}
              style={delayFor(i, 120)}
              onTransitionEnd={clearDelay}
            >
              <div className="flex items-start gap-4">
                <Monogram name={h.name} size="lg" />
                <div className="min-w-0 flex-1">
                  <h3 className="text-xl font-semibold leading-tight">{h.name}</h3>
                  {h.city_or_type && <p className="mt-1 text-sm text-muted">{h.city_or_type}</p>}
                </div>
              </div>
              {h.tagline && <p className="mt-4 text-muted text-pretty">{h.tagline}</p>}
              <div className="mt-auto flex flex-wrap gap-2 pt-5">
                {/* The first link covers the whole card (after:inset-0); the portal link sits above it. */}
                <Link to={`/${h.slug}`} className={cn(buttonVariants({ size: 'sm' }), 'after:absolute after:inset-0 after:rounded-xl after:content-[""]')}>
                  Chat with reception
                </Link>
                <Link to={`/${h.slug}/manager`} className={cn(buttonVariants({ variant: 'ghost', size: 'sm' }), 'relative z-10')}>
                  Manager portal
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
