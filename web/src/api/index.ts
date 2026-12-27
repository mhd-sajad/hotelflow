/**
 * The single switch between mock data and the real API.
 *
 *   VITE_API_MODE=http  (default)  the FastAPI app (SPEC §8), via the Vite proxy on /api
 *   VITE_API_MODE=mock             in-browser demo data, no backend needed (UI review only)
 *
 * Pages import `api` from here and never import `http.ts` or `mock/` directly, so wiring the
 * real API on Day 5/6 changes no page.
 */
import type { HotelFlowApi } from './client'
import { httpApi } from './http'
import { mockApi } from './mock'

// Day 5: the real API is the default; mock mode stays for UI work without a backend.
export const API_MODE: 'mock' | 'http' = import.meta.env.VITE_API_MODE === 'mock' ? 'mock' : 'http'

export const api: HotelFlowApi = API_MODE === 'http' ? httpApi : mockApi

export { ApiError, ConnectionError } from './client'
export type { HotelFlowApi } from './client'
export * from './types'

/** Mock mode only: drop the demo data so it is seeded again on the next call. */
export { resetDb as resetMockData } from './mock/db'
