/**
 * Forms for room types, rooms and extras. Used by the Rooms & prices tab and the signup wizard
 * (steps 4–6). They only collect and check input; the caller sends it to the API, which is the
 * one that validates for real (prices are stored as numeric(10,2), BR-03, BR-70).
 */
import { useState, type FormEvent } from 'react'
import type { Extra, ExtraInput, ExtraUnit, Room, RoomInput, RoomType, RoomTypeInput } from '@/api'
import { Button } from '@/components/ui/button'
import { ErrorBox } from '@/components/ui/feedback'
import { Field, Input, Select, Switch, Textarea } from '@/components/ui/form'
import { expandRoomNumbers, extraKey, parsePrice, UNIT_LABEL } from '@/lib/inventory'

interface FormProps<I> {
  onSubmit: (v: I) => Promise<void>
  submitLabel?: string
  onCancel?: () => void
}

function useSubmit<I>(onSubmit: (v: I) => Promise<void>) {
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const run = async (v: I) => {
    setBusy(true)
    setError(null)
    try {
      await onSubmit(v)
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }
  return { error, setError, busy, run }
}

function Actions({ busy, submitLabel = 'Save', onCancel }: { busy: boolean; submitLabel?: string; onCancel?: () => void }) {
  return (
    <div className="flex justify-end gap-2">
      {onCancel && (
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      )}
      <Button type="submit" disabled={busy}>
        {busy ? 'Saving…' : submitLabel}
      </Button>
    </div>
  )
}

export interface RoomTypeFormValue {
  input: RoomTypeInput
  photo: File | null
  /** Only when adding a type: room numbers to create with it ("101-105, 201"). */
  rooms: { number: string; floor: number }[]
}

export function RoomTypeForm({ initial, withRooms = false, ...p }: FormProps<RoomTypeFormValue> & { initial?: RoomType; withRooms?: boolean }) {
  const [name, setName] = useState(initial?.name ?? '')
  const [adults, setAdults] = useState(String(initial?.capacity_adults ?? 2))
  const [children, setChildren] = useState(String(initial?.capacity_children ?? 0))
  const [price, setPrice] = useState(initial?.nightly_price ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const [photo, setPhoto] = useState<File | null>(null)
  const [rooms, setRooms] = useState('')
  const [floor, setFloor] = useState('1')
  const s = useSubmit(p.onSubmit)

  function submit(e: FormEvent) {
    e.preventDefault()
    const nightly = parsePrice(price)
    if (!nightly || nightly === '0.00') return s.setError(new Error('Enter a nightly price like 3500 or 3500.50'))
    const numbers = withRooms ? expandRoomNumbers(rooms) : []
    if (withRooms && (!numbers || numbers.length === 0)) return s.setError(new Error('Enter room numbers like "101-105, 201"'))
    void s.run({
      input: { name: name.trim(), capacity_adults: Number(adults), capacity_children: Number(children), nightly_price: nightly, description: description.trim() },
      photo,
      rooms: (numbers ?? []).map((number) => ({ number, floor: Number(floor) })),
    })
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <Field label="Name">
        <Input required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} placeholder="Deluxe" />
      </Field>
      <div className="grid grid-cols-3 gap-3">
        <Field label="Adults">
          <Input type="number" min={1} max={12} required value={adults} onChange={(e) => setAdults(e.target.value)} />
        </Field>
        <Field label="Children">
          <Input type="number" min={0} max={8} required value={children} onChange={(e) => setChildren(e.target.value)} />
        </Field>
        <Field label="Price / night (₹)">
          <Input inputMode="decimal" required value={price} onChange={(e) => setPrice(e.target.value)} placeholder="3500" />
        </Field>
      </div>
      <Field label="Description and features" hint="Shown on the room card and used by the agent (bed, view, amenities).">
        <Textarea required maxLength={600} value={description} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      <Field label={initial?.image_url ? 'Change photo (optional)' : 'Photo (optional)'} hint="JPEG, PNG or WebP, up to 5 MB.">
        <Input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} />
      </Field>
      {withRooms && (
        <div className="grid grid-cols-[1fr_6rem] gap-3">
          <Field label="Room numbers" hint='Ranges and lists, e.g. "101-105, 201".'>
            <Input required value={rooms} onChange={(e) => setRooms(e.target.value)} placeholder="101-105" />
          </Field>
          <Field label="Floor">
            <Input type="number" min={0} max={200} value={floor} onChange={(e) => setFloor(e.target.value)} />
          </Field>
        </div>
      )}
      <ErrorBox error={s.error} />
      <Actions busy={s.busy} submitLabel={p.submitLabel} onCancel={p.onCancel} />
    </form>
  )
}

export function RoomForm({ initial, roomTypes, ...p }: FormProps<RoomInput> & { initial?: Room; roomTypes: RoomType[] }) {
  const [number, setNumber] = useState(initial?.number ?? '')
  const [floor, setFloor] = useState(String(initial?.floor ?? 1))
  const [type, setType] = useState(initial?.room_type_id ?? roomTypes[0]?.id ?? '')
  const [status, setStatus] = useState<Room['status']>(initial?.status ?? 'ready')
  const s = useSubmit(p.onSubmit)
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        void s.run({ number: number.trim(), floor: Number(floor), room_type_id: type, status })
      }}
      className="flex flex-col gap-3"
    >
      <div className="grid grid-cols-2 gap-3">
        <Field label="Room number">
          <Input required pattern="[A-Za-z0-9\-]{1,10}" value={number} onChange={(e) => setNumber(e.target.value)} />
        </Field>
        <Field label="Floor">
          <Input type="number" min={0} max={200} required value={floor} onChange={(e) => setFloor(e.target.value)} />
        </Field>
      </div>
      <Field label="Room type">
        <Select required value={type} onChange={(e) => setType(e.target.value)}>
          {roomTypes.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Status">
        <Select value={status} onChange={(e) => setStatus(e.target.value as Room['status'])}>
          <option value="ready">Ready</option>
          <option value="out_of_service">Out of service</option>
        </Select>
      </Field>
      <ErrorBox error={s.error} />
      <Actions busy={s.busy} submitLabel={p.submitLabel} onCancel={p.onCancel} />
    </form>
  )
}

export function ExtraForm({ initial, ...p }: FormProps<ExtraInput> & { initial?: Extra }) {
  const [name, setName] = useState(initial?.name ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const [price, setPrice] = useState(initial?.price ?? '')
  const [unit, setUnit] = useState<ExtraUnit>(initial?.unit ?? 'per_stay')
  const [active, setActive] = useState(initial?.active ?? true)
  const s = useSubmit(p.onSubmit)
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        const parsed = parsePrice(price)
        if (!parsed) return s.setError(new Error('Enter a price like 450 or 450.50'))
        void s.run({ key: initial?.key ?? extraKey(name), name: name.trim(), description: description.trim(), price: parsed, unit, active })
      }}
      className="flex flex-col gap-3"
    >
      <Field label="Name">
        <Input required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} placeholder="Breakfast" />
      </Field>
      <Field label="Description (optional)">
        <Input maxLength={200} value={description} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Price (₹)">
          <Input inputMode="decimal" required value={price} onChange={(e) => setPrice(e.target.value)} placeholder="450" />
        </Field>
        <Field label="Charged">
          <Select value={unit} onChange={(e) => setUnit(e.target.value as ExtraUnit)}>
            {Object.entries(UNIT_LABEL).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="flex items-center gap-2 text-sm">
        <Switch checked={active} onChange={setActive} label="Offered to guests" /> Offered to guests
      </div>
      <ErrorBox error={s.error} />
      <Actions busy={s.busy} submitLabel={p.submitLabel} onCancel={p.onCancel} />
    </form>
  )
}
