import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, ConnectionError } from './client'
import { request, RETRY_DELAYS_MS } from './request'

const fetchMock = vi.fn<typeof fetch>()
const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })
const offline = () => Promise.reject(new TypeError('Failed to fetch'))
/** Headers arrive, then the connection drops half way through the body. */
const cutOff = () =>
  new Response(
    new ReadableStream({
      start(c) {
        c.enqueue(new TextEncoder().encode('[{"id":'))
        c.error(new TypeError('network error'))
      },
    }),
  )

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  fetchMock.mockReset()
})

describe('request', () => {
  it('tries a read again after a failed or cut-off connection', async () => {
    fetchMock.mockImplementationOnce(offline).mockResolvedValueOnce(cutOff()).mockResolvedValueOnce(ok([1]))
    const result = request('/api/hotels')
    await vi.runAllTimersAsync()
    expect(await result).toEqual([1])
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('gives up with a readable message, not "Failed to fetch"', async () => {
    fetchMock.mockImplementation(offline)
    const result = request('/api/hotels').catch((e: unknown) => e)
    await vi.runAllTimersAsync()
    const error = await result
    expect(error).toBeInstanceOf(ConnectionError)
    expect((error as Error).message).toMatch(/Check your internet connection/)
    expect(fetchMock).toHaveBeenCalledTimes(1 + RETRY_DELAYS_MS.length)
  })

  it('never repeats a write by itself, unless it is marked read-only', async () => {
    fetchMock.mockImplementation(offline)
    await expect(request('/api/x/chat', { method: 'POST', json: {} })).rejects.toBeInstanceOf(ConnectionError)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const question = request('/api/x/manager/chat', { method: 'POST', json: {}, readOnly: true }).catch(() => 'failed')
    await vi.runAllTimersAsync()
    expect(await question).toBe('failed')
    expect(fetchMock).toHaveBeenCalledTimes(1 + 3)
  })

  it('does not repeat a read the API answered with an error', async () => {
    fetchMock.mockResolvedValue(new Response('{"code":"hotel_not_found","message":"Hotel not found."}', { status: 404 }))
    const error = await request('/api/nope/public').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 404, code: 'hotel_not_found', message: 'Hotel not found.' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
