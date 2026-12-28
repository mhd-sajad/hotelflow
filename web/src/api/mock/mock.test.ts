/**
 * The mock API behaves like the real one where the UI depends on it: confirm-before-write
 * (BR-20), one booking per "yes" and per client_message_id (AC-15 shape), room + extras total
 * (BR-73), the BR-22 wording, tenant isolation of tokens (SEC-01) and a booking turning its
 * room red on the grid (AC-13 shape). The backend tests prove the real rules.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { ApiError } from '../client'
import { addDays, hotelToday } from '@/lib/dates'
import { fromPaise, toPaise } from '@/lib/money'
import { resetDb } from './db'
import { extractDates } from './guestAgent'
import { mockApi, setMockLatency } from './index'
import { quoteStay } from './pricing'

setMockLatency(0)
const SLUG = 'sunrise-inn'

async function token(slug = SLUG) {
  return (await mockApi.login({ email: `manager@${slug}.demo`, password: 'demo-password' })).access_token
}

async function chat(messages: string[], conversation_id: string | null = null) {
  const replies = []
  for (const m of messages) {
    const r = await mockApi.sendChat(SLUG, { conversation_id, client_message_id: crypto.randomUUID(), message: m })
    conversation_id = r.conversation_id
    replies.push(r)
  }
  return replies
}

// 60 days ahead: past the seeded bookings (45 days), inside max_advance_days (90).
const DAY = addDays(hotelToday('Asia/Kolkata'), 60)
const BOOK = `Book a Deluxe room on ${DAY} for 2 nights, 2 adults with breakfast, my name is Asha Rao, 98450 12345`

beforeEach(() => resetDb())

describe('pricing (BR-13, BR-70, BR-73)', () => {
  it('adds each extra by its unit to the room price', () => {
    const rt = { id: 'x', name: 'Deluxe', capacity_adults: 2, capacity_children: 1, description: '', nightly_price: '3500.00', image_url: null }
    const extras = [
      { id: 'e1', key: 'breakfast', name: 'Breakfast', description: '', price: '450.00', unit: 'per_guest_per_night' as const, active: true },
      { id: 'e2', key: 'extra_bed', name: 'Extra bed', description: '', price: '1200.00', unit: 'per_night' as const, active: true },
      { id: 'e3', key: 'airport_pickup', name: 'Pickup', description: '', price: '1500.00', unit: 'per_stay' as const, active: true },
    ]
    const q = quoteStay(rt, extras, '2026-12-19', '2026-12-21', 2, 0, ['breakfast', 'extra_bed', 'airport_pickup'])
    expect(q.room_total).toBe('7000.00')
    expect(q.extras.map((e) => [e.key, e.quantity, e.total_price])).toEqual([
      ['breakfast', 4, '1800.00'],
      ['extra_bed', 2, '2400.00'],
      ['airport_pickup', 1, '1500.00'],
    ])
    expect(q.extras_total).toBe('5700.00')
    expect(q.price_total).toBe('12700.00')
    expect(() => quoteStay(rt, extras, '2026-12-19', '2026-12-21', 2, 0, ['spa'])).toThrow('unknown_extra')
  })
})

describe('mock guest agent', () => {
  it('reads "this weekend" back as exact dates (BR-51)', () => {
    const today = '2026-12-14' // Monday
    expect(extractDates('this weekend', today)).toEqual({ check_in: '2026-12-19', check_out: '2026-12-21' })
    expect(extractDates('tomorrow for 3 nights', today)).toEqual({ check_in: '2026-12-15', check_out: '2026-12-18' })
  })

  it('saves nothing before yes, then exactly one booking with room + extras total', async () => {
    const t = await token()
    const before = (await mockApi.listBookings(SLUG, t, {})).length
    const [readBack] = await chat([BOOK])
    expect(readBack.pending_action?.type).toBe('create')
    expect(readBack.quick_replies).toContain('Yes')
    expect((await mockApi.listBookings(SLUG, t, {})).length).toBe(before)

    const q = readBack.pending_action!.quote!
    expect(readBack.pending_action!.check_in).toBe(DAY)
    expect(q.nights).toBe(2)
    expect(q.extras.map((e) => [e.key, e.quantity])).toEqual([['breakfast', 4]])
    const sum = toPaise(q.room_total) + q.extras.reduce((a, e) => a + toPaise(e.total_price), 0)
    expect(q.price_total).toBe(fromPaise(sum))

    const yes = { conversation_id: readBack.conversation_id, client_message_id: 'yes-1', message: 'yes' }
    const first = await mockApi.sendChat(SLUG, yes)
    const repeat = await mockApi.sendChat(SLUG, yes) // same client_message_id
    const again = await mockApi.sendChat(SLUG, { ...yes, client_message_id: 'yes-2' }) // a second "yes"
    expect(first.booking?.reference).toMatch(/^HF-\d{6}$/)
    expect(repeat).toEqual(first)
    expect(again.booking).toBeNull()
    expect(first.booking?.price_total).toBe(q.price_total)
    expect(first.booking?.extras).toEqual(q.extras)
    expect(first.booking?.room_total).toBe(q.room_total)
    expect((await mockApi.listBookings(SLUG, t, {})).length).toBe(before + 1)

    // The booked room is red on the grid for those nights (AC-13 shape).
    const grid = await mockApi.getRoomGrid(SLUG, t, DAY)
    const booked = (await mockApi.listBookings(SLUG, t, { q: first.booking!.reference }))[0]
    expect(grid.rooms.find((r) => r.room_id === booked.room_id)?.state).toBe('booked')
    expect(booked.phone_masked).toBe('••••••••2345')
  })

  it('"no" discards the pending action', async () => {
    const t = await token()
    const before = (await mockApi.listBookings(SLUG, t, {})).length
    const [readBack] = await chat([BOOK])
    const [no] = await chat(['no'], readBack.conversation_id)
    expect(no.booking).toBeNull()
    expect((await mockApi.listBookings(SLUG, t, {})).length).toBe(before)
  })

  it('uses the exact BR-22 wording and hands off after 3 failed checks', async () => {
    const replies = await chat(['Manage my booking', 'HF-000001 9999999999', 'HF-000002 9999999999', 'HF-000003 9999999999'])
    expect(replies[1].reply).toBe("Sorry, I couldn't verify those details.")
    expect(replies[2].reply).toBe("Sorry, I couldn't verify those details.")
    expect(replies[3].handoff).toBe(true)
    const t = await token()
    const alerts = await mockApi.listAlerts(SLUG, t)
    expect(alerts.some((a) => a.reason === 'identity_check_failed' && a.status === 'open')).toBe(true)
  })

  it('answers policy questions with the section, and says so when not covered', async () => {
    const [pets] = await chat(['Are pets allowed?'])
    expect(pets.reply).toContain('5. Pets')
    const r = await mockApi.sendChat('lakeview-retreat', { client_message_id: 'q1', message: 'Are pets allowed?' })
    expect(r.reply).toContain("couldn't find")
  })
})

describe('mock manager API', () => {
  it("refuses another hotel's token (SEC-01)", async () => {
    const lakeview = await token('lakeview-retreat')
    await expect(mockApi.getDashboard(SLUG, lakeview)).rejects.toBeInstanceOf(ApiError)
    await expect(mockApi.getDashboard(SLUG, 'not-a-token')).rejects.toMatchObject({ status: 401 })
  })

  it('refuses checkout later than check-in (BR-02)', async () => {
    const t = await token()
    const { slug: _slug, timezone: _timezone, ...s } = await mockApi.getSettings(SLUG, t)
    await expect(mockApi.updateSettings(SLUG, t, { ...s, checkout_time: '13:00', checkin_time: '12:00' })).rejects.toThrow('Checkout time')
  })

  it('shows Lakeview missing exactly pets, airport transfer and quiet hours (AC-12 shape)', async () => {
    const t = await token('lakeview-retreat')
    const missing = (await mockApi.getCoverage('lakeview-retreat', t)).filter((c) => c.status === 'missing').map((c) => c.question_key)
    expect(missing.sort()).toEqual(['airport_transfer', 'pets', 'quiet_hours'])
    const after = await mockApi.saveCoverageAnswers('lakeview-retreat', t, [{ question_key: 'pets', answer: 'Small dogs are welcome in Garden rooms.' }])
    expect(after.find((c) => c.question_key === 'pets')?.status).toBe('answered')
    const r = await mockApi.sendChat('lakeview-retreat', { client_message_id: 'q2', message: 'Can I bring my dog?' })
    expect(r.reply).toContain('Small dogs are welcome')
  })

  it('signs up a new hotel with a unique slug and email', async () => {
    const s = await mockApi.signup({ email: 'owner@new.test', password: 'long-enough', hotel_name: 'New Stay', slug: 'new-stay', timezone: 'Asia/Kolkata' })
    expect(s.hotel_slug).toBe('new-stay')
    await expect(mockApi.signup({ email: 'other@new.test', password: 'long-enough', hotel_name: 'X', slug: 'new-stay', timezone: 'UTC' })).rejects.toMatchObject({ status: 409 })
    await expect(mockApi.signup({ email: 'manager@sunrise-inn.demo', password: 'long-enough', hotel_name: 'X', slug: 'other-stay', timezone: 'UTC' })).rejects.toMatchObject({ status: 409 })
    await expect(mockApi.signup({ email: 'a@b.test', password: 'long-enough', hotel_name: 'X', slug: 'signup', timezone: 'UTC' })).rejects.toMatchObject({ status: 409 })
  })
})

describe('unknown fields (the API forbids them in every body)', () => {
  const room = { room_type_id: 'x', number: '999', floor: 9, status: 'ready' }
  const type = { name: 'Loft', capacity_adults: 2, capacity_children: 0, description: '', nightly_price: '100.00' }
  const extra = { key: 'spa', name: 'Spa', description: '', price: '100.00', unit: 'per_stay', active: true }
  const settings = { name: 'X', checkin_time: '14:00', checkout_time: '11:00', cancel_cutoff_h: 24, max_advance_days: 90, listed: true }
  // `never` skips the compile-time check: this is about what the mock does with a body at run time.
  const bad = (body: object) => ({ ...body, id: 'extra-field' }) as never
  const calls: Record<string, (t: string) => Promise<unknown>> = {
    sendChat: () => mockApi.sendChat(SLUG, bad({ client_message_id: 'm1', message: 'Hi' })),
    signup: () => mockApi.signup(bad({ email: 'a@b.test', password: 'long-enough', hotel_name: 'X', slug: 'new-stay', timezone: 'UTC' })),
    login: () => mockApi.login(bad({ email: `manager@${SLUG}.demo`, password: 'demo-password' })),
    updateSettings: (t) => mockApi.updateSettings(SLUG, t, bad(settings)),
    createRoomType: (t) => mockApi.createRoomType(SLUG, t, bad(type)),
    updateRoomType: async (t) => mockApi.updateRoomType(SLUG, t, (await mockApi.listRoomTypes(SLUG, t))[0].id, bad(type)),
    createRoom: (t) => mockApi.createRoom(SLUG, t, bad(room)),
    updateRoom: async (t) => mockApi.updateRoom(SLUG, t, (await mockApi.listRooms(SLUG, t))[0].id, bad(room)),
    createExtra: (t) => mockApi.createExtra(SLUG, t, bad(extra)),
    updateExtra: async (t) => mockApi.updateExtra(SLUG, t, (await mockApi.listExtras(SLUG, t))[0].id, bad(extra)),
    saveCoverageAnswers: (t) => mockApi.saveCoverageAnswers(SLUG, t, [bad({ question_key: 'pets', answer: 'Yes' })]),
    managerChat: (t) => mockApi.managerChat(SLUG, t, 'Revenue?', [bad({ role: 'user', content: 'Hi' })]),
  }

  it.each(Object.keys(calls))('%s refuses them with 422', async (name) => {
    await expect(calls[name](await token())).rejects.toMatchObject({ status: 422, message: expect.stringContaining('unknown field id') })
  })
})

describe('mock archive and housekeeping (same shapes as the API)', () => {
  it('archives only a live document, which then stops being live', async () => {
    const t = await token()
    const live = (await mockApi.listDocuments(SLUG, t)).find((d) => d.status === 'ready')!
    const archived = await mockApi.archiveDocument(SLUG, t, live.id)
    expect(archived.status).toBe('superseded')
    await expect(mockApi.archiveDocument(SLUG, t, live.id)).rejects.toMatchObject({ status: 409 })
  })

  it('shows rooms and moves by room number without guest names or phones (SEC-08)', async () => {
    const t = await token()
    const hk = await mockApi.getHousekeepingToday(SLUG, t)
    expect(hk.rooms.length).toBeGreaterThan(0)
    const text = JSON.stringify(hk)
    expect(text).not.toMatch(/guest_name|phone/)
    for (const m of [...hk.arrivals, ...hk.departures]) expect(m.room_number).toBeTruthy()
  })
})
