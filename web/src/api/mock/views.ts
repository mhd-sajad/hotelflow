/** Turn mock rows into the API response shapes (what the FastAPI routes will return). */
import { coversNight, hotelToday, overlaps } from '@/lib/dates'
import type {
  HousekeepingMove,
  HousekeepingToday,
  Booking,
  BookingFilter,
  ConversationDetail,
  ConversationSummary,
  DashboardData,
  RoomGrid,
  RoomType,
} from '../types'
import type { MockBooking, MockConversation, MockHotel } from './db'
import { maskPhone } from './phone'

export const ACTIVE = new Set(['confirmed', 'checked_in'])

export function bookingView(h: MockHotel, b: MockBooking): Booking {
  const room = h.rooms.find((r) => r.id === b.room_id)!
  const rt = h.room_types.find((t) => t.id === room.room_type_id)!
  const { phone, idempotency_key: _key, ...rest } = b
  return {
    ...rest,
    room_number: room.number,
    room_type: rt.name,
    phone_masked: maskPhone(phone),
    payment_status: 'pay_at_hotel',
  }
}

export function roomTypeView(h: MockHotel, id: string): RoomType {
  const rt = h.room_types.find((t) => t.id === id)!
  return { ...rt, room_count: h.rooms.filter((r) => r.room_type_id === id).length }
}

export function conversationSummary(c: MockConversation): ConversationSummary {
  return {
    id: c.id,
    channel: c.channel,
    status: c.status,
    started_at: c.started_at,
    last_message_at: c.last_message_at,
    guest_phone_masked: c.guest_phone ? maskPhone(c.guest_phone) : null,
    summary: c.summary,
    outcome: c.outcome,
  }
}

export function conversationDetail(c: MockConversation): ConversationDetail {
  return { ...conversationSummary(c), actions: c.actions, transcript: c.transcript }
}

/** BR-11: a room is taken for a night if an active booking covers it. */
export function roomGrid(h: MockHotel, date: string): RoomGrid {
  return {
    date,
    rooms: h.rooms
      .map((room) => {
        const rt = h.room_types.find((t) => t.id === room.room_type_id)!
        const b = h.bookings.find(
          (x) => x.room_id === room.id && ACTIVE.has(x.status) && coversNight(x.check_in, x.check_out, date),
        )
        return {
          room_id: room.id,
          number: room.number,
          floor: room.floor,
          room_type_id: rt.id,
          room_type: rt.name,
          state: room.status === 'out_of_service' ? 'out_of_service' : b ? 'booked' : 'free',
          booking_id: b?.id ?? null,
          guest_name: b?.guest_name ?? null,
        } as const
      })
      .sort((a, b) => a.number.localeCompare(b.number, 'en', { numeric: true })),
  }
}

export function filterBookings(h: MockHotel, f: BookingFilter): Booking[] {
  const q = f.q?.trim().toLowerCase()
  return h.bookings
    .filter((b) => !f.status || b.status === f.status)
    .filter((b) => !q || b.reference.toLowerCase().includes(q) || b.guest_name.toLowerCase().includes(q))
    .filter((b) => !f.from || !f.to || overlaps(b.check_in, b.check_out, f.from, f.to))
    .sort((a, b) => a.check_in.localeCompare(b.check_in))
    .map((b) => bookingView(h, b))
}

export function dashboard(h: MockHotel, now: Date = new Date()): DashboardData {
  const tz = h.settings.timezone
  const today = hotelToday(tz, now)
  const grid = roomGrid(h, today)
  const isToday = (iso: string) => hotelToday(tz, new Date(iso)) === today
  const todaysConvs = h.conversations.filter((c) => isToday(c.started_at))
  return {
    date: today,
    arrivals: h.bookings
      .filter((b) => b.check_in === today && (ACTIVE.has(b.status) || b.status === 'completed'))
      .map((b) => bookingView(h, b)),
    departures: h.bookings
      .filter((b) => b.check_out === today && b.status !== 'cancelled' && b.status !== 'no_show')
      .map((b) => bookingView(h, b)),
    occupancy: {
      booked: grid.rooms.filter((r) => r.state === 'booked').length,
      available: grid.rooms.filter((r) => r.state === 'free').length,
      out_of_service: grid.rooms.filter((r) => r.state === 'out_of_service').length,
    },
    open_alerts: h.alerts.filter((a) => a.status === 'open'),
    today: {
      chat_bookings: h.bookings.filter((b) => b.channel === 'chat' && isToday(b.created_at)).length,
      cancellations: todaysConvs.filter((c) => c.outcome === 'cancelled').length,
      handoffs: h.alerts.filter((a) => isToday(a.created_at)).length,
      pending_requests: null,
    },
    recent_conversations: [...h.conversations]
      .sort((a, b) => b.last_message_at.localeCompare(a.last_message_at))
      .slice(0, 6)
      .map(conversationSummary),
    missing_info_count: h.coverage.filter((c) => c.status === 'missing').length,
  }
}

/** Housekeeping read-only view: rooms and today's moves by room number, no guest details. */
export function housekeepingToday(h: MockHotel, now: Date = new Date()): HousekeepingToday {
  const d = dashboard(h, now)
  const grid = roomGrid(h, d.date)
  const move = (b: Booking): HousekeepingMove => ({
    room_number: b.room_number,
    room_type: b.room_type,
    status: b.status,
    adults: b.adults,
    children: b.children,
  })
  return {
    date: d.date,
    checkin_time: h.settings.checkin_time,
    checkout_time: h.settings.checkout_time,
    rooms: grid.rooms.map((r) => ({ room_id: r.room_id, number: r.number, floor: r.floor, room_type: r.room_type, state: r.state })),
    departures: d.departures.map(move),
    arrivals: d.arrivals.map(move),
  }
}
