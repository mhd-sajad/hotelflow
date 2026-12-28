/**
 * `HotelFlowApi` in the browser: reads and writes the mock database (`db.ts`), answers guest
 * messages with the scripted agent (`guestAgent.ts`) and pushes live events across tabs.
 * Every call waits a little so loading states are visible, and fails the way the API would
 * (401 without a token, 404 for an unknown hotel, 409 duplicates, 422 for a field the endpoint
 * doesn't know).
 */
import { hotelToday } from '@/lib/dates'
import { fromPaise, toPaise } from '@/lib/money'
import { ApiError, type HotelFlowApi } from '../client'
import type {
  ChatRequest,
  ChatResponse,
  CoverageAnswer,
  CoverageItem,
  ExtraInput,
  HotelDocument,
  LiveEvent,
  LoginRequest,
  ManagerChatTurn,
  RoomInput,
  RoomTypeInput,
  SettingsUpdate,
  SignupRequest,
} from '../types'
import { emit, listen, loadDb, saveDb, type MockDb, type MockHotel } from './db'
import { guestTurn, type Ctx } from './guestAgent'
import { COVERAGE_QUESTIONS, emptyChat, newHotel, seedDb } from './seed'
import { bookingView, conversationDetail, conversationSummary, dashboard, filterBookings, housekeepingToday, roomGrid, roomTypeView } from './views'

let LATENCY_MS = 250

/** Tests set this to 0. */
export function setMockLatency(ms: number): void {
  LATENCY_MS = ms
}
const RESERVED_SLUGS = new Set(['signup', 'login', 'api', 'docs', 'health', 'ready', 'manager', 'admin'])

const wait = <T,>(v: T, ms = LATENCY_MS) => new Promise<T>((r) => setTimeout(() => r(structuredClone(v)), ms))

function db(): MockDb {
  return loadDb(() => seedDb())
}

function hotel(d: MockDb, slug: string): MockHotel {
  const h = d.hotels[slug]
  if (!h) throw new ApiError(404, 'Hotel not found')
  return h
}

/** Mock JWT: "mock.<slug>.<email>". The real token is signed by the API (SEC-01). */
function manager(d: MockDb, slug: string, token: string): MockHotel {
  const [kind, tokenSlug] = token.split('.')
  if (kind !== 'mock') throw new ApiError(401, 'Please sign in again')
  // A manager's token only opens their own hotel (SEC-01, AC-05).
  if (tokenSlug !== slug) throw new ApiError(403, 'Not your hotel')
  return hotel(d, slug)
}

function mutate<T>(slug: string, token: string | null, f: (h: MockHotel, d: MockDb) => T, events: (r: T) => LiveEvent[] = () => []): Promise<T> {
  try {
    const d = db()
    const h = token === null ? hotel(d, slug) : manager(d, slug, token)
    const result = f(h, d)
    saveDb(d)
    for (const e of events(result)) emit(slug, e)
    return wait(result)
  } catch (e) {
    return fail(e)
  }
}

function fail<T>(e: unknown): Promise<T> {
  return new Promise((_, rej) => setTimeout(() => rej(e), LATENCY_MS))
}

const read = <T,>(slug: string, token: string | null, f: (h: MockHotel) => T) => mutate(slug, token, f)

function readFile(file: File): Promise<string> {
  return new Promise((res, rej) => {
    const r = new FileReader()
    r.onload = () => res(String(r.result))
    r.onerror = () => rej(new ApiError(400, 'Could not read the file'))
    r.readAsDataURL(file)
  })
}

function validMoney(v: string) {
  try {
    if (toPaise(v) < 0) throw new Error()
  } catch {
    throw new ApiError(422, 'Price must be a positive amount like 3500 or 3500.50')
  }
  return fromPaise(toPaise(v))
}

/** The fields a body may have; fields typed `never` (see `Writable` in types.ts) are left out. */
type Fields<T> = Record<{ [K in keyof T]-?: [T[K]] extends [undefined] ? never : K }[keyof T], true>

/**
 * The real API refuses a body with a field it doesn't know (Pydantic `extra="forbid"`, `_In` in
 * hotelflow/api/schemas.py). `Fields<T>` keeps each list complete when a type in types.ts changes.
 */
function onlyFields<T extends object>(fields: Fields<T>) {
  return (body: T): void => {
    const unknown = Object.keys(body).filter((k) => !Object.hasOwn(fields, k))
    if (unknown.length) throw new ApiError(422, `Request failed (422): unknown field ${unknown.join(', ')}`)
  }
}

const checkChat = onlyFields<ChatRequest>({ conversation_id: true, client_message_id: true, message: true })
const checkSignup = onlyFields<SignupRequest>({ email: true, password: true, hotel_name: true, slug: true, timezone: true })
const checkLogin = onlyFields<LoginRequest>({ email: true, password: true })
const checkSettings = onlyFields<SettingsUpdate>({ name: true, checkin_time: true, checkout_time: true, cancel_cutoff_h: true, max_advance_days: true, listed: true })
const checkRoomType = onlyFields<RoomTypeInput>({ name: true, capacity_adults: true, capacity_children: true, description: true, nightly_price: true })
const checkRoom = onlyFields<RoomInput>({ room_type_id: true, number: true, floor: true, status: true })
const checkExtra = onlyFields<ExtraInput>({ key: true, name: true, description: true, price: true, unit: true, active: true })
const checkAnswer = onlyFields<CoverageAnswer>({ question_key: true, answer: true })
const checkTurn = onlyFields<ManagerChatTurn>({ role: true, content: true })

export const mockApi: HotelFlowApi = {
  mode: 'mock',

  listHotels: () =>
    wait(
      Object.values(db().hotels)
        .filter((h) => h.settings.listed)
        .map((h) => ({ slug: h.settings.slug, name: h.settings.name, city_or_type: h.city_or_type, tagline: h.tagline })),
    ),

  getHotelPublic: (slug) =>
    read(slug, null, (h) => ({
      slug: h.settings.slug,
      name: h.settings.name,
      tagline: h.tagline,
      timezone: h.settings.timezone,
      checkin_time: h.settings.checkin_time,
      checkout_time: h.settings.checkout_time,
      room_types: h.room_types,
    })),

  sendChat(slug, req) {
    const now = new Date()
    const events: LiveEvent[] = []
    return mutate(
      slug,
      null,
      (h): ChatResponse => {
        checkChat(req)
        let conv = req.conversation_id ? h.conversations.find((c) => c.id === req.conversation_id) : undefined
        // SPEC §5.8: the same client_message_id returns the same reply.
        const seen = conv?.chat.replies[req.client_message_id]
        if (seen) return seen
        // A message to an ended (or unknown) conversation starts a new one (SPEC §5.7).
        if (!conv || conv.status === 'ended') {
          conv = {
            id: crypto.randomUUID(),
            channel: 'chat',
            status: 'active',
            started_at: now.toISOString(),
            last_message_at: now.toISOString(),
            guest_phone: null,
            summary: null,
            outcome: null,
            actions: [],
            transcript: [],
            chat: emptyChat(),
          }
          h.conversations.push(conv)
          events.push({ type: 'conversation', conversation: conversationSummary(conv) })
        }
        conv.transcript.push({ role: 'user', content: req.message, created_at: now.toISOString() })
        const ctx: Ctx = { h, conv, now, today: hotelToday(h.settings.timezone, now), events }
        const out = guestTurn(ctx, req.message)
        const res: ChatResponse = { ...out, conversation_id: conv.id, message_id: crypto.randomUUID() }
        conv.transcript.push({ role: 'assistant', content: out.reply, created_at: new Date().toISOString() })
        conv.last_message_at = now.toISOString()
        conv.chat.replies[req.client_message_id] = res
        return res
      },
      () => events,
    )
  },

  endChat: (slug, id) =>
    mutate(
      slug,
      null,
      (h) => {
        const c = h.conversations.find((x) => x.id === id)
        if (!c || c.status === 'ended') return null
        c.status = 'ended'
        c.outcome ??= 'info'
        // BR-43: outcome and actions come from the tool log; the sentence is templated here.
        const done = c.actions.filter((a) => a.ok).map((a) => a.summary.toLowerCase())
        c.summary = done.length ? `Guest chat: ${[...new Set(done)].join(', ')}.` : 'Guest chatted without any actions.'
        return conversationSummary(c)
      },
      (s) => (s ? [{ type: 'conversation', conversation: s }] : []),
    ).then(() => undefined),

  signup(req) {
    try {
      checkSignup(req)
      const d = db()
      const slug = req.slug.trim().toLowerCase()
      if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(slug) || slug.length < 3) throw new ApiError(422, 'Use 3+ lowercase letters, numbers and dashes')
      if (RESERVED_SLUGS.has(slug) || d.hotels[slug]) throw new ApiError(409, 'That link is already taken')
      const email = req.email.trim().toLowerCase()
      // SPEC §6: manager email is unique across hotels.
      if (Object.values(d.hotels).some((h) => h.users.some((u) => u.email === email))) throw new ApiError(409, 'An account with this email already exists')
      if (req.password.length < 8) throw new ApiError(422, 'Password must be at least 8 characters')
      d.hotels[slug] = newHotel(req.hotel_name.trim(), slug, req.timezone, email, req.password)
      saveDb(d)
      return wait({ access_token: `mock.${slug}.${email}`, token_type: 'bearer' as const, hotel_slug: slug, role: 'manager' as const, email })
    } catch (e) {
      return fail(e)
    }
  },

  login(req) {
    try {
      checkLogin(req)
    } catch (e) {
      return fail(e)
    }
    const d = db()
    const email = req.email.trim().toLowerCase()
    const found = Object.values(d.hotels).find((h) => h.users.some((u) => u.email === email && u.password === req.password))
    if (!found) return fail(new ApiError(401, 'Wrong email or password'))
    const slug = found.settings.slug
    return wait({ access_token: `mock.${slug}.${email}`, token_type: 'bearer' as const, hotel_slug: slug, role: 'manager' as const, email })
  },

  getDashboard: (slug, token) => read(slug, token, (h) => dashboard(h)),
  getSettings: (slug, token) => read(slug, token, (h) => h.settings),
  updateSettings: (slug, token, body) =>
    mutate(slug, token, (h) => {
      checkSettings(body)
      // BR-02: the gap between checkout and check-in is the cleaning window (DB CHECK).
      if (body.checkout_time > body.checkin_time) throw new ApiError(422, 'Checkout time must not be later than check-in time')
      if (body.cancel_cutoff_h < 0 || body.cancel_cutoff_h > 720) throw new ApiError(422, 'Cutoff must be 0–720 hours')
      if (body.max_advance_days < 1 || body.max_advance_days > 365) throw new ApiError(422, 'Max advance must be 1–365 days')
      h.settings = { ...h.settings, ...body }
      return h.settings
    }),

  listRoomTypes: (slug, token) => read(slug, token, (h) => h.room_types.map((t) => roomTypeView(h, t.id))),
  createRoomType: (slug, token, body) =>
    mutate(slug, token, (h) => {
      checkRoomType(body)
      if (h.room_types.some((t) => t.name.toLowerCase() === body.name.trim().toLowerCase())) throw new ApiError(409, 'A room type with this name exists')
      const id = `${slug}-rt-${crypto.randomUUID().slice(0, 8)}`
      h.room_types.push({ ...body, name: body.name.trim(), nightly_price: validMoney(body.nightly_price), id, image_url: null })
      return roomTypeView(h, id)
    }),
  updateRoomType: (slug, token, id, body) =>
    mutate(slug, token, (h) => {
      checkRoomType(body)
      const t = h.room_types.find((x) => x.id === id)
      if (!t) throw new ApiError(404, 'Room type not found')
      Object.assign(t, { ...body, nightly_price: validMoney(body.nightly_price) })
      return roomTypeView(h, id)
    }),
  async uploadRoomTypeImage(slug, token, id, file) {
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) throw new ApiError(415, 'Use a JPEG, PNG or WebP image')
    if (file.size > 5 * 1024 * 1024) throw new ApiError(413, 'Images can be at most 5 MB')
    const url = await readFile(file)
    return mutate(slug, token, (h) => {
      const t = h.room_types.find((x) => x.id === id)
      if (!t) throw new ApiError(404, 'Room type not found')
      t.image_url = url
      return roomTypeView(h, id)
    })
  },

  listRooms: (slug, token) => read(slug, token, (h) => h.rooms),
  createRoom: (slug, token, body) =>
    mutate(slug, token, (h) => {
      checkRoom(body)
      if (h.rooms.some((r) => r.number === body.number.trim())) throw new ApiError(409, `Room ${body.number} already exists`)
      const room = { ...body, number: body.number.trim(), id: `${slug}-room-${crypto.randomUUID().slice(0, 8)}` }
      h.rooms.push(room)
      return room
    }),
  updateRoom: (slug, token, id, body) =>
    mutate(slug, token, (h) => {
      checkRoom(body)
      const r = h.rooms.find((x) => x.id === id)
      if (!r) throw new ApiError(404, 'Room not found')
      if (h.rooms.some((x) => x.id !== id && x.number === body.number.trim())) throw new ApiError(409, `Room ${body.number} already exists`)
      Object.assign(r, body)
      return r
    }),

  listExtras: (slug, token) => read(slug, token, (h) => h.extras),
  createExtra: (slug, token, body) =>
    mutate(slug, token, (h) => {
      checkExtra(body)
      if (h.extras.some((e) => e.key === body.key)) throw new ApiError(409, 'An extra with this key exists')
      const e = { ...body, price: validMoney(body.price), id: `${slug}-ex-${crypto.randomUUID().slice(0, 8)}` }
      h.extras.push(e)
      return e
    }),
  updateExtra: (slug, token, id, body) =>
    mutate(slug, token, (h) => {
      checkExtra(body)
      const e = h.extras.find((x) => x.id === id)
      if (!e) throw new ApiError(404, 'Extra not found')
      Object.assign(e, { ...body, price: validMoney(body.price) })
      return e
    }),

  getRoomGrid: (slug, token, date) => read(slug, token, (h) => roomGrid(h, date)),

  listBookings: (slug, token, filter) => read(slug, token, (h) => filterBookings(h, filter)),
  bookingAction: (slug, token, id, action) =>
    mutate(
      slug,
      token,
      (h) => {
        const b = h.bookings.find((x) => x.id === id)
        if (!b) throw new ApiError(404, 'Booking not found')
        const allowed = { 'check-in': ['confirmed'], 'check-out': ['checked_in'], cancel: ['confirmed'] }[action]
        if (!allowed.includes(b.status)) throw new ApiError(409, `Can't ${action.replace('-', ' ')} a ${b.status.replace('_', ' ')} booking (invalid_status)`)
        b.status = action === 'check-in' ? 'checked_in' : action === 'check-out' ? 'completed' : 'cancelled'
        return bookingView(h, b)
      },
      (b) => [{ type: 'booking', booking: b }],
    ),

  listConversations: (slug, token) =>
    read(slug, token, (h) => [...h.conversations].sort((a, b) => b.last_message_at.localeCompare(a.last_message_at)).map(conversationSummary)),
  getConversation: (slug, token, id) =>
    read(slug, token, (h) => {
      const c = h.conversations.find((x) => x.id === id)
      if (!c) throw new ApiError(404, 'Conversation not found')
      return conversationDetail(c)
    }),

  listAlerts: (slug, token) => read(slug, token, (h) => [...h.alerts].sort((a, b) => b.created_at.localeCompare(a.created_at))),
  updateAlert: (slug, token, id, status) =>
    mutate(
      slug,
      token,
      (h) => {
        const a = h.alerts.find((x) => x.id === id)
        if (!a) throw new ApiError(404, 'Alert not found')
        a.status = status
        return a
      },
      (a) => [{ type: 'alert', alert: a }],
    ),

  listDocuments: (slug, token) => read(slug, token, (h) => [...h.documents].sort((a, b) => b.uploaded_at.localeCompare(a.uploaded_at))),
  async uploadDocument(slug, token, file) {
    if (file.type !== 'application/pdf' && !file.name.toLowerCase().endsWith('.pdf')) throw new ApiError(415, 'Upload a PDF file')
    // Stand-in for content_hash: name + size (the API hashes the bytes, AC-17).
    const hash = `${file.name}:${file.size}`
    const result = await mutate(slug, token, (h) => {
      const live = h.documents.find((d) => d.kind === 'policy_pdf' && (d.status === 'ready' || d.status === 'processing') && (d as HotelDocument & { hash?: string }).hash === hash)
      if (live) return { document: live, duplicate: true }
      const doc: HotelDocument & { hash: string } = {
        id: `${slug}-d-${crypto.randomUUID().slice(0, 8)}`,
        filename: file.name,
        kind: 'policy_pdf',
        version: Math.max(0, ...h.documents.filter((d) => d.kind === 'policy_pdf').map((d) => d.version)) + 1,
        status: 'processing',
        error: null,
        page_count: null,
        uploaded_at: new Date().toISOString(),
        hash,
      }
      h.documents.push(doc)
      return { document: doc, duplicate: false }
    }, (r) => [{ type: 'document', document: r.document }])
    if (!result.duplicate) {
      // Ingestion + coverage check finish a moment later (SPEC §7.1); a file with "fail" in its
      // name shows the failed path: the previous version stays live.
      setTimeout(() => {
        void mutate(slug, token, (h) => {
          const doc = h.documents.find((d) => d.id === result.document.id)!
          if (/fail/i.test(file.name)) {
            doc.status = 'failed'
            doc.error = 'No text could be extracted from this PDF (is it a scan?). The previous version is still live.'
            return doc
          }
          for (const d of h.documents) if (d.kind === 'policy_pdf' && d.status === 'ready') d.status = 'superseded'
          doc.status = 'ready'
          doc.page_count = Math.max(1, Math.round(file.size / 2500))
          const checked = new Date().toISOString()
          const keepMissing = (key: string) => (h.settings.slug === 'lakeview-retreat' ? ['pets', 'airport_transfer', 'quiet_hours'] : ['airport_transfer', 'quiet_hours']).includes(key)
          h.coverage = COVERAGE_QUESTIONS.map((q): CoverageItem => {
            const prev = h.coverage.find((c) => c.question_key === q.key)
            if (prev?.status === 'answered') return { ...prev, checked_at: checked }
            return { question_key: q.key, question: q.question, status: keepMissing(q.key) ? 'missing' : 'covered', manager_answer: null, checked_at: checked }
          })
          return doc
        }, (d) => [{ type: 'document', document: d }])
      }, 2500)
    }
    return result
  },
  getCoverage: (slug, token) => read(slug, token, (h) => h.coverage),
  saveCoverageAnswers: (slug, token, answers) =>
    mutate(slug, token, (h) => {
      answers.forEach(checkAnswer)
      const now = new Date().toISOString()
      for (const a of answers) {
        const c = h.coverage.find((x) => x.question_key === a.question_key)
        if (c && a.answer.trim()) Object.assign(c, { status: 'answered', manager_answer: a.answer.trim(), checked_at: now })
      }
      // BR-62: answers become the manager FAQ document, ingested like any other.
      const faq = h.documents.find((d) => d.kind === 'manager_faq' && d.status === 'ready')
      if (faq) faq.version += 1
      else h.documents.push({ id: `${slug}-faq`, filename: 'Manager FAQ', kind: 'manager_faq', version: 1, status: 'ready', error: null, page_count: null, uploaded_at: now })
      return h.coverage
    }),

  archiveDocument: (slug, token, id) =>
    mutate(
      slug,
      token,
      (h) => {
        const doc = h.documents.find((d) => d.id === id)
        if (!doc) throw new ApiError(404, 'Document not found', 'not_found')
        if (doc.status !== 'ready') throw new ApiError(409, 'Only a live document can be archived.', 'conflict')
        doc.status = 'superseded'
        return doc
      },
      (doc) => [{ type: 'document', document: doc }],
    ),

  getHousekeepingToday: (slug, token) => read(slug, token, (h) => housekeepingToday(h)),

  managerChat: (slug, token, message, history = []) =>
    read(slug, token, (h) => {
      history.forEach(checkTurn)
      return { reply: managerAnswer(h, message) }
    }),

  subscribeLive(slug, token, onEvent) {
    try {
      manager(db(), slug, token)
    } catch {
      return () => {}
    }
    return listen((s, e) => {
      if (s === slug) onEvent(e)
    })
  },
}

/** Read-only analytics answers for the manager agent tab (SPEC §5.10), from the mock data. */
function managerAnswer(h: MockHotel, message: string): string {
  const q = message.toLowerCase()
  const d = dashboard(h)
  const total = d.occupancy.booked + d.occupancy.available
  if (/occup/.test(q)) return `Tonight ${d.occupancy.booked} of ${total} rooms are booked (${total ? Math.round((100 * d.occupancy.booked) / total) : 0}%); ${d.occupancy.out_of_service} out of service.`
  if (/revenue|earn|income/.test(q)) {
    const month = d.date.slice(0, 7)
    const paise = h.bookings.filter((b) => b.check_in.startsWith(month) && b.status !== 'cancelled' && b.status !== 'no_show').reduce((a, b) => a + toPaise(b.price_total), 0)
    return `Booked revenue for stays starting this month: ₹${(paise / 100).toLocaleString('en-IN')} (room + extras, pay at hotel).`
  }
  if (/alert|hand-?off/.test(q)) return `${d.open_alerts.length} open alert(s): ${d.open_alerts.map((a) => a.summary).join(' ') || 'none'}`
  if (/extra|breakfast/.test(q)) {
    const counts = new Map<string, number>()
    for (const b of h.bookings) for (const e of b.extras) counts.set(e.name, (counts.get(e.name) ?? 0) + 1)
    return counts.size ? `Extras sold: ${[...counts].map(([n, c]) => `${n} on ${c} bookings`).join(', ')}.` : 'No extras sold yet.'
  }
  if (/arriv|check-?in/.test(q)) return `${d.arrivals.length} arrival(s) today: ${d.arrivals.map((b) => `${b.guest_name} (${b.room_number})`).join(', ') || 'none'}.`
  if (/depart|check-?out/.test(q)) return `${d.departures.length} departure(s) today.`
  return 'I can answer read-only questions about occupancy, revenue, arrivals, departures, alerts and extras sales. Changes go through the portal forms.'
}
