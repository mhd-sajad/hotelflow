/**
 * The one-click changes of the manager portal, run against the mock API, which refuses unknown
 * fields like the real one: "Mark out of service" / "Mark ready" on the Rooms grid (AC-13) and
 * the on/off switch of an extra (BR-70).
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mockApi, setMockLatency } from '@/api/mock'
import { resetDb } from '@/api/mock/db'
import { hotelToday } from '@/lib/dates'
import { setExtraActive, setRoomStatus } from './toggles'

vi.mock('@/api', async () => ({ api: (await import('@/api/mock')).mockApi }))

setMockLatency(0)
const SLUG = 'sunrise-inn'
let token = ''

beforeEach(async () => {
  resetDb()
  token = (await mockApi.login({ email: `manager@${SLUG}.demo`, password: 'demo-password' })).access_token
})

describe('Rooms grid status toggle', () => {
  it('takes a free room out of service and back, changing nothing else', async () => {
    const today = hotelToday('Asia/Kolkata')
    const tile = async (id: string) => (await mockApi.getRoomGrid(SLUG, token, today)).rooms.find((r) => r.room_id === id)!
    const free = (await mockApi.getRoomGrid(SLUG, token, today)).rooms.find((r) => r.state === 'free')!
    const before = (await mockApi.listRooms(SLUG, token)).find((r) => r.id === free.room_id)!

    expect(await setRoomStatus(SLUG, token, free.room_id, 'out_of_service')).toEqual({ ...before, status: 'out_of_service' })
    expect((await tile(free.room_id)).state).toBe('out_of_service')

    expect(await setRoomStatus(SLUG, token, free.room_id, 'ready')).toEqual(before)
    expect((await tile(free.room_id)).state).toBe('free')
  })
})

describe('extra on/off switch', () => {
  it('turns an extra off and on, changing nothing else', async () => {
    const extra = (await mockApi.listExtras(SLUG, token))[0]
    expect(await setExtraActive(SLUG, token, extra, !extra.active)).toEqual({ ...extra, active: !extra.active })
    expect(await setExtraActive(SLUG, token, extra, extra.active)).toEqual(extra)
  })
})
