/**
 * Rooms & prices tab (SPEC §11.1): room types (price, capacity, description, photo),
 * "+ Add room type" with its rooms, individual rooms, and extras (BR-70: name, price, unit, on/off).
 */
import { Pencil, Plus } from 'lucide-react'
import { useState } from 'react'
import { api, type Extra, type Room, type RoomType } from '@/api'
import { ExtraForm, RoomForm, RoomTypeForm } from '@/components/forms/inventory'
import { UNIT_LABEL } from '@/lib/inventory'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Empty, ErrorBox, Loading } from '@/components/ui/feedback'
import { Switch } from '@/components/ui/form'
import { Table, Td, Th } from '@/components/ui/table'
import { formatInr } from '@/lib/money'
import { useManager, useManagerData } from './context'
import { saveRoomType } from './saveRoomType'
import { setExtraActive } from './toggles'

type Editing =
  | { kind: 'type'; item?: RoomType }
  | { kind: 'room'; item?: Room }
  | { kind: 'extra'; item?: Extra }
  | null

export function RoomsPricesPage() {
  const { slug, token, handleError } = useManager()
  const types = useManagerData((s, t) => api.listRoomTypes(s, t))
  const rooms = useManagerData((s, t) => api.listRooms(s, t))
  const extras = useManagerData((s, t) => api.listExtras(s, t))
  const [editing, setEditing] = useState<Editing>(null)
  const [toggleError, setToggleError] = useState<unknown>(null)

  const close = () => setEditing(null)
  const wrap = async (f: () => Promise<unknown>) => {
    try {
      await f()
    } catch (e) {
      handleError(e)
      throw e
    }
    close()
    types.reload()
    rooms.reload()
    extras.reload()
  }

  async function toggleExtra(e: Extra) {
    setToggleError(null)
    try {
      const updated = await setExtraActive(slug, token, e, !e.active)
      extras.setData((list) => list?.map((x) => (x.id === e.id ? updated : x)))
    } catch (err) {
      handleError(err)
      setToggleError(err)
    }
  }

  const typeName = new Map(types.data?.map((t) => [t.id, t.name]))

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Rooms & prices" description="Prices, rooms and extras here are what the guest agent quotes; the policy PDF never sets them." />

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Room types</h2>
          <Button onClick={() => setEditing({ kind: 'type' })}>
            <Plus /> Add room type
          </Button>
        </div>
        <ErrorBox error={types.error} onRetry={types.reload} />
        {types.loading && !types.data && <Loading />}
        {types.data?.length === 0 && <Empty>No room types yet.</Empty>}
        <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
          {types.data?.map((t) => (
            <li key={t.id} className="flex items-center gap-4 p-3">
              {t.image_url ? (
                <img src={t.image_url} alt="" className="h-16 w-24 shrink-0 rounded-md object-cover" />
              ) : (
                <span className="h-16 w-24 shrink-0 rounded-md bg-surface-2" />
              )}
              <div className="min-w-0 flex-1">
                <p className="font-display text-lg font-semibold leading-tight">{t.name}</p>
                <p className="text-sm text-muted">
                  {t.room_count} {t.room_count === 1 ? 'room' : 'rooms'}, up to {t.capacity_adults} adults
                </p>
              </div>
              <p className="num shrink-0 text-right text-sm">
                <span className="font-semibold">{formatInr(t.nightly_price)}</span>
                <span className="block text-xs text-muted">a night</span>
              </p>
              <Button size="sm" variant="outline" onClick={() => setEditing({ kind: 'type', item: t })} aria-label={`Edit ${t.name}`}>
                <Pencil /> <span className="max-sm:sr-only">Edit</span>
              </Button>
            </li>
          ))}
        </ul>
      </section>

      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>Rooms</CardTitle>
          <Button size="sm" variant="outline" disabled={!types.data?.length} onClick={() => setEditing({ kind: 'room' })}>
            <Plus /> Add room
          </Button>
        </CardHeader>
        <CardContent>
          <ErrorBox error={rooms.error} onRetry={rooms.reload} />
          {rooms.data?.length === 0 && <Empty>No rooms yet.</Empty>}
          {rooms.data && rooms.data.length > 0 && (
            <Table>
              <thead>
                <tr>
                  <Th>Number</Th>
                  <Th>Floor</Th>
                  <Th>Type</Th>
                  <Th>Status</Th>
                  <Th>
                    <span className="sr-only">Edit</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {[...rooms.data]
                  .sort((a, b) => a.number.localeCompare(b.number, 'en', { numeric: true }))
                  .map((r) => (
                    <tr key={r.id}>
                      <Td className="font-medium">{r.number}</Td>
                      <Td>{r.floor}</Td>
                      <Td>{typeName.get(r.room_type_id)}</Td>
                      <Td>{r.status === 'ready' ? <Badge tone="green">ready</Badge> : <Badge>out of service</Badge>}</Td>
                      <Td className="text-right">
                        <Button size="sm" variant="ghost" aria-label={`Edit room ${r.number}`} onClick={() => setEditing({ kind: 'room', item: r })}>
                          <Pencil />
                        </Button>
                      </Td>
                    </tr>
                  ))}
              </tbody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>Extras</CardTitle>
          <Button size="sm" variant="outline" onClick={() => setEditing({ kind: 'extra' })}>
            <Plus /> Add extra
          </Button>
        </CardHeader>
        <CardContent>
          <ErrorBox error={extras.error ?? toggleError} onRetry={extras.error ? extras.reload : undefined} />
          {extras.data?.length === 0 && <Empty>No extras. Add breakfast, an extra bed or a pickup that guests can book with their room.</Empty>}
          {extras.data && extras.data.length > 0 && (
            <Table>
              <thead>
                <tr>
                  <Th>Extra</Th>
                  <Th className="text-right">Price</Th>
                  <Th>Charged</Th>
                  <Th>Offered</Th>
                  <Th>
                    <span className="sr-only">Edit</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {extras.data.map((e) => (
                  <tr key={e.id}>
                    <Td>
                      <span className="font-medium">{e.name}</span>
                      {e.description && <div className="text-xs text-muted">{e.description}</div>}
                    </Td>
                    <Td className="num text-right">{formatInr(e.price)}</Td>
                    <Td>{UNIT_LABEL[e.unit]}</Td>
                    <Td>
                      <Switch checked={e.active} onChange={() => void toggleExtra(e)} label={`Offer ${e.name}`} />
                    </Td>
                    <Td className="text-right">
                      <Button size="sm" variant="ghost" aria-label={`Edit ${e.name}`} onClick={() => setEditing({ kind: 'extra', item: e })}>
                        <Pencil />
                      </Button>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Dialog open={editing?.kind === 'type'} onClose={close} title={editing?.item ? `Edit ${(editing.item as RoomType).name}` : 'Add room type'}>
        {editing?.kind === 'type' && (
          <RoomTypeForm
            initial={editing.item}
            withRooms={!editing.item}
            submitLabel={editing.item ? 'Save' : 'Add room type and rooms'}
            onCancel={close}
            onSubmit={(v) => wrap(() => saveRoomType(slug, token, v, editing.item))}
          />
        )}
      </Dialog>
      <Dialog open={editing?.kind === 'room'} onClose={close} title={editing?.item ? `Edit room ${(editing.item as Room).number}` : 'Add room'}>
        {editing?.kind === 'room' && types.data && (
          <RoomForm
            initial={editing.item}
            roomTypes={types.data}
            onCancel={close}
            onSubmit={(v) => wrap(() => (editing.item ? api.updateRoom(slug, token, editing.item.id, v) : api.createRoom(slug, token, v)))}
          />
        )}
      </Dialog>
      <Dialog open={editing?.kind === 'extra'} onClose={close} title={editing?.item ? `Edit ${(editing.item as Extra).name}` : 'Add extra'}>
        {editing?.kind === 'extra' && (
          <ExtraForm
            initial={editing.item}
            onCancel={close}
            onSubmit={(v) => wrap(() => (editing.item ? api.updateExtra(slug, token, editing.item.id, v) : api.createExtra(slug, token, v)))}
          />
        )}
      </Dialog>
    </div>
  )
}
