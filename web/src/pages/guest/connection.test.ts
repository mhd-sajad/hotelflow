import { describe, expect, it } from 'vitest'
import { ApiError } from '@/api'
import { connectionAfterError, sendErrorText } from './connection'

describe('chat connection indicator (real state only)', () => {
  it('shows a problem only when the API was not reached', () => {
    expect(connectionAfterError(new TypeError('Failed to fetch'))).toBe('problem')
    expect(connectionAfterError(new ApiError(502, 'Request failed (502)'))).toBe('problem')
    expect(connectionAfterError(new ApiError(504, 'Request failed (504)'))).toBe('problem')
  })
  it('treats busy and rate-limit replies as a working connection', () => {
    const busy = new ApiError(503, 'Reception is very busy right now. Please try again in a minute.', 'not_available')
    expect(connectionAfterError(busy)).toBe('connected')
    expect(connectionAfterError(new ApiError(429, 'Too many requests. Please wait a minute.', 'rate_limited'))).toBe('connected')
    expect(connectionAfterError(new ApiError(503, 'Database not ready.', 'not_ready'))).toBe('connected')
  })
  it('words the failed-message note', () => {
    expect(sendErrorText(new TypeError('Failed to fetch'))).toBe('Not sent: connection problem.')
    expect(sendErrorText(new ApiError(429, 'x', 'rate_limited'))).toBe('Too many messages. Please wait a moment.')
    expect(sendErrorText(new ApiError(503, 'Reception is very busy right now.', 'not_available'))).toBe('Reception is very busy right now.')
  })
})
