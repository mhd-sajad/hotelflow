"""Read models for the staff routes: database rows → the shapes of ``schemas_manager.py``.

Every function takes an open :func:`~hotelflow.db.session.tenant_session` (RLS already scopes
it to one hotel) and still filters by ``hotel_id`` (defence in depth, CLAUDE.md §5.1).

* Dates shown are hotel-local (BR-04): a booking's ``check_in``/``check_out`` come from
  ``start_at``/``end_at`` in the hotel's time zone.
* Phones are masked to the last 4 digits (SEC-08).
* The room grid for date D asks which rooms have an active booking overlapping the night
  D → D+1, i.e. ``[D at check-in time, D+1 at checkout time)`` (BR-10, BR-11, AC-13).
* A conversation's actions are one-line texts built by code from ``tool_calls`` (BR-43).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from hotelflow.api.schemas import QuoteExtra
from hotelflow.api.schemas_manager import (
    AlertOut,
    BookingOut,
    ConversationSummary,
    DocumentOut,
    ExtraOut,
    RoomGridTile,
    RoomOut,
    RoomTypeOut,
    ToolCallView,
)
from hotelflow.db.models import (
    Alert,
    Booking,
    Conversation,
    Document,
    Extra,
    Hotel,
    Room,
    RoomType,
    ToolCall,
)
from hotelflow.tools import booking as engine_
from hotelflow.tools import booking_rules as rules
from hotelflow.tools.booking_rules import ACTIVE_STATUSES, HotelRules
from hotelflow.tools.context import ToolContext


def hotel_rules(hotel: Hotel) -> HotelRules:
    return HotelRules(
        timezone=hotel.timezone,
        checkin_time=hotel.checkin_time,
        checkout_time=hotel.checkout_time,
        max_advance_days=hotel.max_advance_days,
        cancel_cutoff_h=hotel.cancel_cutoff_h,
    )


def load_hotel(s: Session, hotel_id: uuid.UUID) -> Hotel:
    return s.scalars(select(Hotel).where(Hotel.id == hotel_id)).one()


def hotel_today(hotel: Hotel, now: datetime | None = None) -> date:
    return rules.hotel_today(now or datetime.now(UTC), hotel_rules(hotel))


def night_range(day: date, hr: HotelRules) -> tuple[datetime, datetime]:
    """The night that starts on ``day``: [day at check-in, day+1 at checkout)."""
    return rules.stay_range(day, day + timedelta(days=1), hr)


def day_bounds(day: date, hr: HotelRules) -> tuple[datetime, datetime]:
    """Midnight to midnight of ``day`` in hotel time, as UTC instants."""
    start = datetime.combine(day, datetime.min.time(), tzinfo=hr.tz).astimezone(UTC)
    return start, start + timedelta(days=1)


# ---------------------------------------------------------------- inventory


def room_type_out(s: Session, hotel_id: uuid.UUID, rt: RoomType) -> RoomTypeOut:
    count = s.scalar(
        select(func.count()).where(Room.hotel_id == hotel_id, Room.room_type_id == rt.id)
    )
    return RoomTypeOut(
        id=rt.id,
        name=rt.name,
        capacity_adults=rt.capacity_adults,
        capacity_children=rt.capacity_children,
        description=rt.description,
        nightly_price=rt.nightly_price,
        image_url=rt.image_url,
        room_count=count or 0,
    )


def room_out(r: Room) -> RoomOut:
    return RoomOut(
        id=r.id, room_type_id=r.room_type_id, number=r.number, floor=r.floor, status=r.status
    )


def extra_out(x: Extra) -> ExtraOut:
    return ExtraOut(
        id=x.id,
        key=x.key,
        name=x.name,
        description=x.description,
        price=x.price,
        unit=x.unit,
        active=x.active,
    )


# ---------------------------------------------------------------- bookings


def bookings_out(s: Session, hotel: Hotel, rows: Sequence[Booking]) -> list[BookingOut]:
    hr = hotel_rules(hotel)
    ctx = ToolContext(hotel_id=hotel.id, role="manager")
    room_ids = {b.room_id for b in rows}
    rooms = {
        r.id: (r.number, rt_name)
        for r, rt_name in s.execute(
            select(Room, RoomType.name)
            .join(RoomType, and_(RoomType.id == Room.room_type_id, RoomType.hotel_id == hotel.id))
            .where(Room.hotel_id == hotel.id, Room.id.in_(room_ids))
        ).all()
    }
    dates = {b.id: rules.local_dates(b.start_at, b.end_at, hr) for b in rows}
    # Same lines as the summaries, for all rows in one query.
    lines = engine_.booked_lines(s, ctx, {i: (co - ci).days for i, (ci, co) in dates.items()})
    out = []
    for b in rows:
        ci, co = dates[b.id]
        number, rt_name = rooms.get(b.room_id, ("?", "?"))
        out.append(
            BookingOut(
                id=b.id,
                reference=b.reference,
                room_id=b.room_id,
                room_number=number,
                room_type=rt_name,
                guest_name=b.guest_name,
                phone_masked=rules.mask_phone(b.phone),
                email=b.email,
                check_in=ci,
                check_out=co,
                adults=b.adults,
                children=b.children,
                status=b.status,
                extras=[QuoteExtra.model_validate(x.model_dump()) for x in lines[b.id]],
                price_total=b.price_total,
                payment_status=b.payment_status,
                channel=b.channel,
                extends_booking_id=b.extends_booking_id,
                conversation_id=b.conversation_id,
                created_at=b.created_at,
            )
        )
    return out


def room_grid(s: Session, hotel: Hotel, day: date) -> list[RoomGridTile]:
    """AC-13: every room's state for the night starting on ``day``."""
    start, end = night_range(day, hotel_rules(hotel))
    rooms = s.execute(
        select(Room, RoomType.name)
        .join(RoomType, and_(RoomType.id == Room.room_type_id, RoomType.hotel_id == hotel.id))
        .where(Room.hotel_id == hotel.id)
        .order_by(RoomType.name, Room.floor, Room.number)
    ).all()
    booked = {
        b.room_id: b
        for b in s.scalars(
            select(Booking).where(
                Booking.hotel_id == hotel.id,
                Booking.status.in_(ACTIVE_STATUSES),
                Booking.start_at < end,
                Booking.end_at > start,
            )
        )
    }
    tiles = []
    for room, rt_name in rooms:
        b = booked.get(room.id)
        state = "out_of_service" if room.status == "out_of_service" else "free"
        if b is not None:
            state = "booked"  # a booking wins over a later out-of-service mark
        tiles.append(
            RoomGridTile(
                room_id=room.id,
                number=room.number,
                floor=room.floor,
                room_type_id=room.room_type_id,
                room_type=rt_name,
                state=state,  # type: ignore[arg-type]
                booking_id=b.id if b else None,
                guest_name=b.guest_name if b else None,
            )
        )
    return tiles


# ---------------------------------------------------------------- conversations, alerts


def conversation_summary(c: Conversation) -> ConversationSummary:
    return ConversationSummary(
        id=c.id,
        channel=c.channel,
        status=c.status,
        started_at=c.started_at,
        last_message_at=c.last_message_at,
        guest_phone_masked=rules.mask_phone(c.guest_phone) if c.guest_phone else None,
        summary=c.summary,
        outcome=c.outcome,
    )


def alert_out(a: Alert, callback_phone: str | None = None) -> AlertOut:
    return AlertOut(
        id=a.id,
        conversation_id=a.conversation_id,
        reason=a.reason,
        summary=a.summary,
        status=a.status,
        created_at=a.created_at,
        callback_phone=callback_phone,
    )


def alerts_out(session: Session, hotel_id: uuid.UUID, alerts: Sequence[Alert]) -> list[AlertOut]:
    """Alerts with the guest's call-back number from their conversation (BR-41)."""
    conv_ids = {a.conversation_id for a in alerts if a.conversation_id}
    phones: dict[uuid.UUID, str | None] = {}
    if conv_ids:
        rows = session.execute(
            select(Conversation.id, Conversation.guest_phone).where(
                Conversation.hotel_id == hotel_id, Conversation.id.in_(conv_ids)
            )
        ).all()
        phones = {conv_id: phone for conv_id, phone in rows}
    return [
        alert_out(a, phones.get(a.conversation_id) if a.conversation_id else None) for a in alerts
    ]


TOOL_LABELS = {
    "create_booking": "Booked",
    "change_booking": "Changed",
    "extend_booking": "Extended",
    "cancel_booking": "Cancelled",
    "create_alert": "Handed off to the manager",
    "verify_identity": "Identity check failed",
    "find_booking": "Looked up a booking",
    "check_availability": "Checked availability",
    "get_price_quote": "Quoted a price",
    "search_hotel_docs": "Searched the hotel's documents",
    "get_extras": "Read the extras",
    "get_hotel_rules": "Read the hotel's rules",
    "get_room_types": "Read the room types",
}


def tool_call_view(t: ToolCall) -> ToolCallView:
    """One line from the tool log (BR-43): label + reference/total/code, never free text."""
    result: dict[str, Any] = t.result_json or {}
    label = TOOL_LABELS.get(t.tool, t.tool.replace("_", " ").capitalize())
    bits = [str(result[k]) for k in ("reference",) if result.get(k)]
    if result.get("price_total"):
        bits.append(f"total ₹{result['price_total']}")
    if t.tool == "create_alert" and (t.args_json or {}).get("reason"):
        bits.append(str(t.args_json["reason"]).replace("_", " "))
    if not t.ok:
        bits.append(f"failed: {result.get('code', 'error')}")
    return ToolCallView(
        tool=t.tool,
        ok=t.ok,
        summary=label + (f" ({', '.join(bits)})" if bits else ""),
        created_at=t.created_at,
    )


def document_out(d: Document) -> DocumentOut:
    return DocumentOut(
        id=d.id,
        filename=d.filename,
        kind=d.kind,
        version=d.version,
        status=d.status,
        error=d.error,
        page_count=d.page_count,
        uploaded_at=d.uploaded_at,
    )
