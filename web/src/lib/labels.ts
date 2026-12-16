/** "guest_asked_for_human" → "guest asked for human" (alert reasons). */
export const reasonText = (r: string) => r.replace(/_/g, ' ')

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
