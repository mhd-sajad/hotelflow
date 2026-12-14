/**
 * Demo data for mock mode, shaped like the backend seed (`hotelflow/db/seed/__init__.py`):
 * the same two hotels, room types, prices, room numbers, check-in times and cutoffs, Sunrise
 * room 205 out of service, and stays generated relative to today. Extras, conversations,
 * alerts and documents are invented demo values until the Day 3 seed has them.
 */
import { addDays, hotelToday } from '@/lib/dates'
import { fromPaise, toPaise } from '@/lib/money'
import type { CoverageItem, Extra, Outcome, Room, RoomTypePublic } from '../types'
import { roomArt } from './art'
import { DB_VERSION, type MockBooking, type MockConversation, type MockDb, type MockHotel } from './db'
import { quoteStay } from './pricing'

/** Small seeded RNG (mulberry32) so the demo looks the same on every load of the same day. */
export function rng(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const pick = <T,>(r: () => number, xs: readonly T[]): T => xs[Math.floor(r() * xs.length)]

const GUESTS = [
  'Aarav Sharma', 'Diya Patel', 'Rohan Mehta', 'Ananya Iyer', 'Kabir Singh', 'Meera Nair',
  'Vikram Rao', 'Isha Gupta', 'Arjun Reddy', 'Priya Menon', 'Neha Joshi', 'Rahul Verma',
  'Sara Thomas', 'Aditya Kulkarni', 'Fatima Khan', 'Karan Malhotra', 'Lakshmi Pillai',
  'Nikhil Bose', 'Pooja Desai', 'Siddharth Jain', 'Emma Wilson', 'Lucas Martin',
]

export const COVERAGE_QUESTIONS: { key: string; question: string }[] = [
  { key: 'pets', question: 'Are pets allowed?' },
  { key: 'parking', question: 'Is parking available, and how does it work?' },
  { key: 'smoking', question: 'Is smoking allowed anywhere?' },
  { key: 'breakfast', question: 'When and where is breakfast served?' },
  { key: 'id_at_checkin', question: 'What ID is required at check-in?' },
  { key: 'extra_bed', question: 'Can an extra bed be added?' },
  { key: 'airport_transfer', question: 'Is an airport transfer available?' },
  { key: 'wifi', question: 'Is there Wi-Fi?' },
  { key: 'quiet_hours', question: 'Are there quiet hours?' },
  { key: 'early_checkin_late_checkout', question: 'Is early check-in or late checkout possible?' },
]

interface TypeSeed {
  name: string
  adults: number
  children: number
  price: string
  description: string
  art: Parameters<typeof roomArt>[0]
  rooms: [string, number][]
}

interface HotelSeed {
  slug: string
  name: string
  tagline: string
  type: string
  checkin: string
  checkout: string
  cutoff: number
  types: TypeSeed[]
  extras: Omit<Extra, 'id'>[]
  outOfService: string[]
  full: { type: string; offset: number }
  missing: string[]
}

const range = (n: number, f: (i: number) => [string, number]) => Array.from({ length: n }, (_, i) => f(i + 1))

const HOTELS: HotelSeed[] = [
  {
    slug: 'sunrise-inn',
    name: 'Sunrise Inn',
    tagline: 'A city hotel next to the business district and the main railway station.',
    type: 'City hotel',
    checkin: '12:00',
    checkout: '11:00',
    cutoff: 24,
    types: [
      {
        name: 'Deluxe',
        adults: 2,
        children: 1,
        price: '3500.00',
        description:
          'Queen bed, city view, work desk, air conditioning, free Wi-Fi, TV, tea and coffee maker, rain shower.',
        art: 'city',
        rooms: [...range(5, (n) => [`10${n}`, 1]), ...range(5, (n) => [`20${n}`, 2])],
      },
      {
        name: 'Suite',
        adults: 3,
        children: 2,
        price: '6500.00',
        description:
          'Separate living room, king bed and sofa bed, city view, bathtub, minibar, air conditioning, free Wi-Fi, two TVs.',
        art: 'suite',
        rooms: range(5, (n) => [`30${n}`, 3]),
      },
    ],
    extras: [
      { key: 'breakfast', name: 'Breakfast buffet', description: 'Morning Table, 7:00–10:30 am.', price: '450.00', unit: 'per_guest_per_night', active: true },
      { key: 'extra_bed', name: 'Extra bed', description: 'Rollaway bed, subject to room occupancy.', price: '1200.00', unit: 'per_night', active: true },
      { key: 'airport_pickup', name: 'Airport pickup', description: 'Private car from the airport.', price: '1500.00', unit: 'per_stay', active: true },
    ],
    outOfService: ['205'],
    full: { type: 'Suite', offset: 10 },
    missing: [],
  },
  {
    slug: 'lakeview-retreat',
    name: 'Lakeview Retreat',
    tagline: 'A lakeside resort with gardens, a pool and private villas.',
    type: 'Resort',
    checkin: '14:00',
    checkout: '11:00',
    cutoff: 48,
    types: [
      {
        name: 'Garden',
        adults: 2,
        children: 1,
        price: '4500.00',
        description:
          'Ground-floor room opening onto the garden, queen bed, sit-out, air conditioning, free Wi-Fi.',
        art: 'garden',
        rooms: range(8, (n) => [`G0${n}`, 0]),
      },
      {
        name: 'Lake View',
        adults: 2,
        children: 2,
        price: '7000.00',
        description:
          'Balcony facing the lake, king bed, day bed for children, bathtub, air conditioning, free Wi-Fi.',
        art: 'lake',
        rooms: range(6, (n) => [`L0${n}`, 1]),
      },
      {
        name: 'Villa',
        adults: 4,
        children: 2,
        price: '14000.00',
        description:
          'Private two-bedroom villa with plunge pool, lake view, living area, kitchenette, free Wi-Fi.',
        art: 'villa',
        rooms: [['V1', 0], ['V2', 0]],
      },
    ],
    extras: [
      { key: 'breakfast', name: 'Breakfast', description: 'Lakeside restaurant buffet.', price: '600.00', unit: 'per_guest_per_night', active: true },
      { key: 'boat_ride', name: 'Lake boat ride', description: 'One-hour sunset boat ride for the room.', price: '900.00', unit: 'per_stay', active: true },
    ],
    outOfService: [],
    full: { type: 'Villa', offset: 5 },
    missing: ['pets', 'airport_transfer', 'quiet_hours'],
  },
]

const SUMMARIES: { outcome: Outcome; summary: string; actions: string[] }[] = [
  { outcome: 'booked', summary: 'Guest booked a room for the weekend with breakfast.', actions: ['check_availability', 'get_price_quote', 'propose_booking', 'create_booking'] },
  { outcome: 'info', summary: 'Guest asked about parking and breakfast hours; answered from the policy document.', actions: ['search_hotel_docs', 'get_extras'] },
  { outcome: 'cancelled', summary: 'Guest cancelled their booking before the cutoff.', actions: ['find_booking', 'propose_cancel', 'cancel_booking'] },
  { outcome: 'handed_off', summary: 'Guest asked for a refund for a past stay; passed to the manager.', actions: ['create_alert'] },
  { outcome: 'changed', summary: 'Guest moved their stay by one day.', actions: ['find_booking', 'propose_change', 'change_booking'] },
  { outcome: 'info', summary: 'Guest asked about check-in time and ID required at check-in.', actions: ['get_hotel_rules', 'search_hotel_docs'] },
]

function phoneFor(r: () => number): string {
  let s = '+919'
  for (let i = 0; i < 9; i++) s += Math.floor(r() * 10)
  return s
}

function planRoom(r: () => number, today: string, blocked: [string, string][]): [string, string][] {
  const stays = [...blocked]
  let d = addDays(today, -30)
  const end = addDays(today, 45)
  while (d < end) {
    d = addDays(d, pick(r, [0, 1, 2, 2, 3, 4, 6]))
    const ci = d
    const co = addDays(d, pick(r, [1, 1, 2, 2, 3, 4]))
    if (co > end) break
    if (stays.every(([b0, b1]) => co <= b0 || ci >= b1)) stays.push([ci, co])
    d = co
  }
  return stays.sort((a, b) => a[0].localeCompare(b[0]))
}

function statusFor(r: () => number, today: string, ci: string, co: string): MockBooking['status'] {
  if (co <= today) return r() < 16 / 19 ? 'completed' : r() < 0.66 ? 'cancelled' : 'no_show'
  if (ci < today) return 'checked_in'
  return r() < 12 / 13 ? 'confirmed' : 'cancelled'
}

export function buildHotel(s: HotelSeed, seedNo: number, now: Date): MockHotel {
  const r = rng(seedNo)
  const timezone = 'Asia/Kolkata'
  const today = hotelToday(timezone, now)
  const iso = (date: string, hhmm: string) => new Date(`${date}T${hhmm}:00+05:30`).toISOString()

  const room_types: RoomTypePublic[] = s.types.map((t, i) => ({
    id: `${s.slug}-rt-${i + 1}`,
    name: t.name,
    capacity_adults: t.adults,
    capacity_children: t.children,
    description: t.description,
    nightly_price: t.price,
    image_url: roomArt(t.art),
  }))
  const rooms: Room[] = s.types.flatMap((t, i) =>
    t.rooms.map(([number, floor]) => ({
      id: `${s.slug}-room-${number}`,
      room_type_id: room_types[i].id,
      number,
      floor,
      status: s.outOfService.includes(number) ? 'out_of_service' : 'ready',
    })),
  )
  const extras: Extra[] = s.extras.map((e, i) => ({ ...e, id: `${s.slug}-ex-${i + 1}` }))

  const hotel: MockHotel = {
    settings: {
      name: s.name,
      slug: s.slug,
      timezone,
      checkin_time: s.checkin,
      checkout_time: s.checkout,
      cancel_cutoff_h: s.cutoff,
      max_advance_days: 90,
      listed: true,
    },
    tagline: s.tagline,
    city_or_type: s.type,
    room_types,
    rooms,
    extras,
    bookings: [],
    conversations: [],
    alerts: [],
    documents: [],
    coverage: [],
    users: [{ email: `manager@${s.slug}.demo`, password: 'demo-password' }],
  }

  const fullType = room_types.find((t) => t.name === s.full.type)!
  const fullStart = addDays(today, s.full.offset)
  const fullEnd = addDays(fullStart, 2)
  let refNo = 100000 + Math.floor(r() * 800000)
  for (const room of rooms) {
    if (room.status === 'out_of_service') continue
    const blocked: [string, string][] = room.room_type_id === fullType.id ? [[fullStart, fullEnd]] : []
    for (const [ci, co] of planRoom(r, today, blocked)) {
      const rt = room_types.find((t) => t.id === room.room_type_id)!
      const adults = 1 + Math.floor(r() * rt.capacity_adults)
      const withBreakfast = r() < 0.35
      const extrasChosen = withBreakfast ? [extras[0].key] : []
      const quote = quoteStay(rt, extras, ci, co, adults, 0, extrasChosen)
      const isFull = blocked.length > 0 && ci === fullStart
      const status = isFull ? 'confirmed' : statusFor(r, today, ci, co)
      refNo = 100000 + ((refNo * 7919 + 13) % 900000)
      hotel.bookings.push({
        id: `${s.slug}-b-${hotel.bookings.length + 1}`,
        reference: `HF-${refNo}`,
        room_id: room.id,
        guest_name: pick(r, GUESTS),
        phone: phoneFor(r),
        email: null,
        check_in: ci,
        check_out: co,
        adults,
        children: 0,
        status,
        extras: quote.extras,
        price_total: quote.total,
        channel: r() < 0.55 ? 'chat' : 'manager',
        extends_booking_id: null,
        conversation_id: null,
        idempotency_key: `${s.slug}-seed-${hotel.bookings.length}`,
        created_at: iso(addDays(ci, -Math.floor(r() * 20) - 1), '10:00'),
      })
    }
  }

  // Conversations, recent first.
  const nowMs = now.getTime()
  const convs: MockConversation[] = Array.from({ length: 8 }, (_, i) => {
    const sm = SUMMARIES[i % SUMMARIES.length]
    const started = new Date(nowMs - (i * 5 + 1) * 3_600_000 - Math.floor(r() * 1_800_000))
    const last = new Date(started.getTime() + 6 * 60_000)
    return {
      id: `${s.slug}-c-${i + 1}`,
      channel: 'chat',
      status: 'ended',
      started_at: started.toISOString(),
      last_message_at: last.toISOString(),
      guest_phone: sm.outcome === 'info' ? null : phoneFor(r),
      summary: sm.summary,
      outcome: sm.outcome,
      actions: sm.actions.map((tool, j) => ({
        tool,
        ok: true,
        summary: toolSummary(tool),
        created_at: new Date(started.getTime() + (j + 1) * 60_000).toISOString(),
      })),
      transcript: [
        { role: 'user', content: transcriptOpening(sm.outcome), created_at: started.toISOString() },
        { role: 'assistant', content: sm.summary, created_at: last.toISOString() },
      ],
      chat: emptyChat(),
    }
  })
  hotel.conversations = convs

  const handoffConv = convs.find((c) => c.outcome === 'handed_off')!
  hotel.alerts = [
    { id: `${s.slug}-a-1`, conversation_id: handoffConv.id, reason: 'unsupported_request', summary: 'Guest asked for a refund for a past stay.', status: 'open', created_at: handoffConv.last_message_at },
    { id: `${s.slug}-a-2`, conversation_id: convs[1].id, reason: 'special_request', summary: 'Guest asked for early check-in at 8:00 am (BR-52).', status: 'open', created_at: new Date(nowMs - 2 * 3_600_000).toISOString() },
    { id: `${s.slug}-a-3`, conversation_id: convs[4].id, reason: 'guest_asked_for_human', summary: 'Guest wanted to speak to someone about a group booking.', status: 'taken', created_at: new Date(nowMs - 26 * 3_600_000).toISOString() },
    { id: `${s.slug}-a-4`, conversation_id: null, reason: 'hotel_full', summary: 'No Villa free for 2 nights; guest asked to be contacted if one frees up (BR-33).', status: 'resolved', created_at: new Date(nowMs - 50 * 3_600_000).toISOString() },
  ]

  const uploaded = new Date(nowMs - 3 * 86_400_000).toISOString()
  hotel.documents = [
    { id: `${s.slug}-d-1`, filename: `${s.slug}-policies.pdf`, kind: 'policy_pdf', version: 1, status: 'ready', error: null, page_count: 3, uploaded_at: uploaded },
  ]
  hotel.coverage = COVERAGE_QUESTIONS.map(
    (q): CoverageItem => ({
      question_key: q.key,
      question: q.question,
      status: s.missing.includes(q.key) ? 'missing' : 'covered',
      manager_answer: null,
      checked_at: uploaded,
    }),
  )
  return hotel
}

export function emptyChat(): MockConversation['chat'] {
  return {
    mode: 'idle',
    draft: {},
    pending: null,
    verified_booking_id: null,
    failed_identity_checks: 0,
    clarifications_in_a_row: 0,
    replies: {},
  }
}

export function toolSummary(tool: string): string {
  const map: Record<string, string> = {
    check_availability: 'Checked availability',
    get_price_quote: 'Quoted room + extras',
    propose_booking: 'Read back booking details',
    create_booking: 'Booking created',
    search_hotel_docs: 'Searched the policy document',
    get_extras: 'Listed extras',
    get_hotel_rules: 'Read hotel rules',
    find_booking: 'Verified booking reference and phone',
    propose_cancel: 'Read back cancellation',
    cancel_booking: 'Booking cancelled',
    propose_change: 'Read back new dates',
    change_booking: 'Booking changed',
    create_alert: 'Hand-off alert created',
  }
  return map[tool] ?? tool
}

function transcriptOpening(o: Outcome): string {
  return {
    booked: 'Hi, I want to book a room this weekend for 2 adults with breakfast.',
    info: 'Do you have parking? And when is breakfast?',
    cancelled: 'I need to cancel my booking please.',
    handed_off: 'I want a refund for my last stay, the AC was broken.',
    changed: 'Can I move my booking by one day?',
  }[o]
}

export function seedDb(now: Date = new Date()): MockDb {
  const hotels: Record<string, MockHotel> = {}
  HOTELS.forEach((h, i) => {
    hotels[h.slug] = buildHotel(h, 4242 + i, now)
  })
  return { version: DB_VERSION, seeded_on: now.toISOString().slice(0, 10), hotels }
}

/** Empty hotel for the signup wizard (mock `POST /api/signup`). */
export function newHotel(name: string, slug: string, timezone: string, email: string, password: string): MockHotel {
  return {
    settings: {
      name,
      slug,
      timezone,
      checkin_time: '12:00',
      checkout_time: '11:00',
      cancel_cutoff_h: 24,
      max_advance_days: 90,
      listed: false,
    },
    tagline: `Welcome to ${name}.`,
    city_or_type: 'Hotel',
    room_types: [],
    rooms: [],
    extras: [],
    bookings: [],
    conversations: [],
    alerts: [],
    documents: [],
    coverage: [],
    users: [{ email, password }],
  }
}

export const sumPaise = (xs: string[]): string => fromPaise(xs.reduce((a, x) => a + toPaise(x), 0))
