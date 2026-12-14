/**
 * Money helpers. The API sends INR as decimal strings ("3500.00", numeric(10,2) in the DB).
 * Display only: the web app never adds up prices itself (BR-13, BR-73); the mock API uses the
 * paise helpers so it never does float arithmetic either.
 */

/** "3500.5" → 350050 paise. Throws on anything that is not a plain decimal. */
export function toPaise(amount: string): number {
  const m = /^(-)?(\d+)(?:\.(\d{1,2}))?$/.exec(amount.trim())
  if (!m) throw new Error(`Not a money amount: ${amount}`)
  const paise = Number(m[2]) * 100 + Number((m[3] ?? '').padEnd(2, '0'))
  return m[1] ? -paise : paise
}

/** 350050 → "3500.50" */
export function fromPaise(paise: number): string {
  if (!Number.isInteger(paise)) throw new Error(`Paise must be an integer: ${paise}`)
  const sign = paise < 0 ? '-' : ''
  const abs = Math.abs(paise)
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, '0')}`
}

const inr = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 2,
  minimumFractionDigits: 0,
})

/** "3500.00" → "₹3,500"; "3500.50" → "₹3,500.5" style per en-IN. */
export function formatInr(amount: string): string {
  const paise = toPaise(amount)
  return inr.format(paise / 100)
}
