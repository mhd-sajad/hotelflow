import { BedDouble, Users } from 'lucide-react'
import type { RoomTypePublic } from '@/api'
import { formatInr } from '@/lib/money'
import { cn } from '@/lib/utils'

/** Room-type card: photo, nightly price, capacity, features (SPEC §11). */
export function RoomCard({ room, compact = false, onBook }: { room: RoomTypePublic; compact?: boolean; onBook?: () => void }) {
  return (
    <article className={cn('overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm', compact ? 'w-56 shrink-0' : '')}>
      {room.image_url ? (
        <img src={room.image_url} alt={`${room.name} room`} className={cn('w-full object-cover', compact ? 'h-24' : 'h-36')} />
      ) : (
        <div className={cn('flex w-full items-center justify-center bg-slate-100 text-slate-400', compact ? 'h-24' : 'h-36')}>
          <BedDouble className="size-8" />
        </div>
      )}
      <div className="flex flex-col gap-1.5 p-3">
        <div className="flex items-baseline justify-between gap-2">
          <h3 className="font-semibold">{room.name}</h3>
          <p className="text-sm">
            <span className="font-semibold">{formatInr(room.nightly_price)}</span>
            <span className="text-slate-500"> / night</span>
          </p>
        </div>
        <p className="flex items-center gap-1 text-xs text-slate-500">
          <Users className="size-3.5" /> Up to {room.capacity_adults} adults
          {room.capacity_children > 0 && `, ${room.capacity_children} ${room.capacity_children === 1 ? 'child' : 'children'}`}
        </p>
        {!compact && <p className="text-sm text-slate-600">{room.description}</p>}
        {onBook && (
          <button type="button" onClick={onBook} className="mt-1 self-start text-sm font-medium text-brand-700 hover:underline">
            Book {room.name}
          </button>
        )}
      </div>
    </article>
  )
}
