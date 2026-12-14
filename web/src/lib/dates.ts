/**
 * Date helpers. Stay dates are `YYYY-MM-DD` in hotel local time; timestamps are UTC ISO strings
 * shown in the hotel's time zone (BR-04). Plain-date maths is done in UTC so it never shifts.
 */

/** Today's date in the hotel's time zone (BR-51). */
export function hotelToday(timezone: string, now: Date = new Date()): string {
  // en-CA formats as YYYY-MM-DD.
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(now)
}

export function addDays(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

export function nightsBetween(checkIn: string, checkOut: string): number {
  const ms = Date.parse(`${checkOut}T00:00:00Z`) - Date.parse(`${checkIn}T00:00:00Z`)
  return Math.round(ms / 86_400_000)
}

/** 0 = Sunday … 6 = Saturday */
export function weekday(date: string): number {
  return new Date(`${date}T00:00:00Z`).getUTCDay()
}

/** "2026-12-19" → "Sat, 19 Dec 2026" */
export function formatDate(date: string): string {
  return new Intl.DateTimeFormat('en-IN', {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${date}T00:00:00Z`))
}

/** UTC timestamp → "14 Dec, 9:15 am" in hotel time. */
export function formatDateTime(iso: string, timezone: string): string {
  return new Intl.DateTimeFormat('en-IN', {
    day: 'numeric',
    month: 'short',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: timezone,
  }).format(new Date(iso))
}

/** "14:00" → "2:00 pm" */
export function formatTime(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number)
  const d = new Date(Date.UTC(2000, 0, 1, h, m))
  return new Intl.DateTimeFormat('en-IN', {
    hour: 'numeric',
    minute: '2-digit',
    timeZone: 'UTC',
  }).format(d)
}

/** Stays are [check_in, check_out): does the stay cover the night of `date`? */
export function coversNight(checkIn: string, checkOut: string, date: string): boolean {
  return checkIn <= date && date < checkOut
}

/** Do [a1, a2) and [b1, b2) overlap? */
export function overlaps(a1: string, a2: string, b1: string, b2: string): boolean {
  return a1 < b2 && b1 < a2
}
