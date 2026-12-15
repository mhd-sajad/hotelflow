"""Read-only report tools for the manager agent (SPEC §5.10; SEC-05, SEC-08).

``occupancy``, ``bookings``, ``revenue``, ``open_alerts``, ``conversation_outcomes`` and
``extras_sales``. Contracts (inputs, outputs, errors) live in ``tools/contracts.py`` and SPEC
§5.9; the manager graph calls them through ``contracts.invoke``.

* **Read-only:** no tool here writes. Prices, rooms and extras change through the portal forms.
* **Manager only:** a context whose role is not ``manager`` gets ``invalid_request``, on top of
  the structural rule that the guest graph never has these tools (SEC-05).
* **Tenant:** one tenant transaction each, every query also filters ``hotel_id`` (SEC-01..04).
* **Dates** are hotel-local; a range includes both ends. Revenue, extras and booking lists
  count a stay by its check-in date. Booked rooms, revenue and extras leave out ``cancelled``
  and ``no_show`` bookings.
* **Phones** are masked to their last 4 digits (SEC-08); guest names are shown, as in the
  portal's bookings list.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from hotelflow.db.models import (
    Alert,
    Booking,
    BookingExtra,
    Conversation,
    Extra,
    Hotel,
    Room,
    RoomType,
)
from hotelflow.db.session import tenant_session
from hotelflow.tools.booking_rules import HotelRules, local_dates, mask_phone, stay_range
from hotelflow.tools.context import ToolContext
from hotelflow.tools.contracts import (
    AlertList,
    AlertRow,
    BookingList,
    BookingRow,
    BookingsArgs,
    DateRangeArgs,
    ExtraSale,
    ExtrasSalesReport,
    NightOccupancy,
    OccupancyArgs,
    OccupancyReport,
    OutcomeReport,
    RevenueReport,
    ToolError,
)

# Stays that happen (or happened): they take a room and bring revenue.
COUNTED = ("confirmed", "checked_in", "completed")
MAX_BOOKINGS_LISTED = 50
MAX_ALERTS_LISTED = 50
OUTCOMES = ("booked", "changed", "cancelled", "info", "handed_off")
_CENT = Decimal("0.01")

T = TypeVar("T")


def _run(
    ctx: ToolContext, engine: Engine | None, fn: Callable[[Session, HotelRules], T]
) -> T | ToolError:
    if ctx.role != "manager":  # SEC-05: reports are for staff only
        return ToolError(code="invalid_request", message="These reports need a manager login.")
    with tenant_session(ctx.hotel_id, engine) as s:
        hotel = s.scalars(select(Hotel).where(Hotel.id == ctx.hotel_id)).one()
        rules = HotelRules(
            timezone=hotel.timezone,
            checkin_time=hotel.checkin_time,
            checkout_time=hotel.checkout_time,
            max_advance_days=hotel.max_advance_days,
            cancel_cutoff_h=hotel.cancel_cutoff_h,
        )
        return fn(s, rules)


def _overlapping(s: Session, ctx: ToolContext, rules: HotelRules, first: date, last: date) -> Any:
    """Counted bookings whose stay touches the nights ``first``..``last``."""
    start, _ = stay_range(first, first + timedelta(days=1), rules)
    _, end = stay_range(last, last + timedelta(days=1), rules)
    return s.scalars(
        select(Booking).where(
            Booking.hotel_id == ctx.hotel_id,
            Booking.status.in_(COUNTED),
            Booking.start_at < end,
            Booking.end_at > start,
        )
    ).all()


def _checking_in(
    s: Session, ctx: ToolContext, rules: HotelRules, first: date, last: date
) -> list[Booking]:
    """Counted bookings whose check-in date (hotel time) is within ``first``..``last``."""
    tz = ZoneInfo(rules.timezone)
    rows = s.scalars(
        select(Booking).where(
            Booking.hotel_id == ctx.hotel_id,
            Booking.status.in_(COUNTED),
            Booking.start_at
            >= stay_range(first, first + timedelta(days=1), rules)[0] - timedelta(days=1),
            Booking.start_at
            < stay_range(last, last + timedelta(days=1), rules)[0] + timedelta(days=1),
        )
    ).all()
    return [b for b in rows if first <= b.start_at.astimezone(tz).date() <= last]


def _pct(part: int, whole: int) -> Decimal:
    if whole <= 0:
        return Decimal("0.0")
    return (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1"))


# --------------------------------------------------------------------------- tools


def occupancy(
    ctx: ToolContext, args: OccupancyArgs, *, engine: Engine | None = None
) -> OccupancyReport | ToolError:
    """Rooms booked per night; rooms out of service are not counted as available."""
    last = args.end_date or args.start_date

    def fn(s: Session, rules: HotelRules) -> OccupancyReport:
        in_service = (
            s.scalar(
                select(func.count(Room.id)).where(
                    Room.hotel_id == ctx.hotel_id, Room.status != "out_of_service"
                )
            )
            or 0
        )
        booked: Counter[date] = Counter()
        for b in _overlapping(s, ctx, rules, args.start_date, last):
            ci, co = local_dates(b.start_at, b.end_at, rules)
            night = max(ci, args.start_date)
            while night < co and night <= last:
                booked[night] += 1
                night += timedelta(days=1)
        nights = []
        night = args.start_date
        while night <= last:
            n = booked[night]
            nights.append(
                NightOccupancy(
                    night=night,
                    rooms_booked=n,
                    rooms_free=max(in_service - n, 0),
                    occupancy_pct=_pct(n, in_service),
                )
            )
            night += timedelta(days=1)
        total = sum(x.rooms_booked for x in nights)
        return OccupancyReport(
            start_date=args.start_date,
            end_date=last,
            rooms_in_service=in_service,
            nights=nights,
            average_occupancy_pct=_pct(total, in_service * len(nights)),
        )

    return _run(ctx, engine, fn)


def bookings(
    ctx: ToolContext, args: BookingsArgs, *, engine: Engine | None = None
) -> BookingList | ToolError:
    """Bookings matching the filters, earliest check-in first, at most 50 (phones masked)."""

    def fn(s: Session, rules: HotelRules) -> BookingList | ToolError:
        q = (
            select(Booking, Room, RoomType)
            .join(Room, (Room.id == Booking.room_id) & (Room.hotel_id == Booking.hotel_id))
            .join(
                RoomType,
                (RoomType.id == Room.room_type_id) & (RoomType.hotel_id == Room.hotel_id),
            )
            .where(Booking.hotel_id == ctx.hotel_id)
            .order_by(Booking.start_at, Booking.reference)
        )
        if args.status:
            q = q.where(Booking.status == args.status)
        if args.reference:
            q = q.where(Booking.reference == args.reference.strip().upper())
        if args.room_type:
            names = {
                n.lower(): n
                for n in s.scalars(select(RoomType.name).where(RoomType.hotel_id == ctx.hotel_id))
            }
            name = names.get(args.room_type.strip().lower())
            if name is None:
                return ToolError(
                    code="unknown_room_type",
                    message=f"Room types here: {', '.join(sorted(names.values()))}.",
                )
            q = q.where(RoomType.name == name)
        rows = []
        for b, room, rt in s.execute(q).all():
            ci, co = local_dates(b.start_at, b.end_at, rules)
            if args.check_in_from and ci < args.check_in_from:
                continue
            if args.check_in_to and ci > args.check_in_to:
                continue
            rows.append((b, room, rt, ci, co))
        listed = rows[:MAX_BOOKINGS_LISTED]
        extras = _extras_by_booking(s, ctx, [b.id for b, *_ in listed])
        return BookingList(
            count=len(rows),
            truncated=len(rows) > len(listed),
            bookings=[
                BookingRow(
                    reference=b.reference,
                    status=b.status,
                    guest_name=b.guest_name,
                    phone_masked=mask_phone(b.phone),
                    room_type=rt.name,
                    room_number=room.number,
                    check_in_date=ci,
                    check_out_date=co,
                    nights=(co - ci).days,
                    adults=b.adults,
                    children=b.children,
                    extras=extras.get(b.id, []),
                    price_total=b.price_total,
                    channel=b.channel,
                )
                for b, room, rt, ci, co in listed
            ],
        )

    return _run(ctx, engine, fn)


def _extras_by_booking(
    s: Session, ctx: ToolContext, booking_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    if not booking_ids:
        return {}
    out: dict[uuid.UUID, list[str]] = defaultdict(list)
    for be, extra in s.execute(
        select(BookingExtra, Extra)
        .join(
            Extra, (Extra.id == BookingExtra.extra_id) & (Extra.hotel_id == BookingExtra.hotel_id)
        )
        .where(BookingExtra.hotel_id == ctx.hotel_id, BookingExtra.booking_id.in_(booking_ids))
    ).all():
        out[be.booking_id].append(f"{extra.name} x{be.quantity}")
    return out


def revenue(
    ctx: ToolContext, args: DateRangeArgs, *, engine: Engine | None = None
) -> RevenueReport | ToolError:
    """Room and extras revenue of stays checking in within the range (stored totals, INR)."""

    def fn(s: Session, rules: HotelRules) -> RevenueReport:
        stays = _checking_in(s, ctx, rules, args.start_date, args.end_date)
        ids = [b.id for b in stays]
        extras_total = Decimal("0.00")
        if ids:
            extras_total = s.scalar(
                select(func.coalesce(func.sum(BookingExtra.total_price), 0)).where(
                    BookingExtra.hotel_id == ctx.hotel_id, BookingExtra.booking_id.in_(ids)
                )
            ) or Decimal("0.00")
        total = sum((b.price_total for b in stays), Decimal("0.00"))
        extras_total = Decimal(extras_total).quantize(_CENT)
        return RevenueReport(
            start_date=args.start_date,
            end_date=args.end_date,
            bookings=len(stays),
            room_revenue=(total - extras_total).quantize(_CENT),
            extras_revenue=extras_total,
            total_revenue=total.quantize(_CENT),
        )

    return _run(ctx, engine, fn)


def open_alerts(ctx: ToolContext, *, engine: Engine | None = None) -> AlertList | ToolError:
    """Hand-off alerts that are open or taken, newest first, times in hotel time (summaries
    are already masked)."""

    def fn(s: Session, rules: HotelRules) -> AlertList:
        tz = ZoneInfo(rules.timezone)
        rows = s.scalars(
            select(Alert)
            .where(Alert.hotel_id == ctx.hotel_id, Alert.status.in_(("open", "taken")))
            .order_by(Alert.created_at.desc())
        ).all()
        return AlertList(
            count=len(rows),
            alerts=[
                AlertRow(
                    reason=a.reason,
                    status=a.status,
                    summary=a.summary,
                    created_at=a.created_at.astimezone(tz),  # hotel time
                )
                for a in rows[:MAX_ALERTS_LISTED]
            ],
        )

    return _run(ctx, engine, fn)


def conversation_outcomes(
    ctx: ToolContext, args: DateRangeArgs, *, engine: Engine | None = None
) -> OutcomeReport | ToolError:
    """Conversations that ended within the range, counted by their BR-42 outcome."""

    def fn(s: Session, rules: HotelRules) -> OutcomeReport:
        tz = ZoneInfo(rules.timezone)
        start, _ = stay_range(args.start_date, args.start_date + timedelta(days=1), rules)
        rows = s.execute(
            select(Conversation.ended_at, Conversation.outcome, Conversation.summary).where(
                Conversation.hotel_id == ctx.hotel_id,
                Conversation.status == "ended",
                Conversation.ended_at >= start - timedelta(days=1),
            )
        ).all()
        picked = [
            r
            for r in rows
            if r.ended_at and args.start_date <= r.ended_at.astimezone(tz).date() <= args.end_date
        ]
        counts = Counter(r.outcome for r in picked if r.outcome)
        return OutcomeReport(
            start_date=args.start_date,
            end_date=args.end_date,
            ended=len(picked),
            by_outcome={o: counts.get(o, 0) for o in OUTCOMES},
            without_summary=sum(1 for r in picked if not r.summary),
        )

    return _run(ctx, engine, fn)


def extras_sales(
    ctx: ToolContext, args: DateRangeArgs, *, engine: Engine | None = None
) -> ExtrasSalesReport | ToolError:
    """Extras sold on stays checking in within the range: units and revenue per extra."""

    def fn(s: Session, rules: HotelRules) -> ExtrasSalesReport:
        ids = [b.id for b in _checking_in(s, ctx, rules, args.start_date, args.end_date)]
        lines: list[ExtraSale] = []
        if ids:
            for key, name, qty, rev in s.execute(
                select(
                    Extra.key,
                    Extra.name,
                    func.sum(BookingExtra.quantity),
                    func.sum(BookingExtra.total_price),
                )
                .join(
                    Extra,
                    (Extra.id == BookingExtra.extra_id) & (Extra.hotel_id == BookingExtra.hotel_id),
                )
                .where(BookingExtra.hotel_id == ctx.hotel_id, BookingExtra.booking_id.in_(ids))
                .group_by(Extra.key, Extra.name)
                .order_by(func.sum(BookingExtra.total_price).desc())
            ).all():
                lines.append(
                    ExtraSale(
                        extra=key,
                        name=name,
                        quantity=int(qty),
                        revenue=Decimal(rev).quantize(_CENT),
                    )
                )
        return ExtrasSalesReport(
            start_date=args.start_date,
            end_date=args.end_date,
            lines=lines,
            total_revenue=sum((x.revenue for x in lines), Decimal("0.00")).quantize(_CENT),
        )

    return _run(ctx, engine, fn)
