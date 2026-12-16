import { describe, expect, it } from 'vitest'
import { ALERT_LEVEL_TEXT, alertLevel, reasonText } from './labels'

describe('alertLevel (owner brief, UI refinement 16 Dec; reasons from BR-40)', () => {
  it('marks a guest who wants a person, is frustrated, or hit an agent error as urgent', () => {
    for (const r of ['asked_for_human', 'frustrated', 'agent_error']) expect(alertLevel(r)).toBe('urgent')
  })
  it('marks requests the desk must act on as needs action', () => {
    for (const r of ['unsupported_request', 'after_cutoff', 'identity_check_failed', 'clarification_loop']) expect(alertLevel(r)).toBe('action')
  })
  it('marks a full hotel as for information', () => {
    expect(alertLevel('hotel_full')).toBe('info')
  })
  it('treats any unknown reason as needs action, never as information', () => {
    for (const r of ['special_request', 'guest_asked_for_human', '', 'toString', '__proto__']) expect(alertLevel(r)).toBe('action')
  })
  it('has a text label for every level', () => {
    expect(ALERT_LEVEL_TEXT).toEqual({ urgent: 'Urgent', action: 'Needs action', info: 'For information' })
  })
})

describe('reasonText', () => {
  it('turns a reason code into a sentence-case phrase', () => {
    expect(reasonText('asked_for_human')).toBe('Asked for human')
    expect(reasonText('hotel_full')).toBe('Hotel full')
  })
})
