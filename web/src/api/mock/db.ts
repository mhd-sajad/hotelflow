/**
 * The mock "database": one JSON object in localStorage, shared by every tab of the same
 * browser, plus a BroadcastChannel so a booking made in the guest tab turns its room red in the
 * manager tab (AC-13 demo without a backend). Falls back to memory where neither exists (tests).
 */
import type {
  Alert,
  BookingStatus,
  Channel,
  ConversationSummary,
  CoverageItem,
  Extra,
  HotelDocument,
  HotelSettings,
  LiveEvent,
  PendingActionView,
  QuoteExtra,
  Room,
  RoomTypePublic,
  ToolCallView,
  TranscriptMessage,
  ChatResponse,
} from '../types'

export interface MockBooking {
  id: string
  reference: string
  room_id: string
  guest_name: string
  phone: string // normalised; only ever sent out masked
  email: string | null
  check_in: string
  check_out: string
  adults: number
  children: number
  status: BookingStatus
  extras: QuoteExtra[]
  price_total: string
  channel: Channel
  extends_booking_id: string | null
  conversation_id: string | null
  idempotency_key: string
  created_at: string
}

export interface Draft {
  check_in?: string
  check_out?: string
  room_type_id?: string
  adults?: number
  children?: number
  guest_name?: string
  phone?: string
  extras?: string[] // extra keys
}

export interface PendingAction {
  view: PendingActionView
  room_type_id: string
  booking_id: string | null
  phone: string
  extras: string[]
  idempotency_key: string
}

export interface ChatState {
  mode: 'idle' | 'booking' | 'manage' | 'handoff_offer'
  draft: Draft
  pending: PendingAction | null
  verified_booking_id: string | null
  failed_identity_checks: number
  clarifications_in_a_row: number
  /** client_message_id → the reply already given (SPEC §5.8 dedupe). */
  replies: Record<string, ChatResponse>
}

export interface MockConversation extends Omit<ConversationSummary, 'guest_phone_masked'> {
  guest_phone: string | null
  actions: ToolCallView[]
  transcript: TranscriptMessage[]
  chat: ChatState
}

export interface MockHotel {
  settings: HotelSettings
  tagline: string
  city_or_type: string
  room_types: RoomTypePublic[]
  rooms: Room[]
  extras: Extra[]
  bookings: MockBooking[]
  conversations: MockConversation[]
  alerts: Alert[]
  documents: HotelDocument[]
  coverage: CoverageItem[]
  users: { email: string; password: string }[]
}

export interface MockDb {
  version: number
  seeded_on: string // UTC date the demo data was generated for
  hotels: Record<string, MockHotel>
}

export const DB_VERSION = 2 // 2: room photos replace generated art
const KEY = 'hotelflow-mock-db'
const CHANNEL = 'hotelflow-mock-live'

let memory: MockDb | null = null
const hasStorage = typeof localStorage !== 'undefined'

export function loadDb(seed: () => MockDb): MockDb {
  if (hasStorage) {
    const raw = localStorage.getItem(KEY)
    if (raw) {
      try {
        const db = JSON.parse(raw) as MockDb
        // Regenerate each day so "today" always has arrivals, departures and in-house guests.
        if (db.version === DB_VERSION && db.seeded_on === new Date().toISOString().slice(0, 10)) {
          return db
        }
      } catch {
        // fall through to a fresh seed
      }
    }
    const db = seed()
    saveDb(db)
    return db
  }
  memory ??= seed()
  return memory
}

export function saveDb(db: MockDb): void {
  if (hasStorage) localStorage.setItem(KEY, JSON.stringify(db))
  else memory = db
}

export function resetDb(): void {
  if (hasStorage) localStorage.removeItem(KEY)
  memory = null
}

// ---------- live events ----------

type Listener = (slug: string, e: LiveEvent) => void
const listeners = new Set<Listener>()
const channel = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel(CHANNEL) : null
// Node (tests) has BroadcastChannel too; don't let it keep the process alive.
;(channel as unknown as { unref?: () => void } | null)?.unref?.()

channel?.addEventListener('message', (m: MessageEvent<{ slug: string; event: LiveEvent }>) => {
  for (const l of listeners) l(m.data.slug, m.data.event)
})

export function emit(slug: string, event: LiveEvent): void {
  for (const l of listeners) l(slug, event)
  channel?.postMessage({ slug, event })
}

export function listen(l: Listener): () => void {
  listeners.add(l)
  return () => listeners.delete(l)
}
