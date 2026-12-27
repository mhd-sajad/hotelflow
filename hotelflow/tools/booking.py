"""Booking engine (BR-10..BR-19, BR-30..BR-33) on top of tenant sessions.

Every public function:

* takes a :class:`ToolContext` (hotel and role injected by code, SEC-02),
* validates its arguments with the Pydantic models of ``tools/contracts.py`` (SPEC §5.9), which
  never carry ``hotel_id``,
* runs in one ``tenant_session`` transaction (SEC-04) and also filters by ``hotel_id`` (SEC-03),
* returns a typed result or a :class:`~hotelflow.tools.contracts.ToolError` (``BookingError``
  here); it never raises to the caller for a broken business rule.

Read/quote functions (``check_availability``, ``get_price_quote``, ``quote_*``) never write.
Write functions (``create_booking``, ``change_booking``, ``extend_booking``, ``cancel_booking``)
are for the reservation workflow's ``execute`` node only (BR-20, SPEC §5.8); the ``propose_*``
tools (``tools/proposals.py``) use the ``quote_*`` functions here. Every executed write adds an
``audit_log`` row and, inside a conversation, a ``tool_calls`` row (SEC-09) in the same
transaction.

Idempotency (SPEC §5.8, AC-15): every write takes the pending action's ``idempotency_key``.
Writers with the same key queue on a transaction advisory lock, then look for an earlier result:
``create_booking`` finds the booking whose ``bookings.idempotency_key`` is the key (unique per
hotel); change, extend and cancel find the ``audit_log`` row that recorded the key (unique per
hotel) and return the result stored in it. A repeat therefore returns the first result and
writes nothing. ``expires_at`` (10 minutes after the read-back) is checked after that lookup: an
expired pending action that never ran is ``expired_action``, so the workflow re-quotes.

Extras (BR-70..BR-73): ``get_extras`` lists what the hotel sells; quotes, bookings and changes
price each requested extra from the ``extras`` table at quote time and store it in
``booking_extras``, so ``bookings.price_total`` = room + extras (AC-16).
"""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, TypeVar

from psycopg import errors as pg_errors
from pydantic import BaseModel
from sqlalchemy import Engine, and_, delete, exists, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from hotelflow.db.models import (
    AuditLog,
    Booking,
    BookingExtra,
    Extra,
    Hotel,
    Room,
    RoomType,
    ToolCall,
)
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking_rules as rules
from hotelflow.tools.booking_rules import ACTIVE_STATUSES, BookingRuleError, HotelRules
from hotelflow.tools.context import ToolContext
from hotelflow.tools.contracts import (
    Alternatives,
    Availability,
    BookingSummary,
    CancelBookingArgs,
    CancelQuote,
    ChangeBookingArgs,
    ChangeQuote,
    CheckAvailabilityArgs,
    DateOption,
    DroppedExtra,
    ErrorCode,
    ExtendBookingArgs,
    ExtraInfo,
    ExtraLine,
    ExtraRequest,
    HotelRulesInfo,
    IdentityArgs,
    NewBookingArgs,
    PriceQuote,
    PriceQuoteArgs,
    RoomTypeAvailability,
    RoomTypeInfo,
    ToolError,
)

# Day 1 name, kept so existing callers (tools/rag.py, tests) need no change.
BookingError = ToolError

NOT_VERIFIED_MESSAGE = "Sorry, I couldn't verify those details."  # BR-22, exact text
MAX_ATTEMPTS_PER_ROOM = 5
ALTERNATIVE_DATE_WINDOW_DAYS = 14
MAX_ALTERNATIVE_DATES = 3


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


# --------------------------------------------------------------------------- extras (BR-70..73)


def _active_extras(session: Session, ctx: ToolContext) -> list[Extra]:
    return list(
        session.scalars(
            select(Extra)
            .where(Extra.hotel_id == ctx.hotel_id, Extra.active.is_(True))
            .order_by(Extra.name)
        )
    )


def _match_key(text_: str) -> str:
    return "_".join(text_.strip().lower().replace("-", " ").split())


def _booked_extras(session: Session, ctx: ToolContext, booking_id: uuid.UUID) -> list[BookingExtra]:
    return list(
        session.scalars(
            select(BookingExtra).where(
                BookingExtra.hotel_id == ctx.hotel_id, BookingExtra.booking_id == booking_id
            )
        )
    )


def _price_extras(
    session: Session,
    ctx: ToolContext,
    requests: Sequence[ExtraRequest],
    n_nights: int,
    guests: int,
) -> list[ExtraLine]:
    """Price each requested extra from the database at today's price (BR-71, BR-73).

    Every extra must be an active extra of this hotel, also on a change (owner, 14 Dec: changes
    re-price everything). Unknown or switched-off extras are ``unknown_extra`` (BR-74); the
    guest's text is not echoed back into the model's context.
    """
    if not requests:
        return []
    candidates = _active_extras(session, ctx)
    by_key = {e.key: e for e in candidates} | {_match_key(e.name): e for e in candidates}
    lines: list[ExtraLine] = []
    for req in requests:
        extra = by_key.get(_match_key(req.extra))
        if extra is None:
            raise _fail(
                "unknown_extra",
                "We don't offer one of the requested extras. get_extras lists what we offer.",
            )
        if any(line.key == extra.key for line in lines):
            raise _fail("invalid_request", f"{extra.name} is listed twice.")
        unit = extra.unit
        if unit == "per_guest_per_night":
            count = req.count if req.count is not None else guests
            if count > guests:
                raise _fail(
                    "invalid_request",
                    f"{extra.name} can be added for at most {guests} guest(s) on this booking.",
                )
        else:
            count = req.count if req.count is not None else 1
        unit_price = extra.price
        units = rules.extra_units(unit, count, n_nights)  # type: ignore[arg-type]
        lines.append(
            ExtraLine(
                key=extra.key,
                name=extra.name,
                unit=unit,  # type: ignore[arg-type]
                count=count,
                nights=n_nights,
                quantity=units,
                unit_price=unit_price,
                total_price=rules.extra_total(unit_price, units),
            )
        )
    return lines


def _extras_total(lines: Sequence[ExtraLine]) -> Decimal:
    return sum((line.total_price for line in lines), Decimal("0.00"))


def _booked_lines(
    session: Session, ctx: ToolContext, booking: Booking, n_nights: int
) -> list[ExtraLine]:
    """The extras stored on a booking, as quote lines (for summaries)."""
    return booked_lines(session, ctx, {booking.id: n_nights})[booking.id]


def booked_lines(
    session: Session, ctx: ToolContext, nights: Mapping[uuid.UUID, int]
) -> dict[uuid.UUID, list[ExtraLine]]:
    """The stored extras of many bookings (id → nights) in one query, as quote lines per id."""
    lines: dict[uuid.UUID, list[ExtraLine]] = {booking_id: [] for booking_id in nights}
    rows = session.execute(
        select(BookingExtra, Extra)
        .join(Extra, and_(Extra.id == BookingExtra.extra_id, Extra.hotel_id == ctx.hotel_id))
        .where(BookingExtra.hotel_id == ctx.hotel_id, BookingExtra.booking_id.in_(nights))
        .order_by(Extra.name)
    ).all()
    for be, extra in rows:
        per_stay = extra.unit == "per_stay"
        n_nights = nights[be.booking_id]
        lines[be.booking_id].append(
            ExtraLine(
                key=extra.key,
                name=extra.name,
                unit=extra.unit,  # type: ignore[arg-type]
                count=be.quantity if per_stay else be.quantity // max(n_nights, 1),
                nights=n_nights,
                quantity=be.quantity,
                unit_price=be.unit_price,
                total_price=be.total_price,
            )
        )
    return lines


def _keep_requests(
    session: Session,
    ctx: ToolContext,
    booked: Sequence[BookingExtra],
    n_nights: int,
    *,
    nightly_only: bool = False,
) -> tuple[list[ExtraRequest], list[Extra]]:
    """The booking's current extras as requests: a change keeps them (BR-72), an extension
    copies them (BR-31; ``nightly_only`` leaves out one-off ``per_stay`` extras).

    Extras the hotel has switched off since are returned separately: they are dropped, never a
    reason to refuse the change or extension, and the read-back says so (owner, 14 Dec).
    """
    if not booked:
        return [], []
    extras = {
        e.id: e
        for e in session.scalars(
            select(Extra).where(
                Extra.hotel_id == ctx.hotel_id, Extra.id.in_([b.extra_id for b in booked])
            )
        )
    }
    keep: list[ExtraRequest] = []
    dropped: list[Extra] = []
    for b in booked:
        extra = extras[b.extra_id]
        if nightly_only and extra.unit == "per_stay":
            continue
        if not extra.active:
            dropped.append(extra)
            continue
        count = b.quantity if extra.unit == "per_stay" else b.quantity // max(n_nights, 1)
        keep.append(ExtraRequest(extra=extra.key, count=max(count, 1)))
    return keep, dropped


def _store_extras(
    session: Session, ctx: ToolContext, booking: Booking, lines: Sequence[ExtraLine]
) -> None:
    """Replace the booking's extras with ``lines`` (same transaction as the booking write)."""
    session.execute(
        delete(BookingExtra).where(
            BookingExtra.hotel_id == ctx.hotel_id, BookingExtra.booking_id == booking.id
        )
    )
    if not lines:
        return
    rows = session.execute(
        select(Extra.key, Extra.id).where(
            Extra.hotel_id == ctx.hotel_id, Extra.key.in_([line.key for line in lines])
        )
    )
    ids = {key: extra_id for key, extra_id in rows}
    for line in lines:
        session.add(
            BookingExtra(
                hotel_id=ctx.hotel_id,
                booking_id=booking.id,
                extra_id=ids[line.key],
                quantity=line.quantity,
                unit_price=line.unit_price,
                total_price=line.total_price,
            )
        )
    session.flush()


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
    lines = _booked_lines(session, ctx, b, (co - ci).days)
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
        extras=lines,
        extras_total=_extras_total(lines),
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
    idempotency_key: uuid.UUID | None = None,
) -> None:
    """SEC-09 audit row (+ conversation tool log for BR-43). Phones are masked (SEC-08).

    With a key, the audit row also stores the key and the result, so a repeat of the same
    pending action returns this result (SPEC §5.8).
    """
    safe_args = {k: (rules.mask_phone(v) if k == "phone" else v) for k, v in args.items()}
    detail: dict[str, Any] = {"reference": booking.reference, "args": safe_args}
    if idempotency_key is not None:
        detail["idempotency_key"] = str(idempotency_key)
        detail["result"] = result.model_dump(mode="json")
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


# --------------------------------------------------------------------------- idempotency (§5.8)


def _lock_key(session: Session, key: uuid.UUID | None) -> None:
    """Queue writers of the same pending action, so a double "yes" can't race (AC-15)."""
    if key is not None:
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"idem:{key}"}
        )


def _earlier_result(session: Session, ctx: ToolContext, key: uuid.UUID | None) -> Any:
    """The result recorded for this key by an earlier change, extension or cancel, if any."""
    if key is None:
        return None
    detail = session.scalars(
        select(AuditLog.detail_json).where(
            AuditLog.hotel_id == ctx.hotel_id,
            AuditLog.detail_json["idempotency_key"].astext == str(key),
        )
    ).first()
    return BookingSummary.model_validate(detail["result"]) if detail else None


def _check_not_expired(now: datetime, expires_at: datetime | None) -> None:
    if expires_at is not None and now > expires_at:
        raise _fail(
            "expired_action",
            "This offer has expired. I'll check availability and the price again.",
        )


# --------------------------------------------------------------------------- read tools


def get_hotel_rules(
    ctx: ToolContext, *, now: datetime | None = None, engine: Engine | None = None
) -> HotelRulesInfo | BookingError:
    """BR-02, BR-15, BR-32 settings and the hotel's local date and time (BR-51)."""

    def fn(s: Session) -> HotelRulesInfo:
        hotel = _hotel_rules(s, ctx)
        return HotelRulesInfo(
            timezone=hotel.timezone,
            checkin_time=hotel.checkin_time,
            checkout_time=hotel.checkout_time,
            cancel_cutoff_h=hotel.cancel_cutoff_h,
            max_advance_days=hotel.max_advance_days,
            local_now=_now(now).astimezone(hotel.tz),
        )

    return _run(ctx, fn, engine)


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


def get_extras(ctx: ToolContext, *, engine: Engine | None = None) -> list[ExtraInfo] | BookingError:
    """BR-70, BR-71: the extras this hotel offers now, with price and unit, from the database."""

    def fn(s: Session) -> list[ExtraInfo]:
        return [
            ExtraInfo(
                key=e.key,
                name=e.name,
                description=e.description,
                price=e.price,
                unit=e.unit,  # type: ignore[arg-type]
            )
            for e in _active_extras(s, ctx)
        ]

    return _run(ctx, fn, engine)


def check_availability(
    ctx: ToolContext,
    args: CheckAvailabilityArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> Availability | BookingError:
    """BR-11, BR-13, BR-14, BR-15: free rooms per type with price and party fit.

    Without ``room_type``: every type with its free-room count and party fit. With one: that
    type, or ``party_too_large`` / ``not_available`` with alternatives (BR-14, BR-33).
    """

    def fn(s: Session) -> Availability:
        hotel = _hotel_rules(s, ctx)
        today = rules.hotel_today(_now(now), hotel)
        n = rules.validate_stay_dates(args.check_in, args.check_out, today, hotel)
        only = _room_type_by_name(s, ctx, args.room_type) if args.room_type else None
        types = _availability(
            s, ctx, hotel, args.check_in, args.check_out, args.adults, args.children, only
        )
        if only is not None and not (types[0].fits_party and types[0].available_rooms > 0):
            alts = _alternatives(
                s,
                ctx,
                hotel,
                only,
                args.check_in,
                args.check_out,
                args.adults,
                args.children,
                today,
            )
            if not types[0].fits_party:
                raise _fail(
                    "party_too_large",
                    f"A {only.name} room holds up to {only.capacity_adults} adults and "
                    f"{only.capacity_children} children.",
                    Alternatives(other_room_types=alts.other_room_types),
                )
            raise _fail("not_available", f"No {only.name} rooms are free for those dates.", alts)
        return Availability(
            check_in_date=args.check_in,
            check_out_date=args.check_out,
            nights=n,
            room_types=types,
        )

    return _run(ctx, fn, engine)


def get_price_quote(
    ctx: ToolContext, args: PriceQuoteArgs, *, engine: Engine | None = None
) -> PriceQuote | BookingError:
    """BR-13, BR-73: room + each extra, priced from the database now. Writes nothing."""

    def fn(s: Session) -> PriceQuote:
        rt = _room_type_by_name(s, ctx, args.room_type)
        n = rules.nights(args.check_in, args.check_out)
        lines = _price_extras(s, ctx, args.extras, n, args.adults + args.children)
        return _quote(rt, args.check_in, args.check_out, n, args.adults, args.children, lines)

    return _run(ctx, fn, engine)


def _quote(
    rt: RoomType,
    ci: date,
    co: date,
    n: int,
    adults: int,
    children: int,
    lines: list[ExtraLine],
) -> PriceQuote:
    room_total = rules.price_total(rt.nightly_price, n)
    extras_total = _extras_total(lines)
    return PriceQuote(
        room_type=rt.name,
        check_in_date=ci,
        check_out_date=co,
        nights=n,
        adults=adults,
        children=children,
        nightly_price=rt.nightly_price,
        room_total=room_total,
        extras=lines,
        extras_total=extras_total,
        price_total=room_total + extras_total,
    )


def find_booking(
    ctx: ToolContext, args: IdentityArgs, *, engine: Engine | None = None
) -> BookingSummary | BookingError:
    """BR-21: booking summary only if reference and phone both match."""

    def fn(s: Session) -> BookingSummary:
        return _summary(s, ctx, _hotel_rules(s, ctx), _verify(s, ctx, args, lock=False))

    return _run(ctx, fn, engine)


def summary_by_reference(
    ctx: ToolContext, reference: str, *, engine: Engine | None = None
) -> BookingSummary | BookingError:
    """The stored booking behind a reference, **for code only** (not an LLM tool, not in
    ``TOOL_CONTRACTS``). The chat API calls it with a reference taken from this turn's tool log
    (a write that just succeeded), never from guest text, to draw the confirmation card (§8.1,
    AC-16): the total shown is the stored ``price_total``.
    """

    def fn(s: Session) -> BookingSummary:
        b = s.scalars(
            select(Booking).where(
                Booking.hotel_id == ctx.hotel_id,
                Booking.reference == rules.normalize_reference(reference),
            )
        ).one_or_none()
        if b is None:
            raise _fail("invalid_request", "No booking with that reference.")
        return _summary(s, ctx, _hotel_rules(s, ctx), b)

    return _run(ctx, fn, engine)


# --------------------------------------------------------------------------- create (BR-10..19)


def _plan_new(
    s: Session, ctx: ToolContext, args: NewBookingArgs, now: datetime
) -> tuple[HotelRules, RoomType, list[Room], int, list[ExtraLine]]:
    hotel = _hotel_rules(s, ctx)
    today = rules.hotel_today(now, hotel)
    n = rules.validate_stay_dates(args.check_in, args.check_out, today, hotel)
    rt = _room_type_by_name(s, ctx, args.room_type)
    if not rules.fits_party(rt.capacity_adults, rt.capacity_children, args.adults, args.children):
        alts = _alternatives(
            s,
            ctx,
            hotel,
            rt,
            args.check_in,
            args.check_out,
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
    start_at, end_at = rules.stay_range(args.check_in, args.check_out, hotel)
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
                args.check_in,
                args.check_out,
                args.adults,
                args.children,
                today,
            ),
        )
    lines = _price_extras(s, ctx, args.extras, n, args.adults + args.children)
    return hotel, rt, free, n, lines


def quote_booking(
    ctx: ToolContext,
    args: NewBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> PriceQuote | BookingError:
    """Read-back for ``propose_booking``: every create check, room + extras. Writes nothing."""

    def fn(s: Session) -> PriceQuote:
        _, rt, _, n, lines = _plan_new(s, ctx, args, _now(now))
        return _quote(rt, args.check_in, args.check_out, n, args.adults, args.children, lines)

    return _run(ctx, fn, engine)


def create_booking(
    ctx: ToolContext,
    args: NewBookingArgs,
    *,
    idempotency_key: uuid.UUID | None = None,
    expires_at: datetime | None = None,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> BookingSummary | BookingError:
    """Confirm-gate write: book one room (BR-10..BR-19) with its extras (BR-73).

    Double booking is stopped by BR-12. The stored total is room + extras (AC-16). A repeat
    with the same ``idempotency_key`` returns the first booking (SPEC §5.8).
    """

    def fn(s: Session) -> BookingSummary:
        _lock_key(s, idempotency_key)
        if idempotency_key is not None:
            first = s.scalars(
                select(Booking).where(
                    Booking.hotel_id == ctx.hotel_id, Booking.idempotency_key == idempotency_key
                )
            ).one_or_none()
            if first is not None:
                return _summary(s, ctx, _hotel_rules(s, ctx), first)
        _check_not_expired(_now(now), expires_at)
        hotel, rt, free, n, lines = _plan_new(s, ctx, args, _now(now))
        start_at, end_at = rules.stay_range(args.check_in, args.check_out, hotel)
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
            price_total=rules.price_total(rt.nightly_price, n) + _extras_total(lines),
            payment_status="pay_at_hotel",  # BR-19
            channel=ctx.channel,
            conversation_id=ctx.conversation_id,
            idempotency_key=idempotency_key,
        )
        _store_extras(s, ctx, booking, lines)
        summary = _summary(s, ctx, hotel, booking)
        _record_write(
            s,
            ctx,
            tool="create_booking",
            action="booking.create",
            booking=booking,
            args=args.model_dump(mode="json"),
            result=summary,
            idempotency_key=idempotency_key,
        )
        return summary

    return _run(ctx, fn, engine)


# --------------------------------------------------------------------------- change (BR-30)


def _plan_change(
    s: Session, ctx: ToolContext, args: ChangeBookingArgs, now: datetime, *, lock: bool
) -> tuple[
    HotelRules, Booking, RoomType, list[Room], date, date, Decimal, list[ExtraLine], list[Extra]
]:
    """BR-30 + BR-72. Returns the new room total, the new extras lines and the switched-off
    extras that were dropped from the booking.

    A change re-prices the room and every extra at today's prices, like the Day 1 rule for rooms
    (owner, 14 Dec); the read-back shows the new total next to the old one.
    """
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
    ci = args.new_check_in or cur_ci
    co = args.new_check_out or cur_co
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
    cur_n = (cur_co - cur_ci).days
    room_total = rules.price_total(rt.nightly_price, n)
    kept, dropped = _keep_requests(s, ctx, _booked_extras(s, ctx, booking.id), cur_n)
    if args.extras is not None:
        # The guest's full new list. A switched-off extra that is already on the booking is
        # dropped like a kept one; any other extra not on sale is still unknown_extra (BR-74).
        off = {e.key for e in dropped} | {_match_key(e.name) for e in dropped}
        requests = [r for r in args.extras if _match_key(r.extra) not in off]
        listed = {_match_key(r.extra) for r in args.extras}
        # Report only the ones the guest asked to keep; unlisted ones they removed themselves.
        dropped = [e for e in dropped if {e.key, _match_key(e.name)} & listed]
    else:
        requests = kept
    lines = _price_extras(s, ctx, requests, n, booking.adults + booking.children)
    return hotel, booking, rt, free, ci, co, room_total, lines, dropped


def _change_quote(
    kind: str,
    booking: Booking,
    rt: RoomType,
    room: Room,
    ci: date,
    co: date,
    room_total: Decimal,
    lines: list[ExtraLine],
    dropped: Sequence[Extra] = (),
) -> ChangeQuote:
    extras_total = _extras_total(lines)
    return ChangeQuote(
        reference=booking.reference,
        kind=kind,  # type: ignore[arg-type]
        room_type=rt.name,
        room_number=room.number,
        same_room=room.id == booking.room_id,
        check_in_date=ci,
        check_out_date=co,
        nights=(co - ci).days,
        room_total=room_total,
        extras=lines,
        extras_total=extras_total,
        price_total=room_total + extras_total,
        previous_price_total=booking.price_total,
        dropped_extras=[DroppedExtra(key=e.key, name=e.name) for e in dropped],
    )


def quote_change(
    ctx: ToolContext,
    args: ChangeBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> ChangeQuote | BookingError:
    """BR-30 read-back for ``propose_change``. Writes nothing."""

    def fn(s: Session) -> ChangeQuote:
        plan = _plan_change(s, ctx, args, _now(now), lock=False)
        _, booking, rt, free, ci, co, room_total, lines, dropped = plan
        return _change_quote("change", booking, rt, free[0], ci, co, room_total, lines, dropped)

    return _run(ctx, fn, engine)


def change_booking(
    ctx: ToolContext,
    args: ChangeBookingArgs,
    *,
    idempotency_key: uuid.UUID | None = None,
    expires_at: datetime | None = None,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> BookingSummary | BookingError:
    """Confirm-gate write for BR-30: one transaction, booking row locked, re-checked."""

    def fn(s: Session) -> BookingSummary:
        _lock_key(s, idempotency_key)
        earlier = _earlier_result(s, ctx, idempotency_key)
        if earlier is not None:
            return earlier
        _check_not_expired(_now(now), expires_at)
        plan = _plan_change(s, ctx, args, _now(now), lock=True)
        hotel, booking, rt, free, ci, co, room_total, lines, _ = plan
        start_at, end_at = rules.stay_range(ci, co, hotel)

        def write(room: Room) -> Booking:
            booking.room_id = room.id
            booking.start_at = start_at
            booking.end_at = end_at
            booking.price_total = room_total + _extras_total(lines)
            return booking

        _on_first_free_room(s, free, write)
        _store_extras(s, ctx, booking, lines)  # same transaction as the booking (BR-30)
        summary = _summary(s, ctx, hotel, booking)
        _record_write(
            s,
            ctx,
            tool="change_booking",
            action="booking.change",
            booking=booking,
            args=args.model_dump(mode="json"),
            result=summary,
            idempotency_key=idempotency_key,
        )
        return summary

    return _run(ctx, fn, engine)


# --------------------------------------------------------------------------- extend (BR-31)


def _plan_extend(
    s: Session, ctx: ToolContext, args: ExtendBookingArgs, now: datetime, *, lock: bool
) -> tuple[
    HotelRules, Booking, RoomType, list[Room], date, date, Decimal, list[ExtraLine], list[Extra]
]:
    """BR-31. The extension copies the booking's per-night extras that are still on sale,
    priced at today's prices for the new nights (owner, 14 Dec). One-off ``per_stay`` extras
    (e.g. an airport transfer) are not copied."""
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
    cur_ci, cur_co = rules.local_dates(booking.start_at, booking.end_at, hotel)
    ci, co = cur_co, args.new_check_out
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
    booked = _booked_extras(s, ctx, booking.id)
    requests, dropped = _keep_requests(s, ctx, booked, (cur_co - cur_ci).days, nightly_only=True)
    lines = _price_extras(s, ctx, requests, n, booking.adults + booking.children)
    room_total = rules.price_total(rt.nightly_price, n)
    return hotel, booking, rt, free, ci, co, room_total, lines, dropped


def quote_extend(
    ctx: ToolContext,
    args: ExtendBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> ChangeQuote | BookingError:
    """BR-31 read-back for ``propose_extend``, with the copied extras. Writes nothing."""

    def fn(s: Session) -> ChangeQuote:
        plan = _plan_extend(s, ctx, args, _now(now), lock=False)
        _, booking, rt, free, ci, co, price, lines, dropped = plan
        return _change_quote("extend", booking, rt, free[0], ci, co, price, lines, dropped)

    return _run(ctx, fn, engine)


def extend_booking(
    ctx: ToolContext,
    args: ExtendBookingArgs,
    *,
    idempotency_key: uuid.UUID | None = None,
    expires_at: datetime | None = None,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> BookingSummary | BookingError:
    """Confirm-gate write for BR-31: a new booking linked by ``extends_booking_id``, with the
    copied per-night extras; total = room + extras (AC-16)."""

    def fn(s: Session) -> BookingSummary:
        _lock_key(s, idempotency_key)
        earlier = _earlier_result(s, ctx, idempotency_key)
        if earlier is not None:
            return earlier
        _check_not_expired(_now(now), expires_at)
        plan = _plan_extend(s, ctx, args, _now(now), lock=True)
        hotel, booking, _, free, ci, co, price, lines, _ = plan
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
            price_total=price + _extras_total(lines),
            payment_status="pay_at_hotel",
            extends_booking_id=booking.id,
            channel=booking.channel,
            conversation_id=ctx.conversation_id,
        )
        _store_extras(s, ctx, new, lines)
        summary = _summary(s, ctx, hotel, new)
        _record_write(
            s,
            ctx,
            tool="extend_booking",
            action="booking.extend",
            booking=new,
            args=args.model_dump(mode="json"),
            result=summary,
            idempotency_key=idempotency_key,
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
    idempotency_key: uuid.UUID | None = None,
    expires_at: datetime | None = None,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> BookingSummary | BookingError:
    """Confirm-gate write for BR-32. The cutoff is checked again inside the transaction."""

    def fn(s: Session) -> BookingSummary:
        _lock_key(s, idempotency_key)
        earlier = _earlier_result(s, ctx, idempotency_key)
        if earlier is not None:
            return earlier
        _check_not_expired(_now(now), expires_at)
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
            idempotency_key=idempotency_key,
        )
        return summary

    return _run(ctx, fn, engine)
