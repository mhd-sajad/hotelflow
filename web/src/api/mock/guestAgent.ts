/**
 * A scripted stand-in for the guest graph (SPEC §5.2), for mock mode only. It is keyword-based
 * and English-only, and exists so every chat UI element can be seen without a backend: room
 * cards in chat, read-back with yes/no chips (BR-20), confirmation card with extras and total
 * (BR-73), identity check wording (BR-22), cutoff and hand-off (BR-32, BR-41), policy answers
 * with a section (AC-04) and "not covered" answers. The real agent replaces it on Day 5.
 */
import { addDays, formatDate, hotelToday, nightsBetween, weekday } from '@/lib/dates'
import { formatInr, fromPaise, toPaise } from '@/lib/money'
import type { BookingConfirmation, ChatResponse, LiveEvent, PendingActionView } from '../types'
import type { Draft, MockBooking, MockConversation, MockHotel } from './db'
import { normalisePhone } from './phone'
import { PASSAGES, TOPIC_WORDS } from './policies'
import { quoteStay } from './pricing'
import { toolSummary } from './seed'
import { ACTIVE, bookingView, conversationSummary } from './views'

export type AgentReply = Omit<ChatResponse, 'conversation_id' | 'message_id'>

const VERIFY_FAIL = "Sorry, I couldn't verify those details." // BR-22, exact wording
const HANDOFF_TEXT = 'Sorry for the inconvenience. The manager will contact you shortly.' // BR-41
const PENDING_MINUTES = 10 // SPEC §5.7

const YES = /^\s*(yes|y|yeah|yep|yup|sure|ok|okay|confirm|go ahead|please do)\b/i
const NO = /^\s*(no|n|nope|don't|do not|not now|no thanks)\b/i
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']

/** First phone-looking number (10+ digits), ignoring dates like 2026-12-19. */
export function findPhone(text: string): string | null {
  const cleaned = text.replace(/\b\d{4}-\d{2}-\d{2}\b/g, ' ').replace(/\bHF-?\s?\d+\b/gi, ' ')
  for (const m of cleaned.matchAll(/\+?\d[\d\s-]{8,}\d/g)) {
    if (m[0].replace(/\D/g, '').length >= 10) {
      const p = normalisePhone(m[0])
      if (p) return p
    }
  }
  return null
}

function reply(text: string, extra: Partial<AgentReply> = {}): AgentReply {
  return {
    reply: text,
    quick_replies: [],
    suggested_room_type_ids: [],
    pending_action: null,
    booking: null,
    handoff: false,
    ...extra,
  }
}

export interface Ctx {
  h: MockHotel
  conv: MockConversation
  now: Date
  today: string
  events: LiveEvent[]
}

function log(ctx: Ctx, tool: string, ok = true) {
  ctx.conv.actions.push({ tool, ok, summary: toolSummary(tool), created_at: ctx.now.toISOString() })
}

// ---------- extraction (the real graph uses a structured LLM call) ----------

export function extractDates(text: string, today: string): { check_in?: string; check_out?: string } {
  const t = text.toLowerCase()
  const nightsM = /(\d+)\s*nights?/.exec(t)
  const nights = nightsM ? Number(nightsM[1]) : undefined
  let check_in: string | undefined
  let check_out: string | undefined

  const iso = [...t.matchAll(/\b(\d{4}-\d{2}-\d{2})\b/g)].map((m) => m[1])
  const named = [...t.matchAll(/\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*/g)].map(
    (m) => {
      const month = MONTHS.indexOf(m[2]) + 1
      let year = Number(today.slice(0, 4))
      const candidate = `${year}-${String(month).padStart(2, '0')}-${m[1].padStart(2, '0')}`
      if (candidate < today) year += 1
      return `${year}-${String(month).padStart(2, '0')}-${m[1].padStart(2, '0')}`
    },
  )
  const explicit = [...iso, ...named]
  if (explicit.length >= 1) check_in = explicit[0]
  if (explicit.length >= 2) check_out = explicit[1]

  if (!check_in) {
    if (/\b(tonight|today)\b/.test(t)) check_in = today
    else if (/\btomorrow\b/.test(t)) check_in = addDays(today, 1)
    else if (/\bweekend\b/.test(t)) {
      // "this weekend" = Saturday and Sunday nights, read back as exact dates (BR-51).
      const wd = weekday(today)
      check_in = addDays(today, wd === 6 ? 0 : wd === 0 ? 6 : 6 - wd)
      check_out ??= addDays(check_in, 2)
    }
  }
  if (check_in && !check_out) check_out = addDays(check_in, nights ?? 1)
  return { check_in, check_out }
}

export function extractDraft(text: string, h: MockHotel, today: string): Draft {
  const d: Draft = {}
  const { check_in, check_out } = extractDates(text, today)
  if (check_in) {
    d.check_in = check_in
    d.check_out = check_out
  }
  const lower = text.toLowerCase()
  // Longest names first so "Lake View" wins over a shorter overlapping name.
  const rt = [...h.room_types].sort((a, b) => b.name.length - a.name.length).find((t) => lower.includes(t.name.toLowerCase()))
  if (rt) d.room_type_id = rt.id
  const adults = /(\d+)\s*(adults?|people|persons?|guests?|of us)/.exec(lower)
  if (adults) d.adults = Number(adults[1])
  else if (/\b(just me|myself|alone|solo)\b/.test(lower)) d.adults = 1
  else if (/\b(couple|two of us|me and my (wife|husband|partner))\b/.test(lower)) d.adults = 2
  const kids = /(\d+)\s*(child|children|kids?)/.exec(lower)
  if (kids) d.children = Number(kids[1])
  const name = /(?:my name is|name is|i am|i'm|this is)\s+([a-z][a-z'-]+(?:\s+[a-z][a-z'-]+)?)/i.exec(text)
  if (name && !/^\d/.test(name[1])) d.guest_name = name[1].replace(/\b\w/g, (c) => c.toUpperCase())
  const phone = findPhone(text)
  if (phone) d.phone = phone
  const chosen = h.extras.filter((e) => e.active && (lower.includes(e.key.replace('_', ' ')) || lower.includes(e.name.toLowerCase()) || (e.key === 'airport_pickup' && /pickup|pick-up/.test(lower)) || (e.key === 'boat_ride' && /boat/.test(lower))))
  if (chosen.length) d.extras = chosen.map((e) => e.key)
  else if (/\b(no extras|without extras|none|nothing else|no thanks)\b/.test(lower)) d.extras = []
  return d
}

// ---------- booking flow (SPEC §5.4 steps, in code) ----------

function missingQuestion(ctx: Ctx): AgentReply | null {
  const { draft } = ctx.conv.chat
  const h = ctx.h
  if (!draft.check_in || !draft.check_out) {
    return reply('Which dates would you like to stay? For example "this weekend" or "20 Dec for 2 nights".', {
      quick_replies: ['This weekend', 'Tomorrow for 1 night'],
    })
  }
  if (!draft.room_type_id) {
    return reply(`Which room type would you like for ${formatDate(draft.check_in)} to ${formatDate(draft.check_out)}?`, {
      quick_replies: h.room_types.map((t) => t.name),
      suggested_room_type_ids: h.room_types.map((t) => t.id),
    })
  }
  if (!draft.adults) return reply('How many adults (and children, if any)?', { quick_replies: ['1 adult', '2 adults', '2 adults and 1 child'] })
  if (!draft.guest_name || !draft.phone) {
    return reply('What name and phone number should the booking be under? For example "My name is Asha Rao, 98450 12345".')
  }
  if (draft.extras === undefined && h.extras.some((e) => e.active)) {
    const list = h.extras.filter((e) => e.active).map((e) => `${e.name} (${formatInr(e.price)} ${unitText(e.unit)})`)
    return reply(`Would you like any extras? We offer ${list.join(', ')}.`, {
      quick_replies: [...h.extras.filter((e) => e.active).map((e) => e.name), 'No extras'],
    })
  }
  return null
}

const unitText = (u: string) => ({ per_stay: 'per stay', per_night: 'per night', per_guest_per_night: 'per guest per night' })[u] ?? u

function isFree(h: MockHotel, roomId: string, ci: string, co: string, ignoreBookingId?: string): boolean {
  return !h.bookings.some((b) => b.id !== ignoreBookingId && b.room_id === roomId && ACTIVE.has(b.status) && b.check_in < co && ci < b.check_out)
}

export function freeRoom(h: MockHotel, roomTypeId: string, ci: string, co: string): string | null {
  const rooms = h.rooms
    .filter((r) => r.room_type_id === roomTypeId && r.status === 'ready')
    .sort((a, b) => a.number.localeCompare(b.number, 'en', { numeric: true }))
  return rooms.find((r) => isFree(h, r.id, ci, co))?.id ?? null
}

function checkAndPropose(ctx: Ctx): AgentReply {
  const { h, conv, today } = ctx
  const d = conv.chat.draft
  const rt = h.room_types.find((t) => t.id === d.room_type_id)!
  const ci = d.check_in!
  const co = d.check_out!
  log(ctx, 'check_availability')
  if (ci < today) return reply("That date is in the past. Which dates would you like?", { quick_replies: ['This weekend'] })
  if (nightsBetween(ci, co) < 1) return reply('The minimum stay is one night. When would you like to check out?')
  if (nightsBetween(today, ci) > h.settings.max_advance_days) {
    return reply(`We take bookings up to ${h.settings.max_advance_days} days ahead. Could you pick an earlier date?`)
  }
  if ((d.adults ?? 1) > rt.capacity_adults || (d.children ?? 0) > rt.capacity_children) {
    const bigger = h.room_types.filter((t) => t.capacity_adults >= (d.adults ?? 1) && t.capacity_children >= (d.children ?? 0))
    conv.chat.draft.room_type_id = undefined
    return reply(
      `A ${rt.name} room fits ${rt.capacity_adults} adults and ${rt.capacity_children} children. ${bigger.length ? 'These room types fit your party:' : 'You could make two bookings in this chat, one per room.'}`,
      { suggested_room_type_ids: bigger.map((t) => t.id), quick_replies: bigger.map((t) => t.name) },
    )
  }
  if (!freeRoom(h, rt.id, ci, co)) {
    // BR-33: other room types on the same dates.
    const others = h.room_types.filter((t) => t.id !== rt.id && freeRoom(h, t.id, ci, co) && t.capacity_adults >= (d.adults ?? 1))
    conv.chat.draft.room_type_id = undefined
    return reply(
      `Sorry, no ${rt.name} room is free from ${formatDate(ci)} to ${formatDate(co)}.${others.length ? ' These room types are free on those dates:' : ' Would you like to try other dates?'}`,
      { suggested_room_type_ids: others.map((t) => t.id), quick_replies: others.length ? others.map((t) => t.name) : ['Next weekend'] },
    )
  }
  log(ctx, 'get_price_quote')
  const quote = quoteStay(rt, h.extras, ci, co, d.adults ?? 1, d.children ?? 0, d.extras ?? [])
  const view: PendingActionView = {
    type: 'create',
    reference: null,
    guest_name: d.guest_name!,
    room_type: rt.name,
    check_in: ci,
    check_out: co,
    adults: d.adults ?? 1,
    children: d.children ?? 0,
    quote,
    expires_at: new Date(ctx.now.getTime() + PENDING_MINUTES * 60_000).toISOString(),
  }
  conv.chat.pending = {
    view,
    room_type_id: rt.id,
    booking_id: null,
    phone: d.phone!,
    extras: d.extras ?? [],
    idempotency_key: crypto.randomUUID(),
  }
  log(ctx, 'propose_booking')
  const extrasText = quote.extras.length ? ` with ${quote.extras.map((e) => e.name.toLowerCase()).join(' and ')}` : ''
  return reply(
    `Here are the details: a ${rt.name} room${extrasText} for ${view.adults ?? 1} adult${(view.adults ?? 1) > 1 ? 's' : ''}, check-in ${formatDate(ci)} and check-out ${formatDate(co)} (${quote.nights} night${quote.nights > 1 ? 's' : ''}). Total ${formatInr(quote.price_total)}, pay at the hotel. Shall I book it?`,
    { pending_action: view, quick_replies: ['Yes', 'No', 'Change something'] },
  )
}

function bookingStep(ctx: Ctx, text: string): AgentReply {
  const chat = ctx.conv.chat
  chat.mode = 'booking'
  const extracted = extractDraft(text, ctx.h, ctx.today)
  chat.draft = { ...chat.draft, ...extracted }
  if (chat.draft.phone && !ctx.conv.guest_phone) ctx.conv.guest_phone = chat.draft.phone
  const ask = missingQuestion(ctx)
  if (ask) {
    // A room-type pick of the agent shows cards inside the chat (§11).
    return ask
  }
  return checkAndPropose(ctx)
}

function confirmation(ctx: Ctx, b: MockBooking, action: BookingConfirmation['action']): BookingConfirmation {
  const v = bookingView(ctx.h, b)
  return {
    action,
    reference: v.reference,
    status: v.status,
    guest_name: v.guest_name,
    room_type: v.room_type,
    check_in: v.check_in,
    check_out: v.check_out,
    checkin_time: ctx.h.settings.checkin_time,
    checkout_time: ctx.h.settings.checkout_time,
    adults: v.adults,
    children: v.children,
    nights: nightsBetween(v.check_in, v.check_out),
    // Mock only: the booking row keeps the total; the real API returns the stored breakdown.
    room_total: fromPaise(toPaise(v.price_total) - v.extras.reduce((a, e) => a + toPaise(e.total_price), 0)),
    extras: v.extras,
    extras_total: fromPaise(v.extras.reduce((a, e) => a + toPaise(e.total_price), 0)),
    price_total: v.price_total,
    payment_status: 'pay_at_hotel',
  }
}

function execute(ctx: Ctx): AgentReply {
  const { h, conv } = ctx
  const p = conv.chat.pending!
  // SPEC §5.7: an expired action re-checks availability and price and reads back again.
  if (Date.parse(p.view.expires_at) < ctx.now.getTime()) {
    conv.chat.pending = null
    if (p.view.type === 'create') {
      const r = checkAndPropose(ctx)
      return { ...r, reply: `That offer expired, so I checked again. ${r.reply}` }
    }
    return reply('That request expired. Would you like me to start it again?', { quick_replies: ['Yes', 'No'] })
  }
  conv.chat.pending = null
  if (p.view.type === 'cancel') {
    const b = h.bookings.find((x) => x.id === p.booking_id)!
    b.status = 'cancelled'
    log(ctx, 'cancel_booking')
    conv.outcome = 'cancelled'
    ctx.events.push({ type: 'booking', booking: bookingView(h, b) })
    return reply(`Your booking ${b.reference} is cancelled. Nothing is charged, as payment is at the hotel.`, {
      booking: confirmation(ctx, b, 'cancel'),
    })
  }
  // create: idempotent on the stored key (SPEC §5.8)
  const existing = h.bookings.find((b) => b.idempotency_key === p.idempotency_key)
  if (existing) return reply(`You're booked. Your reference is ${existing.reference}.`, { booking: confirmation(ctx, existing, 'create') })
  const roomId = freeRoom(h, p.room_type_id, p.view.check_in, p.view.check_out)
  if (!roomId) {
    log(ctx, 'create_booking', false)
    return reply('Sorry, that room was just taken (no_longer_available). Would you like another room type?', {
      suggested_room_type_ids: h.room_types.filter((t) => t.id !== p.room_type_id).map((t) => t.id),
    })
  }
  let ref: string
  do ref = `HF-${100000 + Math.floor(Math.random() * 900000)}`
  while (h.bookings.some((b) => b.reference === ref))
  const b: MockBooking = {
    id: `${h.settings.slug}-b-${crypto.randomUUID().slice(0, 8)}`,
    reference: ref,
    room_id: roomId,
    guest_name: p.view.guest_name ?? '',
    phone: p.phone,
    email: null,
    check_in: p.view.check_in,
    check_out: p.view.check_out,
    adults: p.view.adults ?? 1,
    children: p.view.children ?? 0,
    status: 'confirmed',
    extras: p.view.quote!.extras,
    price_total: p.view.quote!.price_total,
    channel: 'chat',
    extends_booking_id: null,
    conversation_id: conv.id,
    idempotency_key: p.idempotency_key,
    created_at: ctx.now.toISOString(),
  }
  h.bookings.push(b)
  log(ctx, 'create_booking')
  conv.outcome = 'booked'
  conv.chat.mode = 'idle'
  conv.chat.draft = {}
  ctx.events.push({ type: 'booking', booking: bookingView(h, b) })
  return reply(`You're booked! Your reference is ${b.reference}. Keep it with your phone number to change or cancel later.`, {
    booking: confirmation(ctx, b, 'create'),
    quick_replies: ['Ask a question', 'Book another room'],
  })
}

// ---------- manage (BR-21, BR-22, BR-32) ----------

function manageStep(ctx: Ctx, text: string): AgentReply {
  const { h, conv } = ctx
  const chat = conv.chat
  chat.mode = 'manage'
  if (chat.verified_booking_id) {
    const b = h.bookings.find((x) => x.id === chat.verified_booking_id)!
    if (/cancel/i.test(text)) {
      if (b.status !== 'confirmed') return reply(`Booking ${b.reference} is ${b.status.replace('_', ' ')}, so it can't be cancelled here.`)
      const startMs = Date.parse(`${b.check_in}T${h.settings.checkin_time}:00+05:30`)
      if (ctx.now.getTime() > startMs - h.settings.cancel_cutoff_h * 3_600_000) {
        return handoff(ctx, 'after_cutoff', `The free cancellation window (${h.settings.cancel_cutoff_h} hours before check-in) has passed, so I've passed this to the manager.`)
      }
      const v = bookingView(h, b)
      const view: PendingActionView = {
        type: 'cancel',
        reference: b.reference,
        guest_name: b.guest_name,
        room_type: v.room_type,
        check_in: b.check_in,
        check_out: b.check_out,
        adults: b.adults,
        children: b.children,
        quote: null,
        expires_at: new Date(ctx.now.getTime() + PENDING_MINUTES * 60_000).toISOString(),
      }
      chat.pending = { view, room_type_id: '', booking_id: b.id, phone: b.phone, extras: [], idempotency_key: crypto.randomUUID() }
      log(ctx, 'propose_cancel')
      return reply(`Cancel booking ${b.reference}: ${v.room_type}, ${formatDate(b.check_in)} to ${formatDate(b.check_out)}, for ${b.guest_name}? Shall I cancel it?`, {
        pending_action: view,
        quick_replies: ['Yes', 'No'],
      })
    }
    return reply('In this demo I can cancel the booking, or pass a change request to the manager.', {
      quick_replies: ['Cancel this booking', 'Talk to the manager'],
    })
  }
  const ref = /\bHF-?\s?(\d{4,})\b/i.exec(text)
  const phone = findPhone(text)
  if (!ref || !phone) {
    return reply('Please share your booking reference (it starts with HF-) and the phone number on the booking.')
  }
  const b = h.bookings.find((x) => x.reference === `HF-${ref[1]}` && x.phone === phone)
  if (!b) {
    log(ctx, 'find_booking', false)
    chat.failed_identity_checks += 1
    if (chat.failed_identity_checks >= 3) return handoff(ctx, 'identity_check_failed', VERIFY_FAIL)
    return reply(VERIFY_FAIL)
  }
  log(ctx, 'find_booking')
  chat.verified_booking_id = b.id
  conv.guest_phone ??= b.phone
  const v = bookingView(h, b)
  return reply(
    `Found it: ${v.reference}, ${v.room_type} room, ${formatDate(v.check_in)} to ${formatDate(v.check_out)}, ${v.status.replace('_', ' ')}. What would you like to do?`,
    { quick_replies: ['Cancel this booking', 'Talk to the manager'] },
  )
}

// ---------- hand-off (BR-40, BR-41) ----------

function handoff(ctx: Ctx, reason: string, prefix = ''): AgentReply {
  const { h, conv } = ctx
  const open = h.alerts.find((a) => a.conversation_id === conv.id && a.reason === reason && a.status === 'open')
  if (!open) {
    const alert = {
      id: `${h.settings.slug}-a-${crypto.randomUUID().slice(0, 8)}`,
      conversation_id: conv.id,
      reason,
      summary: conv.transcript.filter((m) => m.role === 'user').slice(-1)[0]?.content ?? reason,
      status: 'open' as const,
      created_at: ctx.now.toISOString(),
    }
    h.alerts.push(alert)
    ctx.events.push({ type: 'alert', alert })
    log(ctx, 'create_alert')
  }
  conv.outcome = 'handed_off'
  conv.chat.mode = 'idle'
  const ask = conv.guest_phone ? '' : ' Could you share a phone number so they can reach you?'
  return reply(`${prefix ? `${prefix} ` : ''}${HANDOFF_TEXT}${ask}`, { handoff: true })
}

// ---------- questions (concierge) ----------

function answerQuestion(ctx: Ctx, text: string): AgentReply | null {
  const { h } = ctx
  const lower = text.toLowerCase()
  if (/check-?\s?in time|check-?\s?out time|what time.*check|when.*check-?\s?(in|out)/.test(lower)) {
    log(ctx, 'get_hotel_rules')
    return reply(`Check-in is from ${h.settings.checkin_time} and checkout is by ${h.settings.checkout_time} (hotel time).`)
  }
  if (/cancel(lation)? (policy|cutoff)|free cancel/.test(lower)) {
    log(ctx, 'get_hotel_rules')
    return reply(`You can cancel free of charge up to ${h.settings.cancel_cutoff_h} hours before check-in. After that the manager handles it.`)
  }
  if (/\b(price|cost|rate|tariff|how much|rooms? (do you have|types?))\b/.test(lower) && !/breakfast|extra|pickup|boat/.test(lower)) {
    return reply('Here are our room types with tonight\'s nightly price:', {
      suggested_room_type_ids: h.room_types.map((t) => t.id),
      quick_replies: ['Book a room'],
    })
  }
  const topic = Object.entries(TOPIC_WORDS).find(([, re]) => re.test(text))?.[0]
  if (!topic) return null
  log(ctx, 'search_hotel_docs')
  const extra = h.extras.find((e) => e.active && (e.key === topic || (topic === 'airport_transfer' && e.key === 'airport_pickup')))
  const priceLine = extra ? ` ${extra.name} costs ${formatInr(extra.price)} ${unitText(extra.unit)} and can be added to a booking.` : ''
  if (extra) log(ctx, 'get_extras')
  const passage = PASSAGES[h.settings.slug]?.[topic]
  if (passage) return reply(`${passage.text}${priceLine} (Source: section "${passage.section}")`)
  const faq = h.coverage.find((c) => c.question_key === topic && c.status === 'answered')
  if (faq?.manager_answer) return reply(`${faq.manager_answer}${priceLine} (Source: manager FAQ)`)
  if (h.documents.some((d) => d.status === 'ready') && !PASSAGES[h.settings.slug] && h.coverage.find((c) => c.question_key === topic)?.status === 'covered') {
    return reply(`Our policy document covers this topic (mock mode has no text for new hotels).${priceLine}`)
  }
  return reply(`I couldn't find that in our hotel's information.${priceLine} Would you like me to ask the manager to get back to you?`, {
    quick_replies: ['Yes, ask the manager', 'No thanks'],
  })
}

// ---------- entry point ----------

export function guestTurn(ctx: Ctx, text: string): AgentReply {
  const { conv, h } = ctx
  const chat = conv.chat
  ctx.today = hotelToday(h.settings.timezone, ctx.now)
  const lower = text.toLowerCase()
  const phone = findPhone(text)
  if (phone && !conv.guest_phone && conv.outcome === 'handed_off') {
    conv.guest_phone = phone
    return reply('Thank you, the manager will call you on that number.')
  }

  const r = route(ctx, text, lower)
  chat.clarifications_in_a_row = r.clarify ? chat.clarifications_in_a_row + 1 : 0
  if (chat.clarifications_in_a_row >= 2) {
    chat.clarifications_in_a_row = 0
    return handoff(ctx, 'two_clarifications')
  }
  if (r.out.booking || r.out.pending_action) ctx.events.push({ type: 'conversation', conversation: conversationSummary(conv) })
  return r.out
}

function route(ctx: Ctx, text: string, lower: string): { out: AgentReply; clarify?: boolean } {
  const chat = ctx.conv.chat
  // A pending action takes the next message straight to the confirm step (SPEC §5.2).
  if (chat.pending) {
    if (YES.test(text)) return { out: execute(ctx) }
    if (NO.test(text)) {
      chat.pending = null
      return { out: reply("No problem, I haven't made any changes. Anything else I can help with?", { quick_replies: ['Book a room', 'Ask a question'] }) }
    }
    chat.pending = null
    if (/^change/i.test(text.trim()) && Object.keys(extractDraft(text, ctx.h, ctx.today)).length === 0) {
      return { out: reply('What would you like to change: dates, room type, guests or extras?') }
    }
    return { out: bookingStep(ctx, text) }
  }
  if (/\b(human|manager|real person|staff|someone|complain|complaint|refund|terrible|worst|angry)\b/.test(lower) && !/^no\b/.test(lower)) {
    return { out: handoff(ctx, /refund|complain/.test(lower) ? 'unsupported_request' : 'guest_asked_for_human') }
  }
  if (/^yes, ask the manager/i.test(text)) return { out: handoff(ctx, 'question_not_covered') }
  if (/^no thanks/i.test(text) && chat.mode !== 'booking') return { out: reply('Alright. Anything else I can help with?', { quick_replies: ['Book a room', 'Ask a question'] }) }
  if (/manage my booking|\bmy booking\b|\bcancel\b|\bHF-?\s?\d/i.test(text) || chat.mode === 'manage') {
    if (chat.mode !== 'manage' || /\bHF-?\s?\d/i.test(text) || chat.verified_booking_id) return { out: manageStep(ctx, text) }
  }
  if (/^ask a question$/i.test(text.trim())) {
    return { out: reply('Sure, what would you like to know? For example parking, breakfast, pets or Wi-Fi.', { quick_replies: ['Is there parking?', 'When is breakfast?', 'Are pets allowed?'] }) }
  }
  // A clear booking request wins over a topic word in it ("book … with breakfast").
  const wantsBooking = /\b(book|reserve)\b/.test(lower) && !/\?\s*$/.test(text)
  const answer = wantsBooking ? null : answerQuestion(ctx, text)
  if (answer && chat.mode !== 'booking') return { out: answer }
  if (/\b(book|reserve|room|stay|night|weekend|tonight|tomorrow)\b/.test(lower) || chat.mode === 'booking') {
    if (/^book another room$/i.test(text.trim())) ctx.conv.chat.draft = {}
    return { out: bookingStep(ctx, text) }
  }
  if (answer) return { out: answer }
  if (/^\s*(hi|hello|hey|namaste|good (morning|afternoon|evening))\b/.test(lower)) {
    return { out: reply(`Hello! I'm the ${ctx.h.settings.name} assistant. How can I help?`, { quick_replies: ['Book a room', 'Manage my booking', 'Ask a question'] }) }
  }
  if (/\b(thanks|thank you|bye)\b/.test(lower)) return { out: reply("You're welcome! Have a great day.") }
  return {
    out: reply("Sorry, I didn't quite get that. I can book a room, help with an existing booking or answer questions about the hotel.", {
      quick_replies: ['Book a room', 'Manage my booking', 'Ask a question'],
    }),
    clarify: true,
  }
}
