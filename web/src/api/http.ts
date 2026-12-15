/**
 * `HotelFlowApi` over HTTP: the FastAPI routes of SPEC §8 (`hotelflow/api/`). Switch with
 * `VITE_API_MODE=http` (see `index.ts`); the Vite dev server proxies `/api` and `/media` to :8000.
 */
import { ApiError, type HotelFlowApi } from './client'
import type { ApiErrorBody, BookingFilter, LiveEvent } from './types'

const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''

async function request<T>(
  path: string,
  init: RequestInit & { token?: string; json?: unknown } = {},
): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.token) headers.set('Authorization', `Bearer ${init.token}`)
  let body = init.body
  if (init.json !== undefined) {
    headers.set('Content-Type', 'application/json')
    body = JSON.stringify(init.json)
  }
  const res = await fetch(`${BASE}${path}`, { ...init, headers, body })
  if (!res.ok) {
    let err: ApiErrorBody = {}
    try {
      err = (await res.json()) as ApiErrorBody
    } catch {
      // no JSON body
    }
    const message =
      err.message ?? (typeof err.detail === 'string' ? err.detail : `Request failed (${res.status})`)
    throw new ApiError(res.status, message, err.code)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const h = (slug: string) => `/api/${encodeURIComponent(slug)}`

function query(filter: BookingFilter): string {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(filter)) if (v) p.set(k, String(v))
  const s = p.toString()
  return s ? `?${s}` : ''
}

function upload(file: File): FormData {
  const form = new FormData()
  form.append('file', file)
  return form
}

export const httpApi: HotelFlowApi = {
  mode: 'http',

  listHotels: () => request('/api/hotels'),
  getHotelPublic: (slug) => request(`${h(slug)}/public`),
  sendChat: (slug, req) => request(`${h(slug)}/chat`, { method: 'POST', json: req }),
  endChat: (slug, id) =>
    request(`${h(slug)}/chat/${encodeURIComponent(id)}/end`, { method: 'POST' }),
  signup: (req) => request('/api/signup', { method: 'POST', json: req }),
  login: (req) => request('/api/login', { method: 'POST', json: req }),

  getDashboard: (slug, token) => request(`${h(slug)}/dashboard`, { token }),
  getSettings: (slug, token) => request(`${h(slug)}/settings`, { token }),
  updateSettings: (slug, token, body) =>
    request(`${h(slug)}/settings`, { method: 'PUT', token, json: body }),

  listRoomTypes: (slug, token) => request(`${h(slug)}/room-types`, { token }),
  createRoomType: (slug, token, body) =>
    request(`${h(slug)}/room-types`, { method: 'POST', token, json: body }),
  updateRoomType: (slug, token, id, body) =>
    request(`${h(slug)}/room-types/${id}`, { method: 'PUT', token, json: body }),
  uploadRoomTypeImage: (slug, token, id, file) =>
    request(`${h(slug)}/room-types/${id}/image`, { method: 'PUT', token, body: upload(file) }),

  listRooms: (slug, token) => request(`${h(slug)}/rooms`, { token }),
  createRoom: (slug, token, body) => request(`${h(slug)}/rooms`, { method: 'POST', token, json: body }),
  updateRoom: (slug, token, id, body) =>
    request(`${h(slug)}/rooms/${id}`, { method: 'PUT', token, json: body }),

  listExtras: (slug, token) => request(`${h(slug)}/extras`, { token }),
  createExtra: (slug, token, body) =>
    request(`${h(slug)}/extras`, { method: 'POST', token, json: body }),
  updateExtra: (slug, token, id, body) =>
    request(`${h(slug)}/extras/${id}`, { method: 'PUT', token, json: body }),

  getRoomGrid: (slug, token, date) =>
    request(`${h(slug)}/room-grid?date=${encodeURIComponent(date)}`, { token }),

  listBookings: (slug, token, filter) => request(`${h(slug)}/bookings${query(filter)}`, { token }),
  bookingAction: (slug, token, id, action) =>
    request(`${h(slug)}/bookings/${id}/${action}`, { method: 'POST', token }),

  listConversations: (slug, token) => request(`${h(slug)}/conversations`, { token }),
  getConversation: (slug, token, id) => request(`${h(slug)}/conversations/${id}`, { token }),

  listAlerts: (slug, token) => request(`${h(slug)}/alerts`, { token }),
  updateAlert: (slug, token, id, status) =>
    request(`${h(slug)}/alerts/${id}`, { method: 'PATCH', token, json: { status } }),

  listDocuments: (slug, token) => request(`${h(slug)}/documents`, { token }),
  uploadDocument: (slug, token, file) =>
    request(`${h(slug)}/documents`, { method: 'POST', token, body: upload(file) }),
  archiveDocument: (slug, token, id) =>
    request(`${h(slug)}/documents/${id}/archive`, { method: 'POST', token }),
  getCoverage: (slug, token) => request(`${h(slug)}/documents/coverage`, { token }),
  saveCoverageAnswers: (slug, token, answers) =>
    request(`${h(slug)}/documents/coverage`, { method: 'PUT', token, json: { answers } }),

  managerChat: (slug, token, message, history = []) =>
    request(`${h(slug)}/manager/chat`, {
      method: 'POST',
      token,
      json: { message, history: history.slice(-20) },
    }),

  getHousekeepingToday: (slug, token) => request(`${h(slug)}/housekeeping/today`, { token }),

  subscribeLive(slug, token, onEvent, onExpired) {
    // Browsers can't set headers on a WebSocket, so the JWT goes as a subprotocol value.
    const origin = BASE || window.location.origin
    const url = `${origin.replace(/^http/, 'ws')}${h(slug)}/live`
    let ws: WebSocket | null = null
    let closed = false
    let retry: ReturnType<typeof setTimeout> | undefined
    const connect = (delay: number) => {
      ws = new WebSocket(url, ['bearer', token])
      ws.onmessage = (m) => onEvent(JSON.parse(String(m.data)) as LiveEvent)
      ws.onclose = (e) => {
        if (e.code === 1008) {
          // login expired or refused: reconnecting with the same token can't work
          closed = true
          onExpired?.()
          return
        }
        if (!closed) retry = setTimeout(() => connect(Math.min(delay * 2, 30_000)), delay)
      }
    }
    connect(1000)
    return () => {
      closed = true
      clearTimeout(retry)
      ws?.close()
    }
  },
}
