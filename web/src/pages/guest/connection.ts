/**
 * The chat's connection indicator, from real app state only (owner brief, 16 Dec 2026).
 *
 * - "Connected" once the hotel has loaded (the page got it from the API) or a reply came back.
 * - "Connection problem" only when the API could not be reached: `fetch` itself failed, or a
 *   proxy in front of the API answered 502/504 without our JSON error body.
 * - Any answer from the API itself, including "busy" (503 `not_available`) and rate limits
 *   (429), proves the connection works: it is shown as an error on the message, not here.
 *
 * Never "Online" by default: before the first real answer there is no indicator to show.
 */
import { ApiError } from '@/api'

export type ConnectionState = 'connected' | 'problem'

/** The state after a failed `sendChat`. */
export function connectionAfterError(e: unknown): ConnectionState {
  if (e instanceof ApiError) {
    // Our API always sends a `code`; a bare 502/504 comes from the dev proxy or a gateway.
    return !e.code && (e.status === 502 || e.status === 504) ? 'problem' : 'connected'
  }
  return 'problem'
}

/** Text shown under a guest message that wasn't answered. */
export function sendErrorText(e: unknown): string {
  if (connectionAfterError(e) === 'problem') return 'Not sent: connection problem.'
  if (e instanceof ApiError && e.status === 429) return 'Too many messages. Please wait a moment.'
  if (e instanceof ApiError) return e.message
  return 'Not sent.'
}
