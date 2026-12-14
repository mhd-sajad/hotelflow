/**
 * Hotel settings (SPEC §11.1 Settings; wizard steps 3 and 7): check-in/checkout times (BR-02),
 * cancellation cutoff (BR-32), max advance days (BR-15). These are DB-owned facts the agent
 * reads with `get_hotel_rules`; the policy PDF never sets them.
 */
import { useState, type FormEvent } from 'react'
import type { HotelSettings, SettingsUpdate } from '@/api'
import { Button } from '@/components/ui/button'
import { ErrorBox } from '@/components/ui/feedback'
import { Field, Input, Switch } from '@/components/ui/form'

export type SettingsSection = 'basics' | 'times' | 'cutoff'

export function SettingsForm({
  initial,
  sections,
  onSubmit,
  submitLabel = 'Save',
}: {
  initial: HotelSettings
  sections: SettingsSection[]
  onSubmit: (v: SettingsUpdate) => Promise<void>
  submitLabel?: string
}) {
  const [v, setV] = useState<SettingsUpdate>({
    name: initial.name,
    checkin_time: initial.checkin_time,
    checkout_time: initial.checkout_time,
    cancel_cutoff_h: initial.cancel_cutoff_h,
    max_advance_days: initial.max_advance_days,
    listed: initial.listed,
  })
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const set = <K extends keyof SettingsUpdate>(k: K, val: SettingsUpdate[K]) => {
    setSaved(false)
    setV((x) => ({ ...x, [k]: val }))
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (v.checkout_time > v.checkin_time) {
      setError(new Error('Checkout must not be later than check-in: the gap between them is the cleaning window (BR-02).'))
      return
    }
    setBusy(true)
    setError(null)
    try {
      await onSubmit(v)
      setSaved(true)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="flex max-w-lg flex-col gap-4">
      {sections.includes('basics') && (
        <>
          <Field label="Hotel name">
            <Input required maxLength={80} value={v.name} onChange={(e) => set('name', e.target.value)} />
          </Field>
          <div className="flex items-center gap-2 text-sm">
            <Switch checked={v.listed} onChange={(x) => set('listed', x)} label="Listed on the HotelFlow homepage" /> Listed on the HotelFlow homepage
          </div>
          <p className="text-xs text-muted">
            Guest link /{initial.slug}, time zone {initial.timezone}. Both are set at signup.
          </p>
        </>
      )}
      {sections.includes('times') && (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Check-in time" hint="Hotel local time.">
            <Input type="time" required value={v.checkin_time} onChange={(e) => set('checkin_time', e.target.value)} />
          </Field>
          <Field label="Checkout time" hint="The gap until check-in is the cleaning window.">
            <Input type="time" required value={v.checkout_time} onChange={(e) => set('checkout_time', e.target.value)} />
          </Field>
        </div>
      )}
      {sections.includes('cutoff') && (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Free cancellation until (hours before check-in)" hint="Changes of date or room type follow the same cutoff.">
            <Input type="number" min={0} max={720} required value={v.cancel_cutoff_h} onChange={(e) => set('cancel_cutoff_h', Number(e.target.value))} />
          </Field>
          <Field label="Bookings up to (days ahead)">
            <Input type="number" min={1} max={365} required value={v.max_advance_days} onChange={(e) => set('max_advance_days', Number(e.target.value))} />
          </Field>
        </div>
      )}
      <ErrorBox error={error} />
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={busy}>
          {busy ? 'Saving…' : submitLabel}
        </Button>
        {saved && <span className="text-sm text-success-ink">Saved.</span>}
      </div>
    </form>
  )
}
