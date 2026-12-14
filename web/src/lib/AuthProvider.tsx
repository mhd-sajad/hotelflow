/**
 * Manager session (JWT) kept in sessionStorage, so it ends with the browser tab (CLAUDE.md
 * §5.8: JWT short-lived). The token, not the URL, decides the hotel on the server (SEC-01);
 * the portal only opens for the slug the token was issued for.
 */
import { useCallback, useMemo, useState, type ReactNode } from 'react'
import type { AuthSession } from '@/api'
import { AuthContext } from './auth'

const KEY = 'hotelflow-session'

function read(): AuthSession | null {
  try {
    const raw = sessionStorage.getItem(KEY)
    return raw ? (JSON.parse(raw) as AuthSession) : null
  } catch {
    return null
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(read)
  const signIn = useCallback((s: AuthSession) => {
    sessionStorage.setItem(KEY, JSON.stringify(s))
    setSession(s)
  }, [])
  const signOut = useCallback(() => {
    sessionStorage.removeItem(KEY)
    setSession(null)
  }, [])
  const value = useMemo(() => ({ session, signIn, signOut }), [session, signIn, signOut])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
