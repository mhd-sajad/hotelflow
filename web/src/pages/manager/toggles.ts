import { api, type Extra, type Room, type RoomStatus } from '@/api'

/** The Rooms grid's "Mark out of service" / "Mark ready": saves the room with a new status. */
export async function setRoomStatus(slug: string, token: string, roomId: string, status: RoomStatus): Promise<Room> {
  const room = (await api.listRooms(slug, token)).find((r) => r.id === roomId)!
  return api.updateRoom(slug, token, room.id, { room_type_id: room.room_type_id, number: room.number, floor: room.floor, status })
}

/** The on/off switch of an extra (Rooms & prices tab, signup wizard). */
export function setExtraActive(slug: string, token: string, extra: Extra, active: boolean): Promise<Extra> {
  const { key, name, description, price, unit } = extra
  return api.updateExtra(slug, token, extra.id, { key, name, description, price, unit, active })
}
