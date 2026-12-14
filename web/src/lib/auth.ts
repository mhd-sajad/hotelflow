/** Manager session context (see AuthProvider.tsx). */
import { createContext, useContext } from 'react'
import type { AuthSession } from '@/api'

export interface AuthValue {
  session: AuthSession | null
  signIn: (s: AuthSession) => void
  signOut: () => void
}

export const AuthContext = createContext<AuthValue | null>(null)

export function useAuth(): AuthValue {
  const v = useContext(AuthContext)
  if (!v) throw new Error('useAuth outside AuthProvider')
  return v
}
