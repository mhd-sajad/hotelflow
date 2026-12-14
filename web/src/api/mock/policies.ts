/**
 * Mock-only policy passages, short excerpts of the demo PDFs (`hotelflow/db/seed/*.pdf`), so the
 * mock guest chat can answer "Ask a question" with a named section (AC-04 look and feel).
 * Topics a PDF leaves out are simply absent (Lakeview: pets, airport_transfer, quiet_hours).
 */

export interface Passage {
  section: string
  text: string
}

export const TOPIC_WORDS: Record<string, RegExp> = {
  pets: /\b(pet|pets|dog|dogs|cat|cats|animal)/i,
  parking: /\b(park|parking|car park|valet)/i,
  smoking: /\b(smok|cigarette|vape)/i,
  breakfast: /\bbreakfast/i,
  id_at_checkin: /\b(id|identity|passport|aadhaar|document)\b/i,
  extra_bed: /\b(extra bed|cot|rollaway)/i,
  airport_transfer: /\b(airport|transfer|pickup|pick-up|shuttle)/i,
  wifi: /\b(wi-?fi|internet)/i,
  quiet_hours: /\b(quiet|noise|party|parties)/i,
  early_checkin_late_checkout: /\b(early check-?in|late check-?out)/i,
  pool: /\b(pool|swim)/i,
}

export const PASSAGES: Record<string, Record<string, Passage>> = {
  'sunrise-inn': {
    pets: { section: '5. Pets', text: 'Pets are not allowed at Sunrise Inn. Certified service dogs accompanying guests with disabilities are welcome; please tell us in advance.' },
    parking: { section: '6. Parking', text: 'There is a basement car park for hotel guests. Spaces are first come, first served and cannot be reserved. Valet parking runs from 8:00 am to 11:00 pm.' },
    smoking: { section: '7. Smoking', text: 'Sunrise Inn is a non-smoking hotel, including e-cigarettes. The smoking area is on the ground floor terrace behind the lobby.' },
    breakfast: { section: '8. Breakfast', text: 'Breakfast is served at Morning Table on the ground floor from 7:00 am to 10:30 am, a buffet with South Indian, North Indian and continental dishes.' },
    id_at_checkin: { section: '2. ID Required at Check-in', text: 'Every adult must show a valid government photo ID: Aadhaar, passport, driving licence or voter ID. Foreign nationals need a passport with a valid Indian visa. PAN cards are not accepted.' },
    extra_bed: { section: '10. Extra Bed', text: 'An extra bed can be added on request, depending on the room and its maximum occupancy. A baby cot is free on request.' },
    airport_transfer: { section: '11. Airport Transfer', text: 'We can arrange a private car to and from the airport at any time. Please share your flight number at least 24 hours before landing. The airport is about 45 minutes away.' },
    wifi: { section: '9. Wi-Fi', text: 'Free high-speed Wi-Fi is available in all rooms and public areas, with no limit on devices.' },
    quiet_hours: { section: '12. Quiet Hours', text: 'Quiet hours are from 10:00 pm to 7:00 am. Parties in guest rooms are not allowed at any time.' },
    early_checkin_late_checkout: { section: '4. Early Check-in and Late Checkout', text: 'Early check-in and late checkout depend on availability and cannot be guaranteed in advance; the front desk confirms on the day.' },
  },
  'lakeview-retreat': {
    parking: { section: '5. Parking', text: 'Free open-air parking is available near the main gate for all guests.' },
    smoking: { section: '6. Smoking', text: 'Smoking is not allowed inside rooms or villas. Please use the marked areas in the garden.' },
    breakfast: { section: '7. Breakfast', text: 'Breakfast is served in the lakeside restaurant every morning.' },
    id_at_checkin: { section: '2. ID Required at Check-in', text: 'Every adult guest must show a valid government-issued photo ID at check-in.' },
    extra_bed: { section: '9. Extra Bed', text: 'Extra beds can be added in Lake View rooms and villas on request.' },
    wifi: { section: '8. Wi-Fi', text: 'Free Wi-Fi is available in all rooms, villas and the restaurant.' },
    early_checkin_late_checkout: { section: '4. Early Check-in and Late Checkout', text: 'Early check-in and late checkout are on request and subject to availability.' },
    pool: { section: '10. Swimming Pool', text: 'The pool is open to resident guests; children must be accompanied by an adult.' },
  },
}
