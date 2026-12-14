"""SPEC §5.8, AC-15: write tools with the same idempotency key return the first result;
propose_* write nothing and give a fresh key with a 10-minute expiry (BR-20)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select

from hotelflow.db.models import AuditLog, Booking
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking, proposals
from hotelflow.tools.contracts import (
    CancelBookingArgs,
    ChangeBookingArgs,
    ExtendBookingArgs,
    NewBookingArgs,
    PendingAction,
    ToolError,
)
from tests.conftest import NOW, TEST_EXTRAS, d

PHONE = "+919876543210"


def _args(**kw: object) -> NewBookingArgs:
    data: dict[str, object] = dict(
        guest_name="Asha", phone=PHONE, room_type="Deluxe", check_in=d(5), check_out=d(7), adults=2
    )
    data.update(kw)
    return NewBookingArgs(**data)  # type: ignore[arg-type]


def _count(engine, hotel, model=Booking) -> int:  # type: ignore[no-untyped-def]
    with tenant_session(hotel.id, engine) as s:
        return int(s.scalar(select(func.count()).select_from(model)) or 0)


def test_ac15_create_with_the_same_key_returns_the_first_booking(app_engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    key = uuid.uuid4()
    first = booking.create_booking(
        h.ctx(), _args(), idempotency_key=key, now=NOW, engine=app_engine
    )
    again = booking.create_booking(
        h.ctx(), _args(), idempotency_key=key, now=NOW, engine=app_engine
    )
    assert not isinstance(first, ToolError) and not isinstance(again, ToolError)
    assert again.reference == first.reference and _count(app_engine, h) == 1
    other = booking.create_booking(
        h.ctx(), _args(), idempotency_key=uuid.uuid4(), now=NOW, engine=app_engine
    )
    assert not isinstance(other, ToolError) and other.reference != first.reference


def test_ac15_change_extend_cancel_repeat_returns_the_first_result(app_engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    b = booking.create_booking(h.ctx(), _args(), now=NOW, engine=app_engine)
    assert not isinstance(b, ToolError)
    ref = b.reference
    cases = [
        (booking.change_booking, ChangeBookingArgs(reference=ref, phone=PHONE, new_check_out=d(8))),
        (booking.extend_booking, ExtendBookingArgs(reference=ref, phone=PHONE, new_check_out=d(9))),
        (booking.cancel_booking, CancelBookingArgs(reference=ref, phone=PHONE)),
    ]
    for fn, args in cases:
        key = uuid.uuid4()
        first = fn(h.ctx(), args, idempotency_key=key, now=NOW, engine=app_engine)
        again = fn(h.ctx(), args, idempotency_key=key, now=NOW, engine=app_engine)
        assert not isinstance(first, ToolError), first
        assert again == first, fn.__name__
    assert _count(app_engine, h) == 2  # original + one extension
    with tenant_session(h.id, app_engine) as s:
        keyed = s.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.detail_json.has_key("idempotency_key"))
        )
    assert keyed == 3  # one audit row per key (unique index backs it)


def test_s58_expired_pending_action_is_refused_before_any_write(app_engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    res = booking.create_booking(
        h.ctx(),
        _args(),
        idempotency_key=uuid.uuid4(),
        expires_at=NOW - timedelta(seconds=1),
        now=NOW,
        engine=app_engine,
    )
    assert isinstance(res, ToolError) and res.code == "expired_action"
    assert _count(app_engine, h) == 0


def test_br20_propose_booking_writes_nothing(app_engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel(extras=TEST_EXTRAS)
    p1 = proposals.propose_booking(
        h.ctx(), _args(extras=[{"extra": "breakfast"}]), now=NOW, engine=app_engine
    )
    p2 = proposals.propose_booking(h.ctx(), _args(), now=NOW, engine=app_engine)
    assert isinstance(p1, PendingAction) and isinstance(p2, PendingAction)
    assert p1.idempotency_key != p2.idempotency_key
    assert p1.expires_at == NOW + timedelta(minutes=10)
    assert p1.action == "create_booking" and p1.quote.price_total == Decimal("8800.00")
    assert "Breakfast" in p1.read_back and "₹8,800.00" in p1.read_back
    assert _count(app_engine, h) == 0 and _count(app_engine, h, AuditLog) == 0


def test_br30_br31_br32_propose_change_extend_cancel(app_engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    b = booking.create_booking(h.ctx(), _args(), now=NOW, engine=app_engine)
    ref = b.reference  # type: ignore[union-attr]
    change = proposals.propose_change(
        h.ctx(), ChangeBookingArgs(reference=ref, phone=PHONE, new_room_type="Suite"), now=NOW,
        engine=app_engine,
    )  # fmt: skip
    extend = proposals.propose_extend(
        h.ctx(), ExtendBookingArgs(reference=ref, phone=PHONE, new_check_out=d(9)), now=NOW,
        engine=app_engine,
    )  # fmt: skip
    cancel = proposals.propose_cancel(
        h.ctx(), CancelBookingArgs(reference=ref, phone=PHONE), now=NOW, engine=app_engine
    )
    assert [p.action for p in (change, extend, cancel)] == [  # type: ignore[union-attr]
        "change_booking",
        "extend_booking",
        "cancel_booking",
    ]
    assert "(was ₹7,000.00)" in change.read_back  # type: ignore[union-attr]
    wrong = proposals.propose_cancel(
        h.ctx(), CancelBookingArgs(reference=ref, phone="+910000000000"), now=NOW, engine=app_engine
    )
    assert isinstance(wrong, ToolError) and wrong.code == "not_verified"
    with tenant_session(h.id, app_engine) as s:
        assert s.scalar(select(Booking.status).where(Booking.reference == ref)) == "confirmed"
