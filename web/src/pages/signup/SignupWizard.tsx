/**
 * Signup + setup wizard `/signup` (SPEC §11, AC-08: signup → working chat in < 10 minutes).
 * 1 account → 2 hotel basics + slug + time zone (creates hotel + manager, POST /api/signup) →
 * 3 check-in/checkout → 4 room types → 5 rooms → 6 extras (optional) → 7 cancellation cutoff →
 * 8 policy PDF + "Missing info" → 9 test chat → go live (link + QR code).
 * The step is in the URL (?step=) and the JWT in sessionStorage, so a refresh resumes.
 */
import { Check, ExternalLink, Plus } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, type AuthSession, type RoomType } from '@/api'
import { DocumentsPanel } from '@/components/forms/DocumentsPanel'
import { ExtraForm, RoomTypeForm } from '@/components/forms/inventory'
import { expandRoomNumbers, UNIT_LABEL } from '@/lib/inventory'
import { SettingsForm } from '@/components/forms/SettingsForm'
import { MockBanner } from '@/components/MockBanner'
import { ThemeToggle } from '@/components/ThemeToggle'
import { QrCode } from '@/components/QrCode'
import { guestUrl } from '@/lib/links'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, ErrorBox, Loading } from '@/components/ui/feedback'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { StickyHeader } from '@/components/ui/sticky-header'
import { Field, Input, Select, Switch } from '@/components/ui/form'
import { useAuth } from '@/lib/auth'
import { slugify } from '@/lib/slug'
import { formatInr } from '@/lib/money'
import { useAsync } from '@/lib/useAsync'
import { cn } from '@/lib/utils'
import { ChatPanel } from '@/pages/guest/ChatPanel'
import { saveRoomType } from '@/pages/manager/saveRoomType'

const STEPS = ['Account', 'Hotel', 'Times', 'Room types', 'Rooms', 'Extras', 'Cancellation', 'Policy PDF', 'Test chat', 'Live']

/** CSS entrance for each new step (index.css `hf-pop-in`, 250 ms; off with reduced motion; visible if it never runs). */
const ENTER = 'motion-safe:animate-[hf-pop-in_var(--dur-slow)_var(--ease-out)_both]'

const TIMEZONES = ['Asia/Kolkata', 'Asia/Dubai', 'Asia/Singapore', 'Asia/Kathmandu', 'Asia/Colombo', 'Europe/London', 'Europe/Berlin', 'America/New_York', 'UTC']

export function SignupWizard() {
  const [params, setParams] = useSearchParams()
  const { session, signIn, signOut } = useAuth()
  const requested = Number(params.get('step') ?? '1')
  const resume = !!session && requested < 3
  // Steps 3+ need the session from step 2; steps 1–2 can't be redone after signup.
  const step = session ? Math.min(Math.max(requested, 3), 10) : Math.min(requested, 2)
  const go = (n: number) => setParams({ step: String(n) })
  const [account, setAccount] = useState({ email: '', password: '' })

  return (
    <div className="min-h-dvh bg-bg">
      <MockBanner />
      <StickyHeader className="mx-auto flex max-w-4xl items-center justify-between gap-3 px-4 py-3">
        <Link to="/" className="font-display text-xl font-semibold">
          HotelFlow
        </Link>
        <div className="flex items-center gap-3">
          {session && (
            <Link to={`/${session.hotel_slug}/manager`} className="text-sm text-accent-ink hover:underline">
              Skip to portal
            </Link>
          )}
          <ThemeToggle />
        </div>
      </StickyHeader>
      <main className="mx-auto max-w-4xl px-4 pt-2 pb-16">
        <div className="mb-6">
          <div className="flex items-baseline justify-between gap-3 text-sm">
            <p className="font-medium">
              Step <span className="num">{step}</span> of <span className="num">{STEPS.length}</span>: {STEPS[step - 1]}
            </p>
            <p className="text-muted sm:hidden">{step < STEPS.length ? `Next: ${STEPS[step]}` : 'All done'}</p>
          </div>
          <div aria-hidden="true" className="mt-2 h-1.5 overflow-hidden rounded-full bg-surface-2">
            <div
              className="h-full rounded-full bg-primary transition-[width] duration-[250ms] ease-out"
              style={{ width: `${(step / STEPS.length) * 100}%` }}
            />
          </div>
          <ol className="sr-only mt-4 flex-wrap gap-1 text-xs sm:not-sr-only sm:flex" aria-label="Setup steps">
            {STEPS.map((s, i) => (
              <li
                key={s}
                aria-current={step === i + 1 ? 'step' : undefined}
                className={cn(
                  'flex items-center gap-1 rounded-full px-2.5 py-1 transition-colors duration-200',
                  step === i + 1 ? 'bg-primary text-on-primary' : step > i + 1 ? 'bg-primary-soft text-accent-ink' : 'bg-surface-2 text-muted',
                )}
              >
                {step > i + 1 ? <Check className="size-3" aria-label="done" /> : <span className="num">{i + 1}</span>} {s}
              </li>
            ))}
          </ol>
        </div>
        <div key={step} className={ENTER}>
        {!session && step === 1 && (
          <AccountStep
            value={account}
            onNext={(v) => {
              setAccount(v)
              go(2)
            }}
          />
        )}
        {!session && step === 2 && (
          <HotelStep
            account={account}
            onBack={() => go(1)}
            onDone={(s) => {
              signIn(s)
              go(3)
            }}
          />
        )}
        {resume && (
          <StepCard title={`You're signed in to ${session.hotel_slug}`} description="Continue its setup, or sign out to create another hotel.">
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => go(3)}>Continue setup</Button>
              <Button variant="outline" onClick={signOut}>
                Sign out and start a new hotel
              </Button>
            </div>
          </StepCard>
        )}
        {session && !resume && step >= 3 && <SetupSteps step={step} session={session} go={go} />}
        </div>
      </main>
    </div>
  )
}

function StepCard({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

function StepSkeleton() {
  return (
    <Card role="status" className="p-5">
      <span className="sr-only">Loading…</span>
      <Skeleton className="h-6 w-56" />
      <SkeletonText lines={2} className="mt-3 max-w-md" />
      <div className="mt-6 flex max-w-md flex-col gap-3">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-full" />
      </div>
    </Card>
  )
}

function Nav({ onBack, onNext, nextLabel = 'Next', disabled, busy }: { onBack?: () => void; onNext?: () => void; nextLabel?: string; disabled?: boolean; busy?: boolean }) {
  return (
    <div className="mt-6 flex items-center justify-between gap-3 border-t border-line pt-4">
      {onBack ? (
        <Button variant="ghost" onClick={onBack}>
          Back
        </Button>
      ) : (
        <span />
      )}
      {onNext ? (
        <Button onClick={onNext} disabled={disabled || busy}>
          {busy ? 'Please wait…' : nextLabel}
        </Button>
      ) : (
        <Button type="submit" disabled={disabled || busy}>
          {busy ? 'Please wait…' : nextLabel}
        </Button>
      )}
    </div>
  )
}

function AccountStep({ value, onNext }: { value: { email: string; password: string }; onNext: (v: { email: string; password: string }) => void }) {
  const [email, setEmail] = useState(value.email)
  const [password, setPassword] = useState(value.password)
  const [confirm, setConfirm] = useState(value.password)
  const [error, setError] = useState<string | null>(null)
  function submit(e: FormEvent) {
    e.preventDefault()
    if (password.length < 8) return setError('Use at least 8 characters for the password.')
    if (password !== confirm) return setError("The passwords don't match.")
    onNext({ email: email.trim(), password })
  }
  return (
    <StepCard title="Create your account" description="You'll use this email and password to sign in to your manager portal.">
      <form onSubmit={submit} className="flex max-w-md flex-col gap-3">
        <Field label="Email">
          <Input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Password" hint="At least 8 characters.">
          <Input type="password" autoComplete="new-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <Field label="Confirm password">
          <Input type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </Field>
        <ErrorBox error={error} />
        <Nav />
        <p className="text-sm text-muted">
          Already have a hotel? Sign in from your hotel's <code>/your-hotel/manager</code> page.
        </p>
      </form>
    </StepCard>
  )
}

function HotelStep({ account, onBack, onDone }: { account: { email: string; password: string }; onBack: () => void; onDone: (s: AuthSession) => void }) {
  const [name, setName] = useState('')
  const [slug, setSlug] = useState('')
  const [slugEdited, setSlugEdited] = useState(false)
  const [timezone, setTimezone] = useState('Asia/Kolkata')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onDone(await api.signup({ ...account, hotel_name: name.trim(), slug, timezone }))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }
  return (
    <StepCard title="Your hotel" description="The link is your guest chat page; share it anywhere guests find you.">
      <form onSubmit={submit} className="flex max-w-md flex-col gap-3">
        <Field label="Hotel name">
          <Input
            required
            maxLength={80}
            value={name}
            onChange={(e) => {
              setName(e.target.value)
              if (!slugEdited) setSlug(slugify(e.target.value))
            }}
          />
        </Field>
        <Field label="Link" hint={`${window.location.origin}/${slug || 'your-hotel'}`}>
          <Input
            required
            pattern="[a-z0-9]+(-[a-z0-9]+)*"
            minLength={3}
            maxLength={40}
            value={slug}
            onChange={(e) => {
              setSlugEdited(true)
              setSlug(e.target.value.toLowerCase())
            }}
          />
        </Field>
        <Field label="Time zone" hint="Bookings and times are shown in this time zone.">
          <Select value={timezone} onChange={(e) => setTimezone(e.target.value)}>
            {TIMEZONES.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </Select>
        </Field>
        <ErrorBox error={error} />
        <Nav onBack={onBack} nextLabel="Create hotel" busy={busy} />
      </form>
    </StepCard>
  )
}

function SetupSteps({ step, session, go }: { step: number; session: AuthSession; go: (n: number) => void }) {
  const slug = session.hotel_slug
  const token = session.access_token
  const settings = useAsync(() => api.getSettings(slug, token), [slug, token, step])
  const types = useAsync(() => api.listRoomTypes(slug, token), [slug, token, step])

  if (!settings.data) return settings.error ? <ErrorBox error={settings.error} /> : <StepSkeleton />
  const s = settings.data

  switch (step) {
    case 3:
      return (
        <StepCard title="Check-in and checkout" description="In hotel local time. The time between checkout and check-in is your cleaning window.">
          <SettingsForm initial={s} sections={['times']} submitLabel="Save and continue" onSubmit={async (v) => (await api.updateSettings(slug, token, v), go(4))} />
        </StepCard>
      )
    case 4:
      return <RoomTypesStep slug={slug} token={token} types={types.data} reload={types.reload} go={go} />
    case 5:
      return <RoomsStep slug={slug} token={token} types={types.data ?? []} go={go} />
    case 6:
      return <ExtrasStep slug={slug} token={token} go={go} />
    case 7:
      return (
        <StepCard title="Cancellation" description="Guests can cancel or change dates through the chat until this cutoff; after it, the agent hands off to you.">
          <SettingsForm initial={s} sections={['cutoff']} submitLabel="Save and continue" onSubmit={async (v) => (await api.updateSettings(slug, token, v), go(8))} />
          <Button variant="ghost" className="mt-4" onClick={() => go(6)}>
            Back
          </Button>
        </StepCard>
      )
    case 8:
      return (
        <StepCard title="Policy document" description="Upload your house rules / FAQ PDF. We check it for common guest questions; answer anything missing.">
          <DocumentsPanel slug={slug} token={token} timezone={s.timezone} />
          <Nav onBack={() => go(7)} onNext={() => go(9)} nextLabel="Continue to test chat" />
        </StepCard>
      )
    case 9:
      return <TestChatStep slug={slug} go={go} />
    default:
      return <LiveStep slug={slug} token={token} listed={s.listed} />
  }
}

function RoomTypesStep({ slug, token, types, reload, go }: { slug: string; token: string; types: RoomType[] | undefined; reload: () => void; go: (n: number) => void }) {
  const [adding, setAdding] = useState(false)
  const [formKey, setFormKey] = useState(0)
  return (
    <StepCard title="Room types" description="Name, capacity, nightly price and features. Add a photo now or later.">
      {!types && <Loading />}
      {types && types.length > 0 && (
        <ul className="mb-4 divide-y divide-line rounded-lg border border-line">
          {types.map((t) => (
            <li key={t.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 p-3 text-sm">
              <span>
                <span className="font-medium">{t.name}</span>, up to {t.capacity_adults} adults
                {t.capacity_children ? `, ${t.capacity_children} children` : ''}
              </span>
              <span className="num">{formatInr(t.nightly_price)} a night</span>
            </li>
          ))}
        </ul>
      )}
      {(adding || types?.length === 0) && (
        <div className="max-w-lg rounded-lg border border-line p-4">
          <RoomTypeForm
            key={formKey}
            submitLabel="Add room type"
            onCancel={types?.length ? () => setAdding(false) : undefined}
            onSubmit={async (v) => {
              await saveRoomType(slug, token, v)
              setAdding(false)
              setFormKey((k) => k + 1)
              reload()
            }}
          />
        </div>
      )}
      {!adding && !!types?.length && (
        <Button variant="outline" onClick={() => setAdding(true)}>
          <Plus /> Add another room type
        </Button>
      )}
      <Nav onBack={() => go(3)} onNext={() => go(5)} disabled={!types?.length} />
    </StepCard>
  )
}

function RoomsStep({ slug, token, types, go }: { slug: string; token: string; types: RoomType[]; go: (n: number) => void }) {
  const rooms = useAsync(() => api.listRooms(slug, token), [slug, token])
  const [type, setType] = useState('')
  const [numbers, setNumbers] = useState('')
  const [floor, setFloor] = useState('1')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const typeId = type || types[0]?.id

  async function add(e: FormEvent) {
    e.preventDefault()
    const list = expandRoomNumbers(numbers)
    if (!list?.length) return setError(new Error('Enter room numbers like "101-105, 201".'))
    setBusy(true)
    setError(null)
    try {
      for (const number of list) await api.createRoom(slug, token, { number, floor: Number(floor), room_type_id: typeId, status: 'ready' })
      setNumbers('')
      rooms.reload()
    } catch (err) {
      setError(err)
      rooms.reload()
    } finally {
      setBusy(false)
    }
  }

  return (
    <StepCard title="Rooms" description="Add the room numbers for each type. The agent books the lowest free number of the chosen type.">
      <form onSubmit={add} className="mb-4 grid max-w-2xl gap-3 sm:grid-cols-[1fr_1fr_6rem_auto] sm:items-end">
        <Field label="Room type">
          <Select value={typeId} onChange={(e) => setType(e.target.value)}>
            {types.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Room numbers">
          <Input required placeholder="101-105, 201" value={numbers} onChange={(e) => setNumbers(e.target.value)} />
        </Field>
        <Field label="Floor">
          <Input type="number" min={0} max={200} value={floor} onChange={(e) => setFloor(e.target.value)} />
        </Field>
        <Button type="submit" disabled={busy}>
          <Plus /> Add
        </Button>
      </form>
      <ErrorBox error={error ?? rooms.error} className="mb-3" />
      {rooms.data?.length === 0 && <Empty>No rooms yet.</Empty>}
      <div className="flex flex-col gap-2">
        {types.map((t) => {
          const list = rooms.data?.filter((r) => r.room_type_id === t.id) ?? []
          return list.length ? (
            <div key={t.id} className="text-sm">
              <span className="font-medium">{t.name}</span> ({list.length}):{' '}
              {list
                .map((r) => r.number)
                .sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))
                .join(', ')}
            </div>
          ) : null
        })}
      </div>
      <Nav onBack={() => go(4)} onNext={() => go(6)} disabled={!rooms.data?.length} />
    </StepCard>
  )
}

function ExtrasStep({ slug, token, go }: { slug: string; token: string; go: (n: number) => void }) {
  const extras = useAsync(() => api.listExtras(slug, token), [slug, token])
  const [formKey, setFormKey] = useState(0)
  const [toggleError, setToggleError] = useState<unknown>(null)
  return (
    <StepCard title="Extras (optional)" description="Things guests can add to a booking, like breakfast or an airport pickup. Prices here are the ones the agent quotes.">
      {extras.data && extras.data.length > 0 && (
        <ul className="mb-4 divide-y divide-line rounded-lg border border-line">
          {extras.data.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
              <span>
                <span className="font-medium">{e.name}</span>, <span className="num">{formatInr(e.price)}</span> {UNIT_LABEL[e.unit].toLowerCase()}
              </span>
              <span className="flex items-center gap-2">
                <Switch
                  checked={e.active}
                  label={`Offer ${e.name}`}
                  onChange={(active) =>
                    void api
                      .updateExtra(slug, token, e.id, { ...e, active })
                      .then(() => extras.reload())
                      .catch(setToggleError)
                  }
                />
              </span>
            </li>
          ))}
        </ul>
      )}
      <ErrorBox error={toggleError} className="mb-3" />
      <div className="max-w-lg rounded-lg border border-line p-4">
        <ExtraForm
          key={formKey}
          submitLabel="Add extra"
          onSubmit={async (v) => {
            await api.createExtra(slug, token, v)
            setFormKey((k) => k + 1)
            extras.reload()
          }}
        />
      </div>
      <Nav onBack={() => go(5)} onNext={() => go(7)} nextLabel={extras.data?.length ? 'Next' : 'Skip'} />
    </StepCard>
  )
}

function TestChatStep({ slug, go }: { slug: string; go: (n: number) => void }) {
  const hotel = useAsync(() => api.getHotelPublic(slug), [slug])
  return (
    <StepCard title="Test your receptionist" description="Try a booking or a question, as a guest would. Test chats appear in your Conversations tab.">
      {!hotel.data && <Loading />}
      <ErrorBox error={hotel.error} />
      {hotel.data && <ChatPanel hotel={hotel.data} persist={false} className="h-[28rem] rounded-lg border border-line" />}
      <Nav onBack={() => go(8)} onNext={() => go(10)} nextLabel="Go live" />
    </StepCard>
  )
}

function LiveStep({ slug, token, listed }: { slug: string; token: string; listed: boolean }) {
  const [isListed, setListed] = useState(listed)
  const [error, setError] = useState<unknown>(null)
  const url = guestUrl(slug)
  async function toggle(v: boolean) {
    setError(null)
    try {
      const s = await api.getSettings(slug, token)
      await api.updateSettings(slug, token, { name: s.name, checkin_time: s.checkin_time, checkout_time: s.checkout_time, cancel_cutoff_h: s.cancel_cutoff_h, max_advance_days: s.max_advance_days, listed: v })
      setListed(v)
    } catch (e) {
      setError(e)
    }
  }
  return (
    <StepCard title="You're live!" description="Guests can chat with your receptionist at this link right now.">
      <p className="mb-5 flex items-center gap-3 rounded-lg bg-success-soft px-4 py-3 text-sm font-medium text-success-ink">
        <span
          aria-hidden="true"
          className="inline-flex size-7 shrink-0 items-center justify-center rounded-full bg-success text-on-success motion-safe:animate-[hf-pop-in_var(--dur-slow)_var(--ease-out)_120ms_both]"
        >
          <Check className="size-4" strokeWidth={3} />
        </span>
        Setup complete.
      </p>
      <div className="flex flex-wrap items-center gap-6">
        <QrCode url={url} filename={`${slug}-qr.png`} />
        <div className="flex min-w-0 flex-col gap-3 text-sm">
          <code className="rounded bg-surface-2 px-2 py-1 text-base break-all">{url}</code>
          <div className="flex items-center gap-2">
            <Switch checked={isListed} onChange={(v) => void toggle(v)} label="List on the HotelFlow homepage" /> List on the HotelFlow homepage
          </div>
          <ErrorBox error={error} />
          <div className="flex flex-wrap gap-2">
            <a href={`/${slug}`} target="_blank" rel="noreferrer" className={buttonVariants({ variant: 'outline' })}>
              <ExternalLink /> Open guest page
            </a>
            <Link to={`/${slug}/manager`} className={buttonVariants()}>
              Go to manager portal
            </Link>
          </div>
        </div>
      </div>
    </StepCard>
  )
}
