/**
 * Manager portal shell `/{hotel}/manager` (SPEC §11.1): sign-in, tab navigation, and one live
 * connection (WS /api/{hotel}/live) shared by every tab through `useLive`.
 */
import {
  BedDouble,
  Bell,
  Bot,
  Building2,
  CalendarCheck,
  FileText,
  LayoutDashboard,
  LayoutGrid,
  LogOut,
  MessagesSquare,
  Settings,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link, NavLink, Outlet, useParams } from 'react-router'
import { api, API_MODE, ApiError, type LiveEvent } from '@/api'
import { MockBanner } from '@/components/MockBanner'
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
  { to: 'agent', label: 'Manager agent', icon: Bot },
]

export function ManagerLayout() {
  const { hotel: slug = '' } = useParams()
  const { session, signOut } = useAuth()

  if (!session || session.hotel_slug !== slug) return <Login slug={slug} />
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
    })
    return off
  }, [slug, token])

  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 5000)
    return () => clearTimeout(t)
  }, [toast])

  const ctx = useMemo<ManagerCtx>(
    () => ({
      slug,
      token,
      timezone,
      onLive: (f) => {
        listeners.current.add(f)
        return () => listeners.current.delete(f)
      },
      handleError: (e) => {
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) signOut()
      },
    }),
    [slug, token, timezone, signOut],
  )

  return (
    <ManagerContext.Provider value={ctx}>
      <div className="flex min-h-dvh flex-col">
        <MockBanner />
        <div className="flex flex-1 flex-col md:flex-row">
          <nav className="border-b border-slate-200 bg-white md:w-56 md:shrink-0 md:border-r md:border-b-0" aria-label="Manager portal">
            <div className="flex items-center justify-between gap-2 px-4 py-3">
              <Link to="/" className="flex items-center gap-2 font-semibold">
                <Building2 className="size-5 text-brand-600" />
                <span className="truncate">{hotelName}</span>
              </Link>
              <Button variant="ghost" size="icon" className="md:hidden" aria-label="Sign out" onClick={signOut}>
                <LogOut />
              </Button>
            </div>
            <ul className="flex gap-1 overflow-x-auto px-2 pb-2 md:flex-col md:overflow-visible">
              {TABS.map((t) => (
                <li key={t.label}>
                  <NavLink
                    to={t.to}
                    end={t.end}
                    className={({ isActive }) =>
                      cn(
                        'flex items-center gap-2 whitespace-nowrap rounded-md px-3 py-2 text-sm',
                        isActive ? 'bg-brand-50 font-medium text-brand-900' : 'text-slate-600 hover:bg-slate-100',
                      )
                    }
                  >
                    <t.icon className="size-4" />
                    {t.label}
                    {t.label === 'Alerts' && !!openAlerts && (
                      <span className="ml-auto rounded-full bg-red-600 px-1.5 text-xs font-semibold text-white">{openAlerts}</span>
                    )}
                  </NavLink>
                </li>
              ))}
            </ul>
            <div className="hidden border-t border-slate-200 p-3 text-xs text-slate-500 md:block">
              <p className="truncate">{email}</p>
              <button type="button" className="mt-1 flex items-center gap-1 hover:text-slate-900" onClick={signOut}>
                <LogOut className="size-3.5" /> Sign out
              </button>
            </div>
          </nav>
          <main className="min-w-0 flex-1 p-4 md:p-6">
            <Outlet />
          </main>
        </div>
        {toast && (
          <div role="status" className="fixed right-4 bottom-4 z-50 rounded-lg bg-slate-900 px-4 py-3 text-sm text-white shadow-lg">
            {toast}
          </div>
        )}
      </div>
    </ManagerContext.Provider>
  )
}

function Login({ slug }: { slug: string }) {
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
            <CardTitle>Manager sign-in</CardTitle>
            <CardDescription>
              {slug} · {demo ? 'Demo account filled in (mock mode).' : 'Use the email and password from signup.'}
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
              <p className="text-center text-sm text-slate-500">
                New hotel? <Link to="/signup" className="text-brand-700 hover:underline">Create one</Link>
              </p>
            </form>
          </CardContent>
        </Card>
      </main>
    </div>
  )
}
