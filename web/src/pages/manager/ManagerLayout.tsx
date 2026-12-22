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
  Menu,
  MessagesSquare,
  Settings,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link, Navigate, NavLink, Outlet, useParams } from 'react-router'
import { api, API_MODE, ApiError, type LiveEvent } from '@/api'
import { LogoLink } from '@/components/Logo'
import { MockBanner } from '@/components/MockBanner'
import { Monogram } from '@/components/Monogram'
import { ThemeToggle } from '@/components/ThemeToggle'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ErrorBox } from '@/components/ui/feedback'
import { Sheet } from '@/components/ui/sheet'
import { StickyHeader } from '@/components/ui/sticky-header'
import { toast } from '@/components/ui/toast-store'
import { Field, Input } from '@/components/ui/form'
import { useAuth } from '@/lib/auth'
import { ALERT_LEVEL_TEXT, alertLevel, reasonText } from '@/lib/labels'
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
  const [menuOpen, setMenuOpen] = useState(false)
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
        if (e.alert.status === 'open') {
          const level = alertLevel(e.alert.reason)
          toast({
            title: 'New hand-off alert',
            description: `${ALERT_LEVEL_TEXT[level]}: ${reasonText(e.alert.reason)}`,
            tone: level === 'urgent' ? 'error' : 'info',
          })
        }
      }
      if (e.type === 'booking' && e.booking.channel === 'chat' && e.booking.status === 'confirmed') {
        toast({ title: 'New chat booking', description: `${e.booking.reference}, room ${e.booking.room_number}`, tone: 'success' })
      }
    // signOut: the server closes the feed when the login expires, so sign in again.
    // Last argument: reconnected after a drop or a long-hidden tab, so every tab reloads.
    }, signOut, () => {
      void refreshAlerts()
      for (const l of listeners.current) l({ type: 'resync' })
    })
    return off
  }, [slug, token, signOut])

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

  const brand = (
    <Link to={`/${slug}`} className="flex min-w-0 items-center gap-2.5 rounded-md" title="Open the guest page">
      <Monogram name={hotelName} size="sm" />
      <span className="truncate font-display text-lg font-semibold">{hotelName}</span>
    </Link>
  )

  return (
    <ManagerContext.Provider value={ctx}>
      <div className="flex min-h-dvh flex-col">
        <MockBanner />
        <div className="flex flex-1">
          {/* Wide screens: a fixed sidebar. */}
          <aside className="hidden w-60 shrink-0 border-r border-line bg-surface lg:block">
            <div className="sticky top-0 flex h-dvh flex-col">
            <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-2">
              <LogoLink size="sm" />
              <ThemeToggle />
            </div>
            <div className="px-4 py-3">{brand}</div>
            <nav aria-label="Manager portal" className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
              <NavItems openAlerts={openAlerts} />
            </nav>
            <div className="border-t border-line p-3 text-xs text-muted">
              <p className="truncate">{email}</p>
              <button type="button" className="mt-1 flex cursor-pointer items-center gap-1 rounded transition-colors duration-200 hover:text-ink" onClick={signOut}>
                <LogOut className="size-3.5" /> Sign out
              </button>
            </div>
            </div>
          </aside>
          <div className="flex min-w-0 flex-1 flex-col">
            {/* Phones and tablets (< 1024 px): a sticky top bar with a menu button that opens a side panel. */}
            <div className="contents lg:hidden">
              <StickyHeader className="flex items-center gap-1 px-3 py-2">
                <div className="min-w-0 flex-1">{brand}</div>
                {!!openAlerts && (
                  <Link
                    to="alerts"
                    className="num inline-flex h-9 items-center gap-1 rounded-full px-2 text-sm font-semibold text-error-ink transition-colors duration-200 hover:bg-error-soft"
                    aria-label={`Alerts, ${openAlerts} open`}
                  >
                    <Bell className="size-4" aria-hidden="true" /> {openAlerts}
                  </Link>
                )}
                <ThemeToggle />
                <Button variant="ghost" size="icon" aria-label="Open menu" aria-expanded={menuOpen} onClick={() => setMenuOpen(true)}>
                  <Menu />
                </Button>
              </StickyHeader>
            </div>
            <main className="min-w-0 flex-1 p-4 sm:p-6 lg:p-8">
              <Outlet />
            </main>
          </div>
        </div>
        <Sheet
          open={menuOpen}
          onClose={() => setMenuOpen(false)}
          title="Menu"
          description={<span className="block truncate">{email}</span>}
          footer={
            <Button variant="outline" className="w-full" onClick={signOut}>
              <LogOut /> Sign out
            </Button>
          }
        >
          <nav aria-label="Manager portal" className="-mx-2">
            <NavItems openAlerts={openAlerts} onNavigate={() => setMenuOpen(false)} large />
          </nav>
          <LogoLink size="sm" className="mt-6 px-1" />
        </Sheet>
      </div>
    </ManagerContext.Provider>
  )
}

/** The portal's menu: the selected page is solid primary; colours ease over 200 ms. */
function NavItems({ openAlerts, onNavigate, large }: { openAlerts: number | null; onNavigate?: () => void; large?: boolean }) {
  return (
    <ul className="relative flex flex-col gap-0.5">
      {TABS.map((t) => (
        <li key={t.label}>
          <NavLink
            to={t.to}
            end={t.end}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                'group flex items-center gap-2.5 rounded-md px-3 text-sm transition-colors duration-200 ease-out',
                large ? 'py-3 text-base' : 'py-2',
                isActive ? 'bg-primary font-medium text-on-primary' : 'text-muted hover:bg-surface-2 hover:text-ink',
              )
            }
          >
            {({ isActive }) => (
              <>
                <t.icon className="size-4 shrink-0" aria-hidden="true" />
                <span className="min-w-0 flex-1 truncate">{t.label}</span>
                {t.label === 'Alerts' && !!openAlerts && (
                  <span
                    className={cn(
                      'num rounded-full px-1.5 text-xs font-semibold transition-colors duration-200',
                      isActive ? 'bg-on-primary text-primary' : 'bg-error text-on-error',
                    )}
                  >
                    {openAlerts}
                    <span className="sr-only"> open</span>
                  </span>
                )}
              </>
            )}
          </NavLink>
        </li>
      ))}
    </ul>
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
