import { BedDouble, Users } from 'lucide-react'
import type { RoomTypePublic } from '@/api'
import { formatInr } from '@/lib/money'
import { cn } from '@/lib/utils'

function guests(room: RoomTypePublic) {
  const kids = room.capacity_children
  return `Up to ${room.capacity_adults} adults${kids > 0 ? ` and ${kids} ${kids === 1 ? 'child' : 'children'}` : ''}`
}

function Photo({ room, className }: { room: RoomTypePublic; className: string }) {
  return room.image_url ? (
    <img src={room.image_url} alt={`${room.name} room`} loading="lazy" className={cn('object-cover', className)} />
  ) : (
    <div className={cn('flex items-center justify-center bg-surface-2 text-muted', className)}>
      <BedDouble className="size-7" />
    </div>
  )
}

/**
 * Room type (SPEC §11): photo, nightly price, capacity, description.
 * `layout="entry"` is a full-width entry for the room list, like a page of the hotel brochure;
 * `layout="tile"` is the small card the receptionist shows inside the chat.
 */
export function RoomCard({ room, layout = 'entry' }: { room: RoomTypePublic; layout?: 'entry' | 'tile' }) {
  if (layout === 'tile') {
    return (
      <article className="w-56 shrink-0 overflow-hidden rounded-xl border border-line bg-surface shadow-card">
        <Photo room={room} className="aspect-[16/10] w-full" />
        <div className="px-3 pt-2 pb-2.5">
          <h3 className="font-display text-base leading-tight font-semibold">{room.name}</h3>
          <p className="mt-0.5 text-sm">
            <span className="num font-semibold">{formatInr(room.nightly_price)}</span>
            <span className="text-muted"> a night</span>
          </p>
          <p className="mt-1 flex items-center gap-1 text-xs text-muted">
            <Users className="size-3.5 shrink-0" aria-hidden="true" />
            {guests(room)}
          </p>
        </div>
      </article>
    )
  }
  return (
    <article className="group">
      <div className="overflow-hidden rounded-lg border border-line">
        <Photo room={room} className="aspect-[16/10] w-full transition-transform duration-250 ease-out group-hover:scale-[1.02] motion-reduce:group-hover:scale-100" />
      </div>
      <div className="mt-2.5 flex items-baseline justify-between gap-3">
        <h3 className="font-display text-xl font-semibold">{room.name}</h3>
        <p className="shrink-0 text-sm">
          <span className="num text-base font-semibold">{formatInr(room.nightly_price)}</span>
          <span className="text-muted"> a night</span>
        </p>
      </div>
      <p className="flex items-center gap-1 text-sm text-muted">
        <Users className="size-4 shrink-0" aria-hidden="true" />
        {guests(room)}
      </p>
      {room.description && <p className="mt-1 text-sm">{room.description}</p>}
    </article>
  )
}
