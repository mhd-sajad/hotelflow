/**
 * Types for every API call the web app makes (SPEC §8).
 * Quote/extra field names match `hotelflow/tools/contracts.py` (PR 6: ExtraLine, PriceQuote).
 *
 * Field names follow the database (SPEC §6) and the tool contracts (SPEC §5.9) so the Day 5
 * FastAPI responses can be typed with the same names. Conventions:
 * - Money is a decimal **string** in INR, e.g. "3500.00" (Pydantic serialises `Decimal` as a
 *   string; numeric(10,2) in the DB). The web app never adds money up itself: totals come from
 *   the API (BR-13, BR-71, BR-73).
 * - Dates are `YYYY-MM-DD` in hotel local time; timestamps are ISO-8601 UTC strings, shown in
 *   the hotel's time zone (BR-04).
 * - No request type carries `hotel_id`: the hotel comes from the URL slug or the manager's JWT
 *   (SEC-01).
 */

export type Money = string
export type IsoDate = string
export type IsoDateTime = string
export type Id = string

/**
 * The body that saves a `T`: `T` without its read-only fields. They are typed `never` rather than
 * only left out, so `{ ...loaded, status }` doesn't compile: the API answers 422 to unknown fields.
 */
export type Writable<T, ReadOnly extends keyof T> = Omit<T, ReadOnly> & { [K in ReadOnly]?: never }

// ---------- Public ----------

export interface HotelListItem {
  slug: string
  name: string
  city_or_type: string
  tagline: string
}

export interface RoomTypePublic {
  id: Id
  name: string
  capacity_adults: number
  capacity_children: number
  description: string // includes features (BR-60)
  nightly_price: Money
  image_url: string | null
}

/** GET /api/{hotel}/public: everything the guest page needs. */
export interface HotelPublic {
  slug: string
  name: string
  tagline: string
  timezone: string
  checkin_time: string // "HH:MM"
  checkout_time: string
  room_types: RoomTypePublic[]
}

// ---------- Extras (BR-70..BR-74, SPEC §6 `extras`, `booking_extras`) ----------

export type ExtraUnit = 'per_stay' | 'per_night' | 'per_guest_per_night'

export interface Extra {
  id: Id
  key: string // e.g. "breakfast", unique per hotel
  name: string
  description: string
  price: Money
  unit: ExtraUnit
  active: boolean
}

export type ExtraInput = Writable<Extra, 'id'>

/** One extra on a quote, a read-back or a booking (SPEC §5.9 `get_price_quote`, BR-73). */
export interface QuoteExtra {
  key: string
  name: string
  unit: ExtraUnit
  count: number // items (per_stay/per_night) or guests (per_guest_per_night)
  nights: number
  quantity: number // billed units = booking_extras.quantity
  unit_price: Money
  total_price: Money
}

/** Price breakdown: room + each extra (SPEC §5.9 `get_price_quote`). */
export interface PriceQuote {
  room_type: string
  nights: number
  nightly_price: Money | null // null when the price differs by night
  room_total: Money
  extras: QuoteExtra[]
  extras_total: Money
  price_total: Money // room_total + extras_total, computed by the API
  /** Change/extend read-backs: the booking's current total, for "was X, now Y". */
  previous_price_total?: Money | null
  currency: 'INR'
}

// ---------- Guest chat (POST /api/{hotel}/chat) ----------

export interface ChatRequest {
  conversation_id?: Id | null
  /** Fresh per message; the same id twice returns the same reply (SPEC §5.8, AC-15). */
  client_message_id: string
  message: string
}

export type PendingActionType = 'create' | 'change' | 'extend' | 'cancel'

/** The read-back of a pending action waiting for "yes" (BR-20, SPEC §5.8). */
export interface PendingActionView {
  type: PendingActionType
  reference: string | null // existing booking for change/extend/cancel
  // null when the action doesn't carry it (e.g. a cancel only names the reference)
  guest_name: string | null
  room_type: string | null
  check_in: IsoDate
  check_out: IsoDate
  adults: number | null
  children: number | null
  quote: PriceQuote | null // null for cancel
  expires_at: IsoDateTime // 10 minutes (SPEC §5.7)
}

export type BookingStatus = 'confirmed' | 'checked_in' | 'completed' | 'cancelled' | 'no_show'

/** Shown after `execute` succeeded (§11 confirmation card). */
export interface BookingConfirmation {
  action: PendingActionType
  reference: string
  status: BookingStatus
  guest_name: string
  room_type: string
  check_in: IsoDate
  check_out: IsoDate
  checkin_time: string
  checkout_time: string
  adults: number
  children: number
  nights: number
  room_total: Money
  extras: QuoteExtra[]
  extras_total: Money
  price_total: Money // room_total + extras, as stored in bookings.price_total (BR-13, AC-16)
  payment_status: 'pay_at_hotel'
}

/**
 * Reply to one guest message. SPEC §8 names only "reply + conversation id"; the other fields
 * are the structured UI hints proposed for the Day 5 API (see docs/decisions.md, 2026-12-14).
 */
export interface ChatResponse {
  conversation_id: Id
  message_id: Id | null
  reply: string
  /** Quick-reply chips, e.g. ["Yes", "No"] on a read-back. */
  quick_replies: string[]
  /** Room-type ids the agent suggested; the page shows their cards inside the chat. */
  suggested_room_type_ids: Id[]
  pending_action: PendingActionView | null
  booking: BookingConfirmation | null
  handoff: boolean
}

// ---------- Auth ----------

export interface LoginRequest {
  email: string
  password: string
}

export interface AuthSession {
  access_token: string
  token_type: 'bearer'
  hotel_slug: string
  role: 'manager' | 'housekeeping'
  email: string
}

export interface SignupRequest {
  email: string
  password: string
  hotel_name: string
  slug: string
  timezone: string
}

// ---------- Manager ----------

export interface HotelSettings {
  name: string
  slug: string
  timezone: string
  checkin_time: string // "HH:MM" (BR-02)
  checkout_time: string
  cancel_cutoff_h: number // BR-32
  max_advance_days: number // BR-15
  listed: boolean
}

export type SettingsUpdate = Writable<HotelSettings, 'slug' | 'timezone'>

export interface RoomType extends RoomTypePublic {
  room_count: number
}

export type RoomTypeInput = Writable<RoomTypePublic, 'id' | 'image_url'>

export type RoomStatus = 'ready' | 'out_of_service'

export interface Room {
  id: Id
  room_type_id: Id
  number: string
  floor: number
  status: RoomStatus
}

export type RoomInput = Writable<Room, 'id'>

export type GridState = 'free' | 'booked' | 'out_of_service'

/** GET /api/{hotel}/room-grid?date= (AC-13). */
export interface RoomGridTile {
  room_id: Id
  number: string
  floor: number
  room_type_id: Id
  room_type: string
  state: GridState
  booking_id: Id | null
  guest_name: string | null
}

export interface RoomGrid {
  date: IsoDate
  rooms: RoomGridTile[]
}

export type Channel = 'chat' | 'manager' | 'voice'

/** Manager list view: phone is masked (SEC-08). */
export interface Booking {
  id: Id
  reference: string
  room_id: Id
  room_number: string
  room_type: string
  guest_name: string
  phone_masked: string
  email: string | null
  check_in: IsoDate
  check_out: IsoDate
  adults: number
  children: number
  status: BookingStatus
  extras: QuoteExtra[]
  price_total: Money
  payment_status: 'pay_at_hotel'
  channel: Channel
  extends_booking_id: Id | null
  conversation_id: Id | null
  created_at: IsoDateTime
}

export interface BookingFilter {
  q?: string // reference or guest name
  status?: BookingStatus | ''
  from?: IsoDate // stays overlapping [from, to)
  to?: IsoDate
}

export type Outcome = 'booked' | 'changed' | 'cancelled' | 'info' | 'handed_off'

export interface ToolCallView {
  tool: string
  ok: boolean
  summary: string // one line, built from the tool log (BR-43)
  created_at: IsoDateTime
}

export interface TranscriptMessage {
  role: 'user' | 'assistant'
  content: string
  created_at: IsoDateTime
}

export interface ConversationSummary {
  id: Id
  channel: 'chat' | 'voice'
  status: 'active' | 'ended'
  started_at: IsoDateTime
  last_message_at: IsoDateTime
  guest_phone_masked: string | null
  summary: string | null
  outcome: Outcome | null
}

export interface ConversationDetail extends ConversationSummary {
  actions: ToolCallView[]
  transcript: TranscriptMessage[]
}

export type AlertStatus = 'open' | 'taken' | 'resolved'

export interface Alert {
  id: Id
  conversation_id: Id | null
  reason: string
  summary: string
  status: AlertStatus
  created_at: IsoDateTime
  /** The number the guest left for the call back (BR-41); full number, manager only. */
  callback_phone?: string | null
}

export interface DashboardData {
  date: IsoDate
  arrivals: Booking[]
  departures: Booking[]
  occupancy: { booked: number; available: number; out_of_service: number }
  open_alerts: Alert[]
  today: {
    chat_bookings: number
    cancellations: number
    handoffs: number
    pending_requests: number | null // P2 service requests; null until built
  }
  recent_conversations: ConversationSummary[]
  missing_info_count: number
}

export type DocumentStatus = 'uploaded' | 'processing' | 'ready' | 'failed' | 'superseded'

export interface HotelDocument {
  id: Id
  filename: string
  kind: 'policy_pdf' | 'manager_faq'
  version: number
  status: DocumentStatus
  error: string | null
  page_count: number | null
  uploaded_at: IsoDateTime
}

export interface UploadResult {
  document: HotelDocument
  /** Same content hash as a live document: the upload was skipped (AC-17). */
  duplicate: boolean
}

export type CoverageStatus = 'covered' | 'missing' | 'answered'

export interface CoverageItem {
  question_key: string
  question: string
  status: CoverageStatus
  manager_answer: string | null
  checked_at: IsoDateTime
}

export interface CoverageAnswer {
  question_key: string
  answer: string
}

export interface ManagerChatTurn {
  role: 'user' | 'assistant'
  content: string
}

export interface ManagerChatResponse {
  reply: string
}

// ---------- Housekeeping (read-only staff view, owner 15 Dec) ----------

export interface HousekeepingRoom {
  room_id: Id
  number: string
  floor: number
  room_type: string
  state: GridState
}

/** An arrival or departure by room number: no guest names or phones (SEC-08). */
export interface HousekeepingMove {
  room_number: string
  room_type: string
  status: BookingStatus
  adults: number
  children: number
}

export interface HousekeepingToday {
  date: IsoDate
  checkin_time: string
  checkout_time: string
  rooms: HousekeepingRoom[]
  departures: HousekeepingMove[]
  arrivals: HousekeepingMove[]
}

/** Pushed on WS /api/{hotel}/live. */
export type LiveEvent =
  | { type: 'booking'; booking: Booking }
  | { type: 'alert'; alert: Alert }
  | { type: 'conversation'; conversation: ConversationSummary }
  | { type: 'document'; document: HotelDocument }
  /** Made by the web app, never sent by the server: the live feed reconnected, reload. */
  | { type: 'resync' }

/** Error body. Tool errors use the closed code list of SPEC §5.9. */
export interface ApiErrorBody {
  code?: string
  message?: string
  detail?: unknown
}
