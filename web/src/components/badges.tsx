import { AlertOctagon, CircleAlert, Info, type LucideIcon } from 'lucide-react'
import type { AlertStatus, BookingStatus, DocumentStatus, Outcome } from '@/api'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { ALERT_LEVEL_TEXT, alertLevel, bookingStatusText, type AlertLevel } from '@/lib/labels'

const OUTCOME: Record<Outcome, [string, BadgeTone]> = {
  booked: ['Booked', 'green'],
  changed: ['Changed', 'blue'],
  cancelled: ['Cancelled', 'red'],
  info: ['Info', 'neutral'],
  handed_off: ['Handed off', 'amber'],
}
export const OutcomeBadge = ({ outcome }: { outcome: Outcome | null }) =>
  outcome ? <Badge tone={OUTCOME[outcome][1]}>{OUTCOME[outcome][0]}</Badge> : <Badge>In progress</Badge>

const BOOKING: Record<BookingStatus, BadgeTone> = {
  confirmed: 'blue',
  checked_in: 'green',
  completed: 'neutral',
  cancelled: 'red',
  no_show: 'amber',
}
export const BookingStatusBadge = ({ status }: { status: BookingStatus }) => (
  <Badge tone={BOOKING[status]} className="whitespace-nowrap">
    {bookingStatusText(status)}
  </Badge>
)

const ALERT: Record<AlertStatus, BadgeTone> = { open: 'red', taken: 'amber', resolved: 'green' }
const ALERT_LABEL: Record<AlertStatus, string> = { open: 'Open', taken: 'Taken', resolved: 'Resolved' }
export const AlertStatusBadge = ({ status }: { status: AlertStatus }) => <Badge tone={ALERT[status]}>{ALERT_LABEL[status]}</Badge>

/** Alert level (lib/labels.ts `alertLevel`): icon + word + colour, so colour is never alone. */
const LEVEL: Record<AlertLevel, [LucideIcon, BadgeTone]> = {
  urgent: [AlertOctagon, 'red'],
  action: [CircleAlert, 'amber'],
  info: [Info, 'neutral'],
}
export function AlertLevelBadge({ reason }: { reason: string }) {
  const level = alertLevel(reason)
  const [Icon, tone] = LEVEL[level]
  return (
    <Badge tone={tone}>
      <Icon className="size-3.5" aria-hidden="true" />
      {ALERT_LEVEL_TEXT[level]}
    </Badge>
  )
}

const DOC: Record<DocumentStatus, BadgeTone> = {
  uploaded: 'neutral',
  processing: 'blue',
  ready: 'green',
  failed: 'red',
  superseded: 'neutral',
}
const DOC_LABEL: Record<DocumentStatus, string> = {
  uploaded: 'uploaded',
  processing: 'processing',
  ready: 'live',
  failed: 'failed',
  superseded: 'not in use', // replaced by a newer version, or archived
}
export const DocStatusBadge = ({ status }: { status: DocumentStatus }) => <Badge tone={DOC[status]}>{DOC_LABEL[status]}</Badge>

