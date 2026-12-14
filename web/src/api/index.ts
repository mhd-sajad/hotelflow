/**
 * The single switch between mock data and the real API.
 *
 *   VITE_API_MODE=mock  (default)  in-browser demo data, no backend needed
 *   VITE_API_MODE=http             the FastAPI app (SPEC §8), via the Vite proxy on /api
 *
 * Pages import `api` from here and never import `http.ts` or `mock/` directly, so wiring the
 * real API on Day 5/6 changes no page.
 */
import type { HotelFlowApi } from './client'
import { httpApi } from './http'
import { mockApi } from './mock'

export const API_MODE: 'mock' | 'http' = import.meta.env.VITE_API_MODE === 'http' ? 'http' : 'mock'

export const api: HotelFlowApi = API_MODE === 'http' ? httpApi : mockApi

export { ApiError } from './client'
export type { HotelFlowApi } from './client'
export * from './types'

/** Mock mode only: drop the demo data so it is seeded again on the next call. */
export { resetDb as resetMockData } from './mock/db'
