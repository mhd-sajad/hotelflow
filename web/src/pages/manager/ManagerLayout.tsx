/**
 * Manager portal shell `/{hotel}/manager` (SPEC §11.1): sign-in, tab navigation, and one live
 * connection (WS /api/{hotel}/live) shared by every tab through `useLive`.
 */
import {
  BedDouble,
  Bell,
  CalendarCheck,
  FileText,
  LayoutDashboard,
  LayoutGrid,
  LogOut,
  MessageCircleQuestion,
  MessagesSquare,
  Settings,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link, Navigate, NavLink, Outlet, useParams } from 'react-router'
import { api, API_MODE, ApiError, type LiveEvent } from '@/api'
import { MockBanner } from '@/components/MockBanner'
import { Monogram } from '@/components/Monogram'
import { ThemeToggle } from '@/components/ThemeToggle'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ErrorBox } from '@/components/ui/feedback'
import { Field, Input } from '@/components/ui/form'
import { useAuth } from '@/lib/auth'
import { cn } from '@/lib/utils'
import { ManagerContext, type ManagerCtx } from './context'

const TABS = [
  { to: '', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: 'grid', label: 'Rooms', icon: LayoutGrid },
  { to: 'bookings', label: 'Bookings', icon: CalendarCheck },
  { to: 'conversations', label: 'Conversations', icon: MessagesSquare },
  { to: 'alerts', label: 'Alerts', icon: Bell },
  { to: 'rooms', label: 'Rooms & prices', icon: BedDouble },
  { to: 'documents', label: 'Documents', icon: FileText },
  { to: 'settings', label: 'Settings', icon: Settings },
  { to: 'agent', label: 'Ask about your hotel', icon: MessageCircleQuestion },
]

export function ManagerLayout() {
  const { hotel: slug = '' } = useParams()
  const { session, signOut } = useAuth()

  if (!session || session.hotel_slug !== slug) return <Login slug={slug} />
  // Housekeeping staff have their own read-only page; the API refuses them here anyway (403).
  if (session.role !== 'manager') return <Navigate to={`/${slug}/housekeeping`} replace />
  return <Portal slug={slug} token={session.access_token} email={session.email} signOut={signOut} />
}

function Portal({ slug, token, email, signOut }: { slug: string; token: string; email: string; signOut: () => void }) {
  const listeners = useRef(new Set<(e: LiveEvent) => void>())
  const [openAlerts, setOpenAlerts] = useState<number | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [hotelName, setHotelName] = useState(slug)
  const [timezone, setTimezone] = useState('Asia/Kolkata')

  useEffect(() => {
    api
      .getSettings(slug, token)
      .then((s) => {
        setHotelName(s.name)
        setTimezone(s.timezone)
      }).catch(() => undefined)
    const refreshAlerts = () =>
      api.listAlerts(slug, token).then((a) => setOpenAlerts(a.filter((x) => x.status === 'open').length)).catch(() => undefined)
    void refreshAlerts()
    const off = api.subscribeLive(slug, token, (e) => {
      for (const l of listeners.current) l(e)
      if (e.type === 'alert') {
        void refreshAlerts()
        if (e.alert.status === 'open') setToast(`New hand-off alert: ${e.alert.reason.replace(/_/g, ' ')}`)
      }
      if (e.type === 'booking' && e.booking.channel === 'chat' && e.booking.status === 'confirmed') {
        setToast(`New chat booking ${e.booking.reference}: room ${e.booking.room_number}`)
      }
    }, signOut) // the server closes the feed when the login expires: sign in again
    return off
  }, [slug, token, signOut])

  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 5000)
    return () => clearTimeout(t)
  }, [toast])

  const ctx = useMemo<ManagerCtx>(
    () => ({
      slug,
      token,
      hotelName,
      timezone,
      onLive: (f) => {
        listeners.current.add(f)
        return () => listeners.current.delete(f)
      },
      handleError: (e) => {
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) signOut()
      },
    }),
    [slug, token, hotelName, timezone, signOut],
  )

  return (
    <ManagerContext.Provider value={ctx}>
      <div className="flex min-h-dvh flex-col">
        <MockBanner />
        <div className="flex flex-1 flex-col md:flex-row">
          <nav className="border-b border-line bg-surface md:w-56 md:shrink-0 md:border-r md:border-b-0" aria-label="Manager portal">
            <div className="flex items-center justify-between gap-2 px-4 py-3">
              <Link to={`/${slug}`} className="flex min-w-0 items-center gap-2.5" title="Open the guest page">
                <Monogram name={hotelName} size="sm" />
                <span className="truncate font-display text-lg font-semibold">{hotelName}</span>
              </Link>
              <div className="flex items-center">
                <ThemeToggle />
                <Button variant="ghost" size="icon" className="md:hidden" aria-label="Sign out" onClick={signOut}>
                  <LogOut />
                </Button>
              </div>
            </div>
            <ul className="relative flex gap-1 overflow-x-auto px-2 pb-2 md:flex-col md:overflow-visible">
              {TABS.map((t) => (
                <li key={t.label}>
                  <NavLink
                    to={t.to}
                    end={t.end}
                    className={({ isActive }) =>
                      cn(
                        'flex items-center gap-2 whitespace-nowrap rounded-md px-3 py-2 text-sm',
                        isActive ? 'bg-primary-soft font-medium text-accent-ink' : 'text-muted hover:bg-surface-2',
                      )
                    }
                  >
                    <t.icon className="size-4" />
                    {t.label}
                    {t.label === 'Alerts' && !!openAlerts && (
                      <span className="num ml-auto rounded-full bg-error px-1.5 text-xs font-semibold text-on-error">
                        {openAlerts}
                        <span className="sr-only"> open</span>
                      </span>
                    )}
                  </NavLink>
                </li>
              ))}
            </ul>
            <div className="hidden border-t border-line p-3 text-xs text-muted md:block">
              <p className="truncate">{email}</p>
              <button type="button" className="mt-1 flex items-center gap-1 hover:text-ink" onClick={signOut}>
                <LogOut className="size-3.5" /> Sign out
              </button>
            </div>
          </nav>
          <main className="min-w-0 flex-1 p-4 md:p-6">
            <Outlet />
          </main>
        </div>
        {toast && (
          <div role="status" className="fixed right-4 bottom-4 z-50 rounded-lg bg-ink px-4 py-3 text-sm text-bg shadow-lg">
            {toast}
          </div>
        )}
      </div>
    </ManagerContext.Provider>
  )
}

/** Staff sign-in for the manager portal and the housekeeping page (same login, role from the JWT). */
export function Login({ slug, title = 'Manager sign-in' }: { slug: string; title?: string }) {
  const { signIn } = useAuth()
  const demo = API_MODE === 'mock' && (slug === 'sunrise-inn' || slug === 'lakeview-retreat')
  const [email, setEmail] = useState(demo ? `manager@${slug}.demo` : '')
  const [password, setPassword] = useState(demo ? 'demo-password' : '')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const s = await api.login({ email, password })
      if (s.hotel_slug !== slug) {
        setError(new Error('This account belongs to another hotel.'))
        return
      }
      signIn(s)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-dvh flex-col">
      <MockBanner />
      <main className="flex flex-1 items-center justify-center p-4">
        <Card className="w-full max-w-sm">
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle>{title}</CardTitle>
              <ThemeToggle />
            </div>
            <CardDescription>
              {demo ? `Demo account for ${slug} filled in (mock mode).` : `Use the email and password you chose when you signed up ${slug}.`}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={submit} className="flex flex-col gap-3">
              <Field label="Email">
                <Input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
              </Field>
              <Field label="Password">
                <Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
              </Field>
              <ErrorBox error={error} />
              <Button type="submit" disabled={busy}>
                {busy ? 'Signing in…' : 'Sign in'}
              </Button>
              <p className="text-center text-sm text-muted">
                New hotel? <Link to="/signup" className="text-accent-ink hover:underline">Create one</Link>
              </p>
            </form>
          </CardContent>
        </Card>
      </main>
    </div>
  )
}
