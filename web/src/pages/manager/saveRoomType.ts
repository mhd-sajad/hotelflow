import { api, type RoomType } from '@/api'
import type { RoomTypeFormValue } from '@/components/forms/inventory'

/** Create or update a room type, then its photo, then (new types) its rooms. */
export async function saveRoomType(slug: string, token: string, v: RoomTypeFormValue, existing?: RoomType): Promise<RoomType> {
  let t = existing ? await api.updateRoomType(slug, token, existing.id, v.input) : await api.createRoomType(slug, token, v.input)
  if (v.photo) t = await api.uploadRoomTypeImage(slug, token, t.id, v.photo)
  for (const r of v.rooms) await api.createRoom(slug, token, { ...r, room_type_id: t.id, status: 'ready' })
  return t
}
