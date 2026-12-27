/**
 * One HTTP call to the API: JSON in and out, errors as `ApiError` (the API answered) or
 * `ConnectionError` (it didn't, or the answer was cut off).
 *
 * Calls that only read are tried again after a short pause when the connection fails, so a brief
 * network change doesn't leave an error on the page. Writes are never repeated by themselves.
 */
import { ApiError, ConnectionError } from './client'
import type { ApiErrorBody } from './types'

const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''
/** Pauses before the 2nd and 3rd try of a read. */
export const RETRY_DELAYS_MS = [500, 2000]

export interface RequestOptions extends RequestInit {
  token?: string
  json?: unknown
  /** The call changes nothing on the server. Default: true for GET. */
  readOnly?: boolean
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { token, json, readOnly = (options.method ?? 'GET') === 'GET', ...init } = options
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (json !== undefined) {
    headers.set('Content-Type', 'application/json')
    init.body = JSON.stringify(json)
  }
  const delays = readOnly ? RETRY_DELAYS_MS : []
  for (let attempt = 0; ; attempt++) {
    try {
      return await once<T>(`${BASE}${path}`, { ...init, headers })
    } catch (e) {
      if (!(e instanceof ConnectionError) || attempt >= delays.length) throw e
      await new Promise((resolve) => setTimeout(resolve, delays[attempt]))
    }
  }
}

async function once<T>(url: string, init: RequestInit): Promise<T> {
  let res: Response
  let text: string
  try {
    res = await fetch(url, init)
    text = await res.text() // rejects when the connection is cut off half way
  } catch (e) {
    throw new ConnectionError(e)
  }
  if (!res.ok) {
    let err: ApiErrorBody = {}
    try {
      err = JSON.parse(text) as ApiErrorBody
    } catch {
      // no JSON body
    }
    const message =
      err.message ?? (typeof err.detail === 'string' ? err.detail : `Request failed (${res.status})`)
    throw new ApiError(res.status, message, err.code)
  }
  if (res.status === 204) return undefined as T
  return JSON.parse(text) as T
}
