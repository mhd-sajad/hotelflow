"""Booking engine (BR-10..BR-19, BR-30..BR-33) on top of tenant sessions.

Every public function:

* takes a :class:`ToolContext` (hotel and role injected by code, SEC-02),
* validates its arguments with Pydantic models that never carry ``hotel_id``,
* runs in one ``tenant_session`` transaction (SEC-04) and also filters by ``hotel_id`` (SEC-03),
* returns a typed result or a :class:`BookingError`; it never raises to the caller for a
  broken business rule.

Read/quote functions (``check_availability``, ``get_price_quote``, ``quote_*``) never write.
Write functions (``create_booking``, ``change_booking``, ``extend_booking``, ``cancel_booking``)
are for the confirm gate only (BR-20, SPEC §5.4); agents call ``propose_*`` (Day 3), which use
the ``quote_*`` functions here. Every executed write adds an ``audit_log`` row and, inside a
conversation, a ``tool_calls`` row (SEC-09) in the same transaction.
"""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, TypeVar

from psycopg import errors as pg_errors
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import Engine, and_, exists, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from hotelflow.db.models import AuditLog, Booking, Hotel, Room, RoomType, ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking_rules as rules
from hotelflow.tools.booking_rules import ACTIVE_STATUSES, BookingRuleError, HotelRules
from hotelflow.tools.context import ToolContext

NOT_VERIFIED_MESSAGE = "Sorry, I couldn't verify those details."  # BR-22, exact text
MAX_ATTEMPTS_PER_ROOM = 5
ALTERNATIVE_DATE_WINDOW_DAYS = 14
MAX_ALTERNATIVE_DATES = 3

ErrorCode = Literal[
    "invalid_request",
    "invalid_phone",
    "past_date",
    "min_stay",
    "too_far_ahead",
    "unknown_room_type",
    "party_too_large",
    "not_available",
    "no_longer_available",
    "not_verified",
    "after_cutoff",
    "invalid_status",
]


# --------------------------------------------------------------------------- models


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


class StayArgs(_Args):
    check_in_date: date
    check_out_date: date


class CheckAvailabilityArgs(StayArgs):
    room_type: str | None = None
    adults: int = Field(ge=1, le=20)
    children: int = Field(default=0, ge=0, le=20)


class PriceQuoteArgs(StayArgs):
    room_type: str = Field(min_length=1, max_length=100)


class NewBookingArgs(StayArgs):
    """BR-16: everything required to book."""

    guest_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=6, max_length=32)
    email: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    room_type: str = Field(min_length=1, max_length=100)
    adults: int = Field(ge=1, le=20)
    children: int = Field(default=0, ge=0, le=20)

    @field_validator("phone")
    @classmethod
    def _norm_phone(cls, v: str) -> str:
        return rules.normalize_phone(v)


class IdentityArgs(_Args):
    """BR-21: reference **and** phone."""

    reference: str = Field(min_length=1, max_length=32)
    phone: str = Field(min_length=1, max_length=32)


class ChangeBookingArgs(IdentityArgs):
    new_check_in_date: date | None = None
    new_check_out_date: date | None = None
    new_room_type: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _something_to_change(self) -> ChangeBookingArgs:
        if (
            self.new_check_in_date is None
            and self.new_check_out_date is None
            and (self.new_room_type is None)
        ):
            raise ValueError("nothing to change")
        return self


class ExtendBookingArgs(IdentityArgs):
    new_check_out_date: date


class CancelBookingArgs(IdentityArgs):
    pass


class BookingError(BaseModel):
    """Typed error returned to tools and, through them, to the LLM."""

    ok: Literal[False] = False
    code: ErrorCode
    message: str
    alternatives: Alternatives | None = None


class RoomTypeInfo(BaseModel):
    name: str
    capacity_adults: int
    capacity_children: int
    description: str
    nightly_price: Decimal
    image_url: str | None = None


class RoomTypeAvailability(BaseModel):
    room_type: str
    available_rooms: int
    nightly_price: Decimal
    nights: int
    price_total: Decimal
    fits_party: bool


class Availability(BaseModel):
    ok: Literal[True] = True
    check_in_date: date
    check_out_date: date
    nights: int
    room_types: list[RoomTypeAvailability]


class PriceQuote(BaseModel):
    ok: Literal[True] = True
    room_type: str
    check_in_date: date
    check_out_date: date
    nights: int
    nightly_price: Decimal
    price_total: Decimal
    currency: Literal["INR"] = "INR"


class DateOption(BaseModel):
    check_in_date: date
    check_out_date: date
    available_rooms: int


class Alternatives(BaseModel):
    """BR-33 / BR-30: what to offer when the request can't be met."""

    other_room_types: list[RoomTypeAvailability] = Field(default_factory=list)
    nearest_dates: list[DateOption] = Field(default_factory=list)


class BookingSummary(BaseModel):
    ok: Literal[True] = True
    reference: str
    status: str
    guest_name: str
    room_type: str
    room_number: str
    check_in_date: date
    check_out_date: date
    start_at: datetime
    end_at: datetime
    nights: int
    adults: int
    children: int
    price_total: Decimal
    currency: Literal["INR"] = "INR"
    payment_status: str
    cancel_deadline: datetime
    extends_reference: str | None = None


class ChangeQuote(BaseModel):
    """Read-back for a change or extension before the guest says yes."""

    ok: Literal[True] = True
    reference: str
    kind: Literal["change", "extend"]
    room_type: str
    room_number: str
    same_room: bool
    check_in_date: date
    check_out_date: date
    nights: int
    price_total: Decimal
    previous_price_total: Decimal
    currency: Literal["INR"] = "INR"


class CancelQuote(BaseModel):
    ok: Literal[True] = True
    reference: str
    check_in_date: date
    check_out_date: date
    cancel_deadline: datetime


BookingError.model_rebuild()

T = TypeVar("T")


# --------------------------------------------------------------------------- helpers


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


def _run(ctx: ToolContext, fn: Callable[[Session], T], engine: Engine | None) -> T | BookingError:
    """One tenant transaction; business-rule failures roll back and become ``BookingError``."""
    try:
        with tenant_session(ctx.hotel_id, engine) as session:
            return fn(session)
    except _Rejected as exc:
        if exc.error.code == "not_verified":
            _log_failed_identity(ctx, engine)
        return exc.error
    except BookingRuleError as exc:
        return BookingError(code=exc.code, message=exc.message)  # type: ignore[arg-type]


def _log_failed_identity(ctx: ToolContext, engine: Engine | None) -> None:
    """BR-22/BR-40: record a failed identity check so the graph can count 3 per conversation.

    Separate transaction, because the failing one rolls back. No reference or phone is stored.
    """
    if ctx.conversation_id is None:
        return
    with tenant_session(ctx.hotel_id, engine) as session:
        session.add(
            ToolCall(
                hotel_id=ctx.hotel_id,
                conversation_id=ctx.conversation_id,
                tool="verify_identity",
                args_json={},
                result_json={"code": "not_verified"},
                ok=False,
            )
        )


class _Rejected(Exception):
    def __init__(self, error: BookingError) -> None:
        super().__init__(error.message)
        self.error = error


def _fail(code: ErrorCode, message: str, alternatives: Alternatives | None = None) -> _Rejected:
    return _Rejected(BookingError(code=code, message=message, alternatives=alternatives))


def _hotel_rules(session: Session, ctx: ToolContext) -> HotelRules:
    hotel = session.scalars(select(Hotel).where(Hotel.id == ctx.hotel_id)).one()
    return HotelRules(
        timezone=hotel.timezone,
        checkin_time=hotel.checkin_time,
        checkout_time=hotel.checkout_time,
        max_advance_days=hotel.max_advance_days,
        cancel_cutoff_h=hotel.cancel_cutoff_h,
    )


def _room_types(session: Session, ctx: ToolContext) -> list[RoomType]:
    return list(
        session.scalars(
            select(RoomType)
            .where(RoomType.hotel_id == ctx.hotel_id)
            .order_by(RoomType.nightly_price)
        )
    )


def _room_type_by_name(session: Session, ctx: ToolContext, name: str) -> RoomType:
    rt = session.scalars(
        select(RoomType).where(
            RoomType.hotel_id == ctx.hotel_id, func.lower(RoomType.name) == name.strip().lower()
        )
    ).one_or_none()
    if rt is None:
        # The guest's text is not echoed back into the model's context.
        raise _fail("unknown_room_type", "We don't have that room type.")
    return rt


def _free_rooms(
    session: Session,
    ctx: ToolContext,
    room_type_id: uuid.UUID,
    start_at: datetime,
    end_at: datetime,
    exclude_booking_ids: Sequence[uuid.UUID] = (),
) -> list[Room]:
    """BR-11: rooms of a type not out of service and with no overlapping active booking.

    ``exclude_booking_ids`` treats those bookings as released (BR-30).
    """
    overlap = and_(
        Booking.hotel_id == ctx.hotel_id,
        Booking.room_id == Room.id,
        Booking.status.in_(ACTIVE_STATUSES),
        func.tstzrange(Booking.start_at, Booking.end_at, "[)").op("&&")(
            func.tstzrange(start_at, end_at, "[)")
        ),
    )
    if exclude_booking_ids:
        overlap = and_(overlap, Booking.id.not_in(list(exclude_booking_ids)))
    stmt = (
        select(Room)
        .where(
            Room.hotel_id == ctx.hotel_id,
            Room.room_type_id == room_type_id,
            Room.status != "out_of_service",
            ~exists().where(overlap),
        )
        .order_by(Room.number)
    )
    return list(session.scalars(stmt))


def _availability(
    session: Session,
    ctx: ToolContext,
    hotel: HotelRules,
    check_in: date,
    check_out: date,
    adults: int,
    children: int,
    only: RoomType | None = None,
    exclude_booking_ids: Sequence[uuid.UUID] = (),
) -> list[RoomTypeAvailability]:
    start_at, end_at = rules.stay_range(check_in, check_out, hotel)
    n = rules.nights(check_in, check_out)
    out = []
    for rt in [only] if only else _room_types(session, ctx):
        free = _free_rooms(session, ctx, rt.id, start_at, end_at, exclude_booking_ids)
        out.append(
            RoomTypeAvailability(
                room_type=rt.name,
                available_rooms=len(free),
                nightly_price=rt.nightly_price,
                nights=n,
                price_total=rules.price_total(rt.nightly_price, n),
                fits_party=rules.fits_party(
                    rt.capacity_adults, rt.capacity_children, adults, children
                ),
            )
        )
    return out


def _alternatives(
    session: Session,
    ctx: ToolContext,
    hotel: HotelRules,
    rt: RoomType,
    check_in: date,
    check_out: date,
    adults: int,
    children: int,
    today: date,
    exclude_booking_ids: Sequence[uuid.UUID] = (),
) -> Alternatives:
    """BR-33: other room types on the same dates, and the nearest dates for the same type."""
    others = [
        a
        for a in _availability(
            session,
            ctx,
            hotel,
            check_in,
            check_out,
            adults,
            children,
            exclude_booking_ids=exclude_booking_ids,
        )
        if a.room_type != rt.name and a.available_rooms > 0 and a.fits_party
    ]
    length = check_out - check_in
    options: list[DateOption] = []
    for offset in range(1, ALTERNATIVE_DATE_WINDOW_DAYS + 1):
        for sign in (1, -1):  # later first, then earlier, at each distance
            ci = check_in + timedelta(days=sign * offset)
            if ci < today or (ci - today).days > hotel.max_advance_days:
                continue
            s, e = rules.stay_range(ci, ci + length, hotel)
            free = _free_rooms(session, ctx, rt.id, s, e, exclude_booking_ids)
            if free:
                options.append(
                    DateOption(
                        check_in_date=ci, check_out_date=ci + length, available_rooms=len(free)
                    )
                )
            if len(options) >= MAX_ALTERNATIVE_DATES:
                return Alternatives(other_room_types=others, nearest_dates=options)
    return Alternatives(other_room_types=others, nearest_dates=options)


def _summary(session: Session, ctx: ToolContext, hotel: HotelRules, b: Booking) -> BookingSummary:
    room = session.scalars(
        select(Room).where(Room.hotel_id == ctx.hotel_id, Room.id == b.room_id)
    ).one()
    rt = session.scalars(
        select(RoomType).where(RoomType.hotel_id == ctx.hotel_id, RoomType.id == room.room_type_id)
    ).one()
    ci, co = rules.local_dates(b.start_at, b.end_at, hotel)
    extends_ref = None
    if b.extends_booking_id:
        extends_ref = session.scalar(
            select(Booking.reference).where(
                Booking.hotel_id == ctx.hotel_id, Booking.id == b.extends_booking_id
            )
        )
    return BookingSummary(
        reference=b.reference,
        status=b.status,
        guest_name=b.guest_name,
        room_type=rt.name,
        room_number=room.number,
        check_in_date=ci,
        check_out_date=co,
        start_at=b.start_at,
        end_at=b.end_at,
        nights=(co - ci).days,
        adults=b.adults,
        children=b.children,
        price_total=b.price_total,
        payment_status=b.payment_status,
        cancel_deadline=rules.cancel_deadline(b.start_at, hotel),
        extends_reference=extends_ref,
    )


def _verify(session: Session, ctx: ToolContext, args: IdentityArgs, *, lock: bool) -> Booking:
    """BR-21/BR-22: reference and phone must both match. One message for every failure."""
    reference = rules.normalize_reference(args.reference)
    try:
        phone = rules.normalize_phone(args.phone)
    except BookingRuleError:
        phone = ""
    stmt = select(Booking).where(Booking.hotel_id == ctx.hotel_id, Booking.reference == reference)
    if lock:
        stmt = stmt.with_for_update()
    booking = session.scalars(stmt).one_or_none()
    stored = booking.phone if booking is not None else "+000000000000"
    phone_ok = hmac.compare_digest(stored.encode(), phone.encode())
    if booking is None or not phone_ok:
        raise _fail("not_verified", NOT_VERIFIED_MESSAGE)
    return booking


def _constraint_name(exc: DBAPIError) -> str | None:
    diag = getattr(exc.orig, "diag", None)
    return getattr(diag, "constraint_name", None)


def _is_overlap(exc: DBAPIError) -> bool:
    return isinstance(exc.orig, pg_errors.ExclusionViolation)


def _must_retry(exc: DBAPIError) -> bool:
    """Retry the same room: a random reference clashed, or two writers deadlocked.

    Two transactions inserting overlapping rows each check the other's uncommitted row, so
    Postgres can report a deadlock instead of an exclusion violation; after the retry the
    survivor's row is committed and the check gives a clean answer.
    """
    if isinstance(exc.orig, pg_errors.DeadlockDetected):
        return True
    return (
        isinstance(exc.orig, pg_errors.UniqueViolation)
        and _constraint_name(exc) == "bookings_hotel_reference"
    )


def _on_first_free_room(
    session: Session, candidates: Sequence[Room], write: Callable[[Room], T]
) -> T:
    """Run ``write(room)`` in a savepoint on the first room the exclusion constraint accepts.

    BR-12: the database decides; app-level availability is only a pre-check.
    """
    for room in candidates:
        # Queue writers per room so racing inserts don't deadlock inside the exclusion check.
        # Candidates are in room-number order for every writer, so these locks can't cycle.
        # The lock only orders the race; the constraint still decides who wins.
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": str(room.id)}
        )
        for _ in range(MAX_ATTEMPTS_PER_ROOM):
            try:
                with session.begin_nested():
                    result = write(room)
                    session.flush()
                return result
            except DBAPIError as exc:
                if _must_retry(exc):
                    continue
                if _is_overlap(exc):
                    break  # someone else took this room first; try the next one
                raise
    raise _fail(
        "no_longer_available",
        "Sorry, that room was just booked by someone else and is no longer available.",
    )


def _insert_booking(session: Session, candidates: Sequence[Room], **values: Any) -> Booking:
    def write(room: Room) -> Booking:
        booking = Booking(room_id=room.id, reference=rules.new_reference(), **values)
        session.add(booking)
        return booking

    return _on_first_free_room(session, candidates, write)


def _record_write(
    session: Session,
    ctx: ToolContext,
    *,
    tool: str,
    action: str,
    booking: Booking,
    args: dict[str, Any],
    result: BaseModel,
) -> None:
    """SEC-09 audit row (+ conversation tool log for BR-43). Phones are masked (SEC-08)."""
    safe_args = {k: (rules.mask_phone(v) if k == "phone" else v) for k, v in args.items()}
    detail = {"reference": booking.reference, "args": safe_args}
    session.add(
        AuditLog(
            hotel_id=ctx.hotel_id,
            actor=ctx.actor,
            action=action,
            entity="booking",
            entity_id=booking.id,
            detail_json=detail,
        )
    )
    if ctx.conversation_id is not None:
        session.add(
            ToolCall(
                hotel_id=ctx.hotel_id,
                conversation_id=ctx.conversation_id,
                tool=tool,
                args_json=safe_args,
                result_json=result.model_dump(mode="json"),
                ok=True,
            )
        )
    session.flush()


# --------------------------------------------------------------------------- read tools


def get_hotel_rules(ctx: ToolContext, *, engine: Engine | None = None) -> HotelRules | BookingError:
    return _run(ctx, lambda s: _hotel_rules(s, ctx), engine)


def get_room_types(
    ctx: ToolContext, *, engine: Engine | None = None
) -> list[RoomTypeInfo] | BookingError:
    def fn(s: Session) -> list[RoomTypeInfo]:
        return [
            RoomTypeInfo(
                name=rt.name,
                capacity_adults=rt.capacity_adults,
                capacity_children=rt.capacity_children,
                description=rt.description,
                nightly_price=rt.nightly_price,
                image_url=rt.image_url,
            )
            for rt in _room_types(s, ctx)
        ]

    return _run(ctx, fn, engine)


def check_availability(
    ctx: ToolContext,
    args: CheckAvailabilityArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> Availability | BookingError:
    """BR-11, BR-13, BR-14, BR-15: free rooms per type with price and party fit."""

    def fn(s: Session) -> Availability:
        hotel = _hotel_rules(s, ctx)
        today = rules.hotel_today(_now(now), hotel)
        n = rules.validate_stay_dates(args.check_in_date, args.check_out_date, today, hotel)
        only = _room_type_by_name(s, ctx, args.room_type) if args.room_type else None
        types = _availability(
            s, ctx, hotel, args.check_in_date, args.check_out_date, args.adults, args.children, only
        )
        return Availability(
            check_in_date=args.check_in_date,
            check_out_date=args.check_out_date,
            nights=n,
            room_types=types,
        )

    return _run(ctx, fn, engine)


def get_price_quote(
    ctx: ToolContext, args: PriceQuoteArgs, *, engine: Engine | None = None
) -> PriceQuote | BookingError:
    """BR-13: price breakdown from the database."""

    def fn(s: Session) -> PriceQuote:
        rt = _room_type_by_name(s, ctx, args.room_type)
        n = rules.nights(args.check_in_date, args.check_out_date)
        return PriceQuote(
            room_type=rt.name,
            check_in_date=args.check_in_date,
            check_out_date=args.check_out_date,
            nights=n,
            nightly_price=rt.nightly_price,
            price_total=rules.price_total(rt.nightly_price, n),
        )

    return _run(ctx, fn, engine)


def find_booking(
    ctx: ToolContext, args: IdentityArgs, *, engine: Engine | None = None
) -> BookingSummary | BookingError:
    """BR-21: booking summary only if reference and phone both match."""

    def fn(s: Session) -> BookingSummary:
        return _summary(s, ctx, _hotel_rules(s, ctx), _verify(s, ctx, args, lock=False))

    return _run(ctx, fn, engine)


# --------------------------------------------------------------------------- create (BR-10..19)


def _plan_new(
    s: Session, ctx: ToolContext, args: NewBookingArgs, now: datetime
) -> tuple[HotelRules, RoomType, list[Room], int]:
    hotel = _hotel_rules(s, ctx)
    today = rules.hotel_today(now, hotel)
    n = rules.validate_stay_dates(args.check_in_date, args.check_out_date, today, hotel)
    rt = _room_type_by_name(s, ctx, args.room_type)
    if not rules.fits_party(rt.capacity_adults, rt.capacity_children, args.adults, args.children):
        alts = _alternatives(
            s,
            ctx,
            hotel,
            rt,
            args.check_in_date,
            args.check_out_date,
            args.adults,
            args.children,
            today,
        )
        raise _fail(
            "party_too_large",
            f"A {rt.name} room holds up to {rt.capacity_adults} adults and "
            f"{rt.capacity_children} children. Consider a larger room type or a second booking.",
            Alternatives(other_room_types=alts.other_room_types),
        )
    start_at, end_at = rules.stay_range(args.check_in_date, args.check_out_date, hotel)
    free = _free_rooms(s, ctx, rt.id, start_at, end_at)
    if not free:
        raise _fail(
            "not_available",
            f"No {rt.name} rooms are free for those dates.",
            _alternatives(
                s,
                ctx,
                hotel,
                rt,
                args.check_in_date,
                args.check_out_date,
                args.adults,
                args.children,
                today,
            ),
        )
    return hotel, rt, free, n


def create_booking(
    ctx: ToolContext,
    args: NewBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> BookingSummary | BookingError:
    """Confirm-gate write: book one room (BR-10..BR-19). Double booking is stopped by BR-12."""

    def fn(s: Session) -> BookingSummary:
        hotel, rt, free, n = _plan_new(s, ctx, args, _now(now))
        start_at, end_at = rules.stay_range(args.check_in_date, args.check_out_date, hotel)
        booking = _insert_booking(
            s,
            free,
            hotel_id=ctx.hotel_id,
            guest_name=args.guest_name,
            phone=args.phone,
            email=args.email,
            start_at=start_at,
            end_at=end_at,
            adults=args.adults,
            children=args.children,
            status="confirmed",
            price_total=rules.price_total(rt.nightly_price, n),
            payment_status="pay_at_hotel",  # BR-19
            channel=ctx.channel,
            conversation_id=ctx.conversation_id,
        )
        summary = _summary(s, ctx, hotel, booking)
        _record_write(
            s,
            ctx,
            tool="create_booking",
            action="booking.create",
            booking=booking,
            args=args.model_dump(mode="json"),
            result=summary,
        )
        return summary

    return _run(ctx, fn, engine)


# --------------------------------------------------------------------------- change (BR-30)


def _plan_change(
    s: Session, ctx: ToolContext, args: ChangeBookingArgs, now: datetime, *, lock: bool
) -> tuple[HotelRules, Booking, RoomType, list[Room], date, date, Decimal]:
    hotel = _hotel_rules(s, ctx)
    booking = _verify(s, ctx, args, lock=lock)
    if booking.status != "confirmed":
        raise _fail("invalid_status", f"Booking {booking.reference} can't be changed now.")
    # SPEC v1.6: date and room-type changes follow the cancel cutoff; after it, hand off.
    if not rules.can_cancel(now, booking.start_at, hotel):
        raise _fail(
            "after_cutoff",
            "This booking is past the change cutoff. The manager will contact you shortly.",
        )
    cur_room = s.scalars(
        select(Room).where(Room.hotel_id == ctx.hotel_id, Room.id == booking.room_id)
    ).one()
    cur_ci, cur_co = rules.local_dates(booking.start_at, booking.end_at, hotel)
    ci = args.new_check_in_date or cur_ci
    co = args.new_check_out_date or cur_co
    today = rules.hotel_today(now, hotel)
    n = rules.validate_stay_dates(ci, co, today, hotel)
    if args.new_room_type:
        rt = _room_type_by_name(s, ctx, args.new_room_type)
    else:
        rt = s.scalars(
            select(RoomType).where(
                RoomType.hotel_id == ctx.hotel_id, RoomType.id == cur_room.room_type_id
            )
        ).one()
    if not rules.fits_party(
        rt.capacity_adults, rt.capacity_children, booking.adults, booking.children
    ):
        raise _fail("party_too_large", f"A {rt.name} room is too small for this party.")
    start_at, end_at = rules.stay_range(ci, co, hotel)
    # BR-30: availability as if the current booking were released.
    free = _free_rooms(s, ctx, rt.id, start_at, end_at, exclude_booking_ids=[booking.id])
    if not free:
        raise _fail(
            "not_available",
            f"No {rt.name} rooms are free for those dates. "
            "You can keep or cancel the current booking.",
            _alternatives(
                s,
                ctx,
                hotel,
                rt,
                ci,
                co,
                booking.adults,
                booking.children,
                today,
                exclude_booking_ids=[booking.id],
            ),
        )
    # Keep the guest's current room when it is still free and of the right type.
    free.sort(key=lambda r: (r.id != cur_room.id, r.number))
    return hotel, booking, rt, free, ci, co, rules.price_total(rt.nightly_price, n)


def quote_change(
    ctx: ToolContext,
    args: ChangeBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> ChangeQuote | BookingError:
    """BR-30 read-back for ``propose_change``. Writes nothing."""

    def fn(s: Session) -> ChangeQuote:
        _, booking, rt, free, ci, co, price = _plan_change(s, ctx, args, _now(now), lock=False)
        return ChangeQuote(
            reference=booking.reference,
            kind="change",
            room_type=rt.name,
            room_number=free[0].number,
            same_room=free[0].id == booking.room_id,
            check_in_date=ci,
            check_out_date=co,
            nights=(co - ci).days,
            price_total=price,
            previous_price_total=booking.price_total,
        )

    return _run(ctx, fn, engine)


def change_booking(
    ctx: ToolContext,
    args: ChangeBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> BookingSummary | BookingError:
    """Confirm-gate write for BR-30: one transaction, booking row locked, re-checked."""

    def fn(s: Session) -> BookingSummary:
        hotel, booking, rt, free, ci, co, price = _plan_change(s, ctx, args, _now(now), lock=True)
        start_at, end_at = rules.stay_range(ci, co, hotel)

        def write(room: Room) -> Booking:
            booking.room_id = room.id
            booking.start_at = start_at
            booking.end_at = end_at
            booking.price_total = price
            return booking

        _on_first_free_room(s, free, write)
        summary = _summary(s, ctx, hotel, booking)
        _record_write(
            s,
            ctx,
            tool="change_booking",
            action="booking.change",
            booking=booking,
            args=args.model_dump(mode="json"),
            result=summary,
        )
        return summary

    return _run(ctx, fn, engine)


# --------------------------------------------------------------------------- extend (BR-31)


def _plan_extend(
    s: Session, ctx: ToolContext, args: ExtendBookingArgs, now: datetime, *, lock: bool
) -> tuple[HotelRules, Booking, RoomType, list[Room], date, date, Decimal]:
    hotel = _hotel_rules(s, ctx)
    booking = _verify(s, ctx, args, lock=lock)
    if booking.status not in ACTIVE_STATUSES:
        raise _fail("invalid_status", f"Booking {booking.reference} can't be extended.")
    cur_room = s.scalars(
        select(Room).where(Room.hotel_id == ctx.hotel_id, Room.id == booking.room_id)
    ).one()
    rt = s.scalars(
        select(RoomType).where(
            RoomType.hotel_id == ctx.hotel_id, RoomType.id == cur_room.room_type_id
        )
    ).one()
    _, cur_co = rules.local_dates(booking.start_at, booking.end_at, hotel)
    ci, co = cur_co, args.new_check_out_date
    if co <= ci:
        raise _fail("min_stay", f"The new checkout must be after {ci.isoformat()}.")
    today = rules.hotel_today(now, hotel)
    n = rules.validate_stay_dates(ci, co, today, hotel)
    start_at, end_at = rules.stay_range(ci, co, hotel)
    free = _free_rooms(s, ctx, rt.id, start_at, end_at)
    if not free:
        raise _fail(
            "not_available",
            f"No {rt.name} room is free to extend until {co.isoformat()}.",
            _alternatives(s, ctx, hotel, rt, ci, co, booking.adults, booking.children, today),
        )
    free.sort(key=lambda r: (r.id != cur_room.id, r.number))  # same room if free (BR-31)
    return hotel, booking, rt, free, ci, co, rules.price_total(rt.nightly_price, n)


def quote_extend(
    ctx: ToolContext,
    args: ExtendBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> ChangeQuote | BookingError:
    """BR-31 read-back for ``propose_change`` (extension). Writes nothing."""

    def fn(s: Session) -> ChangeQuote:
        _, booking, rt, free, ci, co, price = _plan_extend(s, ctx, args, _now(now), lock=False)
        return ChangeQuote(
            reference=booking.reference,
            kind="extend",
            room_type=rt.name,
            room_number=free[0].number,
            same_room=free[0].id == booking.room_id,
            check_in_date=ci,
            check_out_date=co,
            nights=(co - ci).days,
            price_total=price,
            previous_price_total=booking.price_total,
        )

    return _run(ctx, fn, engine)


def extend_booking(
    ctx: ToolContext,
    args: ExtendBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> BookingSummary | BookingError:
    """Confirm-gate write for BR-31: a new booking linked by ``extends_booking_id``."""

    def fn(s: Session) -> BookingSummary:
        hotel, booking, _, free, ci, co, price = _plan_extend(s, ctx, args, _now(now), lock=True)
        start_at, end_at = rules.stay_range(ci, co, hotel)
        new = _insert_booking(
            s,
            free,
            hotel_id=ctx.hotel_id,
            guest_name=booking.guest_name,
            phone=booking.phone,
            email=booking.email,
            start_at=start_at,
            end_at=end_at,
            adults=booking.adults,
            children=booking.children,
            status="confirmed",
            price_total=price,
            payment_status="pay_at_hotel",
            extends_booking_id=booking.id,
            channel=booking.channel,
            conversation_id=ctx.conversation_id,
        )
        summary = _summary(s, ctx, hotel, new)
        _record_write(
            s,
            ctx,
            tool="extend_booking",
            action="booking.extend",
            booking=new,
            args=args.model_dump(mode="json"),
            result=summary,
        )
        return summary

    return _run(ctx, fn, engine)


# --------------------------------------------------------------------------- cancel (BR-32)


def _plan_cancel(
    s: Session, ctx: ToolContext, args: CancelBookingArgs, now: datetime, *, lock: bool
) -> tuple[HotelRules, Booking]:
    hotel = _hotel_rules(s, ctx)
    booking = _verify(s, ctx, args, lock=lock)
    if booking.status != "confirmed":
        raise _fail("invalid_status", f"Booking {booking.reference} can't be cancelled now.")
    if not rules.can_cancel(now, booking.start_at, hotel):
        raise _fail(
            "after_cutoff",
            "This booking is past the cancellation cutoff. The manager will contact you shortly.",
        )
    return hotel, booking


def quote_cancel(
    ctx: ToolContext,
    args: CancelBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> CancelQuote | BookingError:
    """BR-32 read-back for ``propose_cancel``; ``after_cutoff`` means hand-off. Writes nothing."""

    def fn(s: Session) -> CancelQuote:
        hotel, booking = _plan_cancel(s, ctx, args, _now(now), lock=False)
        ci, co = rules.local_dates(booking.start_at, booking.end_at, hotel)
        return CancelQuote(
            reference=booking.reference,
            check_in_date=ci,
            check_out_date=co,
            cancel_deadline=rules.cancel_deadline(booking.start_at, hotel),
        )

    return _run(ctx, fn, engine)


def cancel_booking(
    ctx: ToolContext,
    args: CancelBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> BookingSummary | BookingError:
    """Confirm-gate write for BR-32. The cutoff is checked again inside the transaction."""

    def fn(s: Session) -> BookingSummary:
        hotel, booking = _plan_cancel(s, ctx, args, _now(now), lock=True)
        booking.status = "cancelled"
        s.flush()
        summary = _summary(s, ctx, hotel, booking)
        _record_write(
            s,
            ctx,
            tool="cancel_booking",
            action="booking.cancel",
            booking=booking,
            args=args.model_dump(mode="json"),
            result=summary,
        )
        return summary

    return _run(ctx, fn, engine)
