import type { BookingStatus } from '@/api'

/** "asked_for_human" → "Asked for human" (alert reasons, sentence case). */
export const reasonText = (r: string) => {
  const t = r.replace(/_/g, ' ').trim()
  return t.charAt(0).toUpperCase() + t.slice(1)
}

/** "1 child", "2 children", "1 page": counts with the right noun (Day 6 QA). */
export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}

/** Party size as a phrase: "2 adults", "1 adult, 1 child". */
export function partyText(adults: number, children: number): string {
  return plural(adults, 'adult') + (children ? `, ${plural(children, 'child', 'children')}` : '')
}

/** A phone number to show and dial: "+91 98450 12345" for Indian mobiles, else as stored. */
export function phoneText(phone: string): string {
  const m = /^\+91(\d{5})(\d{5})$/.exec(phone)
  return m ? `+91 ${m[1]} ${m[2]}` : phone
}

/**
 * How soon a hand-off alert needs the front desk (owner, UI refinement 16 Dec). Worked out in
 * the UI from the alert's existing `reason` (BR-40 triggers); the API is unchanged. Any reason
 * not listed here (a new trigger, an old row) counts as "needs action", never as information.
 */
export type AlertLevel = 'urgent' | 'action' | 'info'

const ALERT_LEVELS: Record<string, AlertLevel> = {
  asked_for_human: 'urgent',
  frustrated: 'urgent',
  agent_error: 'urgent',
  unsupported_request: 'action',
  after_cutoff: 'action',
  identity_check_failed: 'action',
  clarification_loop: 'action',
  hotel_full: 'info',
}

export function alertLevel(reason: string): AlertLevel {
  return Object.hasOwn(ALERT_LEVELS, reason) ? ALERT_LEVELS[reason] : 'action'
}

export const ALERT_LEVEL_TEXT: Record<AlertLevel, string> = {
  urgent: 'Urgent',
  action: 'Needs action',
  info: 'For information',
}

/** Sort key: urgent first, then needs action, then information. */
export const ALERT_LEVEL_ORDER: Record<AlertLevel, number> = { urgent: 0, action: 1, info: 2 }

const BOOKING_LABEL: Record<BookingStatus, string> = {
  confirmed: 'Confirmed',
  checked_in: 'Checked in',
  completed: 'Checked out',
  cancelled: 'Cancelled',
  no_show: 'No-show',
}
/** Booking status as a sentence-case word for badges and filters. */
export const bookingStatusText = (s: BookingStatus) => BOOKING_LABEL[s]
