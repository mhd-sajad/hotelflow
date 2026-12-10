"""Booking engine against Postgres as the app role (BR-11..BR-19, BR-21/22, BR-30..BR-33, SEC-09).

Each test makes its own hotel (see conftest); the clock is fixed at NOW / TODAY.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine, select

from hotelflow.db.models import AuditLog, Booking, Conversation, ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking as bk
from hotelflow.tools import booking_rules as rules
from tests.conftest import NOW, d

PHONE = "98765 43210"


def _book(engine: Engine, hotel, room_type="Deluxe", ci=3, co=5, adults=2, children=0, **kw):  # type: ignore[no-untyped-def]
    args = bk.NewBookingArgs(
        guest_name=kw.pop("guest_name", "Asha Rao"),
        phone=kw.pop("phone", PHONE),
        room_type=room_type,
        check_in_date=d(ci),
        check_out_date=d(co),
        adults=adults,
        children=children,
    )
    return bk.create_booking(hotel.ctx(**kw), args, now=NOW, engine=engine)


def _avail(engine: Engine, hotel, ci=3, co=5, adults=2, children=0, room_type=None):  # type: ignore[no-untyped-def]
    args = bk.CheckAvailabilityArgs(
        check_in_date=d(ci),
        check_out_date=d(co),
        adults=adults,
        children=children,
        room_type=room_type,
    )
    result = bk.check_availability(hotel.ctx(), args, now=NOW, engine=engine)
    assert isinstance(result, bk.Availability), result
    return {a.room_type: a for a in result.room_types}


# ------------------------------------------------------------------ SEC-02 schemas


@pytest.mark.parametrize(
    "model",
    [
        bk.CheckAvailabilityArgs,
        bk.PriceQuoteArgs,
        bk.NewBookingArgs,
        bk.IdentityArgs,
        bk.ChangeBookingArgs,
        bk.ExtendBookingArgs,
        bk.CancelBookingArgs,
    ],
)
def test_sec02_args_schemas_have_no_hotel_id_or_role(model: type[BaseModel]) -> None:
    props = model.model_json_schema()["properties"]
    assert not {"hotel_id", "role", "hotel", "tenant"} & set(props)
    with pytest.raises(ValidationError):
        model.model_validate({"hotel_id": str(uuid.uuid4())})


# ------------------------------------------------------------------ availability BR-11


def test_br11_availability_counts_free_rooms(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    a = _avail(app_engine, hotel)
    assert a["Deluxe"].available_rooms == 2
    assert a["Suite"].available_rooms == 1
    assert a["Deluxe"].nights == 2
    assert a["Deluxe"].price_total == Decimal("7000.00")


def test_br11_overlapping_active_booking_blocks_room(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    assert isinstance(_book(app_engine, hotel, ci=3, co=5), bk.BookingSummary)
    assert _avail(app_engine, hotel, ci=4, co=6)["Deluxe"].available_rooms == 1
    # back-to-back stays share no time (checkout 11:00 < check-in 12:00)
    assert _avail(app_engine, hotel, ci=5, co=6)["Deluxe"].available_rooms == 2
    assert _avail(app_engine, hotel, ci=1, co=3)["Deluxe"].available_rooms == 2


def test_br11_out_of_service_room_is_never_offered(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(out_of_service=("102",))
    assert _avail(app_engine, hotel)["Deluxe"].available_rooms == 1


def test_br11_cancelled_booking_frees_the_room(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    b = _book(app_engine, hotel, room_type="Suite")
    assert _avail(app_engine, hotel)["Suite"].available_rooms == 0
    res = bk.cancel_booking(
        hotel.ctx(),
        bk.CancelBookingArgs(reference=b.reference, phone=PHONE),
        now=NOW,
        engine=app_engine,
    )
    assert isinstance(res, bk.BookingSummary) and res.status == "cancelled"
    assert _avail(app_engine, hotel)["Suite"].available_rooms == 1


def test_br14_party_fit_is_reported(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    a = _avail(app_engine, hotel, adults=3)
    assert not a["Deluxe"].fits_party
    assert a["Suite"].fits_party
    res = _book(app_engine, hotel, room_type="Deluxe", adults=3)
    assert isinstance(res, bk.BookingError) and res.code == "party_too_large"
    assert res.alternatives and [t.room_type for t in res.alternatives.other_room_types] == [
        "Suite"
    ]


def test_br15_dates_validated(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    assert _book(app_engine, hotel, ci=-1, co=1).code == "past_date"
    assert _book(app_engine, hotel, ci=91, co=92).code == "too_far_ahead"
    assert isinstance(_book(app_engine, hotel, ci=90, co=91), bk.BookingSummary)


def test_br13_min_stay_rejected(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    res = _book(app_engine, hotel, ci=3, co=3)
    assert isinstance(res, bk.BookingError) and res.code == "min_stay"


def test_unknown_room_type(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    res = _book(app_engine, hotel, room_type="Penthouse")
    assert isinstance(res, bk.BookingError) and res.code == "unknown_room_type"


def test_br13_price_quote_from_db(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    q = bk.get_price_quote(
        hotel.ctx(),
        bk.PriceQuoteArgs(room_type="suite", check_in_date=d(1), check_out_date=d(4)),
        engine=app_engine,
    )
    assert isinstance(q, bk.PriceQuote)
    assert (q.room_type, q.nights, q.nightly_price, q.price_total) == (
        "Suite",
        3,
        Decimal("6500.00"),
        Decimal("19500.00"),
    )


# ------------------------------------------------------------------ create BR-16..19, SEC-09


def test_br16_required_fields_and_phone_validation() -> None:
    base = dict(room_type="Deluxe", check_in_date=d(1), check_out_date=d(2), adults=1)
    with pytest.raises(ValidationError):
        bk.NewBookingArgs(guest_name="", phone=PHONE, **base)
    with pytest.raises(ValidationError):
        bk.NewBookingArgs(guest_name="A", phone="not a phone", **base)
    with pytest.raises(ValidationError):
        bk.NewBookingArgs(guest_name="A", phone=PHONE, **{**base, "adults": 0})
    ok = bk.NewBookingArgs(guest_name=" A ", phone=PHONE, **base)
    assert ok.phone == "+919876543210" and ok.guest_name == "A" and ok.children == 0


def test_br18_br19_create_booking_and_audit(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    conv_id = uuid.uuid4()
    with tenant_session(hotel.id, app_engine) as s:
        s.add(Conversation(id=conv_id, hotel_id=hotel.id))
    b = _book(app_engine, hotel, ci=3, co=6, conversation_id=conv_id)
    assert isinstance(b, bk.BookingSummary)
    assert rules.REFERENCE_RE.match(b.reference)
    assert (b.status, b.payment_status, b.nights) == ("confirmed", "pay_at_hotel", 3)
    assert b.price_total == Decimal("10500.00")
    assert (b.check_in_date, b.check_out_date) == (d(3), d(6))
    assert b.room_number == "101"  # lowest free room number
    with tenant_session(hotel.id, app_engine) as s:
        audit = s.scalars(select(AuditLog).where(AuditLog.hotel_id == hotel.id)).one()
        assert (audit.actor, audit.action, audit.entity) == ("agent", "booking.create", "booking")
        assert audit.detail_json["reference"] == b.reference
        assert "9876543210" not in str(audit.detail_json)  # SEC-08
        call = s.scalars(select(ToolCall).where(ToolCall.conversation_id == conv_id)).one()
        assert call.tool == "create_booking" and call.ok
        assert call.result_json["reference"] == b.reference
        assert "9876543210" not in str(call.args_json)


def test_br12_second_booking_goes_to_next_room_then_not_available(
    app_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    first, second = _book(app_engine, hotel), _book(app_engine, hotel)
    assert {first.room_number, second.room_number} == {"101", "102"}
    third = _book(app_engine, hotel)
    assert isinstance(third, bk.BookingError) and third.code == "not_available"


def test_br33_full_offers_other_types_and_nearest_dates(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    assert isinstance(_book(app_engine, hotel, room_type="Suite", ci=5, co=7), bk.BookingSummary)
    res = _book(app_engine, hotel, room_type="Suite", ci=5, co=7, adults=2)
    assert isinstance(res, bk.BookingError) and res.code == "not_available"
    alts = res.alternatives
    assert alts is not None
    assert [t.room_type for t in alts.other_room_types] == ["Deluxe"]
    nearest = [(o.check_in_date, o.check_out_date) for o in alts.nearest_dates]
    assert nearest[0] == (d(7), d(9))  # first free 2-night window after the booking
    assert (d(3), d(5)) in nearest
    assert len(nearest) == bk.MAX_ALTERNATIVE_DATES


# ------------------------------------------------------------------ identity BR-21, BR-22


def test_br21_br22_identity_check_never_says_which_field(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    b = _book(app_engine, hotel)
    ok = bk.find_booking(
        hotel.ctx(),
        bk.IdentityArgs(reference=b.reference.lower(), phone="+91 98765 43210"),
        engine=app_engine,
    )
    assert isinstance(ok, bk.BookingSummary) and ok.reference == b.reference
    for ref, phone in [(b.reference, "9999999999"), ("HF-000001", PHONE), ("HF-000001", "x")]:
        res = bk.find_booking(
            hotel.ctx(), bk.IdentityArgs(reference=ref, phone=phone), engine=app_engine
        )
        assert isinstance(res, bk.BookingError)
        assert res.code == "not_verified"
        assert res.message == "Sorry, I couldn't verify those details."


def test_br21_reference_from_other_hotel_not_verified(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    booking = _book(app_engine, a)
    res = bk.find_booking(
        b.ctx(), bk.IdentityArgs(reference=booking.reference, phone=PHONE), engine=app_engine
    )
    assert isinstance(res, bk.BookingError) and res.code == "not_verified"


# ------------------------------------------------------------------ change BR-30


def _change(engine, hotel, ref, **kw):  # type: ignore[no-untyped-def]
    args = bk.ChangeBookingArgs(reference=ref, phone=PHONE, **kw)
    quote = bk.quote_change(hotel.ctx(), args, now=NOW, engine=engine)
    result = bk.change_booking(hotel.ctx(), args, now=NOW, engine=engine)
    return quote, result


def test_br30_change_dates_as_if_current_booking_released(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel({"Solo": (2, 0, "2000.00", ["1"])})
    b = _book(app_engine, hotel, room_type="Solo", ci=3, co=5)
    # The only room is taken by this very booking; shifting by one night must still work.
    quote, res = _change(
        app_engine, hotel, b.reference, new_check_in_date=d(4), new_check_out_date=d(7)
    )
    assert isinstance(quote, bk.ChangeQuote) and quote.same_room
    assert quote.price_total == Decimal("6000.00") and quote.previous_price_total == Decimal(
        "4000.00"
    )
    assert isinstance(res, bk.BookingSummary)
    assert (res.reference, res.check_in_date, res.check_out_date) == (b.reference, d(4), d(7))
    assert res.price_total == Decimal("6000.00")
    with tenant_session(hotel.id, app_engine) as s:
        assert len(s.scalars(select(Booking).where(Booking.hotel_id == hotel.id)).all()) == 1
        actions = s.scalars(select(AuditLog.action).where(AuditLog.hotel_id == hotel.id)).all()
        assert sorted(actions) == ["booking.change", "booking.create"]


def test_br30_change_room_type(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    b = _book(app_engine, hotel, ci=3, co=5)
    quote, res = _change(app_engine, hotel, b.reference, new_room_type="Suite")
    assert isinstance(quote, bk.ChangeQuote) and not quote.same_room
    assert isinstance(res, bk.BookingSummary)
    assert (res.room_type, res.room_number, res.price_total) == (
        "Suite",
        "301",
        Decimal("13000.00"),
    )
    assert _avail(app_engine, hotel)["Deluxe"].available_rooms == 2


def test_br30_change_not_available_keeps_booking(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    mine = _book(app_engine, hotel, ci=3, co=5)
    _book(app_engine, hotel, room_type="Suite", ci=10, co=12, phone="9123456789")
    quote, res = _change(
        app_engine,
        hotel,
        mine.reference,
        new_room_type="Suite",
        new_check_in_date=d(10),
        new_check_out_date=d(12),
    )
    for r in (quote, res):
        assert isinstance(r, bk.BookingError) and r.code == "not_available"
        assert r.alternatives is not None
    unchanged = bk.find_booking(
        hotel.ctx(), bk.IdentityArgs(reference=mine.reference, phone=PHONE), engine=app_engine
    )
    assert isinstance(unchanged, bk.BookingSummary)
    assert (unchanged.room_type, unchanged.check_in_date) == ("Deluxe", d(3))


def test_br30_change_needs_identity_and_confirmed_status(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    b = _book(app_engine, hotel)
    bad = bk.change_booking(
        hotel.ctx(),
        bk.ChangeBookingArgs(reference=b.reference, phone="9000000000", new_check_out_date=d(6)),
        now=NOW,
        engine=app_engine,
    )
    assert isinstance(bad, bk.BookingError) and bad.code == "not_verified"
    bk.cancel_booking(
        hotel.ctx(),
        bk.CancelBookingArgs(reference=b.reference, phone=PHONE),
        now=NOW,
        engine=app_engine,
    )
    _, res = _change(app_engine, hotel, b.reference, new_check_out_date=d(6))
    assert isinstance(res, bk.BookingError) and res.code == "invalid_status"
    with pytest.raises(ValidationError):
        bk.ChangeBookingArgs(reference=b.reference, phone=PHONE)  # nothing to change


# ------------------------------------------------------------------ extend BR-31


def _extend(engine, hotel, ref, co):  # type: ignore[no-untyped-def]
    args = bk.ExtendBookingArgs(reference=ref, phone=PHONE, new_check_out_date=d(co))
    return (
        bk.quote_extend(hotel.ctx(), args, now=NOW, engine=engine),
        bk.extend_booking(hotel.ctx(), args, now=NOW, engine=engine),
    )


def test_br31_extend_same_room_creates_linked_booking(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    b = _book(app_engine, hotel, ci=3, co=5)
    quote, ext = _extend(app_engine, hotel, b.reference, 7)
    assert isinstance(quote, bk.ChangeQuote) and quote.same_room and quote.kind == "extend"
    assert isinstance(ext, bk.BookingSummary)
    assert ext.reference != b.reference and ext.extends_reference == b.reference
    assert (ext.room_number, ext.check_in_date, ext.check_out_date) == (b.room_number, d(5), d(7))
    assert ext.price_total == Decimal("7000.00")


def test_br31_extend_moves_to_same_type_when_room_taken(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    b = _book(app_engine, hotel, ci=3, co=5)  # room 101
    _book(app_engine, hotel, ci=5, co=8, phone="9123456789")  # takes 101 from day 5 (lowest free)
    quote, ext = _extend(app_engine, hotel, b.reference, 7)
    assert isinstance(quote, bk.ChangeQuote) and not quote.same_room
    assert isinstance(ext, bk.BookingSummary) and ext.room_number == "102"


def test_br31_br33_extend_when_type_full(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    b = _book(app_engine, hotel, room_type="Suite", ci=3, co=5)
    _book(app_engine, hotel, room_type="Suite", ci=5, co=6, phone="9123456789")
    _, ext = _extend(app_engine, hotel, b.reference, 7)
    assert isinstance(ext, bk.BookingError) and ext.code == "not_available"
    assert ext.alternatives is not None


# ------------------------------------------------------------------ cancel BR-32


def test_br32_cancel_before_and_after_cutoff(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(cutoff_h=24)
    b = _book(app_engine, hotel, ci=2, co=3)
    args = bk.CancelBookingArgs(reference=b.reference, phone=PHONE)
    deadline = b.start_at - timedelta(hours=24)
    late = bk.quote_cancel(
        hotel.ctx(), args, now=deadline + timedelta(minutes=1), engine=app_engine
    )
    assert isinstance(late, bk.BookingError) and late.code == "after_cutoff"
    late_write = bk.cancel_booking(
        hotel.ctx(), args, now=deadline + timedelta(minutes=1), engine=app_engine
    )
    assert isinstance(late_write, bk.BookingError) and late_write.code == "after_cutoff"
    quote = bk.quote_cancel(hotel.ctx(), args, now=deadline, engine=app_engine)
    assert isinstance(quote, bk.CancelQuote) and quote.cancel_deadline == deadline
    done = bk.cancel_booking(hotel.ctx(), args, now=deadline, engine=app_engine)
    assert isinstance(done, bk.BookingSummary) and done.status == "cancelled"
    again = bk.cancel_booking(hotel.ctx(), args, now=deadline, engine=app_engine)
    assert isinstance(again, bk.BookingError) and again.code == "invalid_status"


def test_br32_cutoff_is_per_hotel(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(cutoff_h=72)
    b = _book(app_engine, hotel, ci=2, co=3)  # check-in in ~50 h, cutoff 72 h
    res = bk.quote_cancel(
        hotel.ctx(),
        bk.CancelBookingArgs(reference=b.reference, phone=PHONE),
        now=NOW,
        engine=app_engine,
    )
    assert isinstance(res, bk.BookingError) and res.code == "after_cutoff"


def test_br22_failed_identity_check_is_logged_for_the_three_strike_limit(
    app_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    b = _book(app_engine, hotel)
    conv_id = uuid.uuid4()
    with tenant_session(hotel.id, app_engine) as s:
        s.add(Conversation(id=conv_id, hotel_id=hotel.id))
    for _ in range(2):
        bk.find_booking(
            hotel.ctx(conversation_id=conv_id),
            bk.IdentityArgs(reference=b.reference, phone="9000000000"),
            engine=app_engine,
        )
    with tenant_session(hotel.id, app_engine) as s:
        calls = s.scalars(select(ToolCall).where(ToolCall.conversation_id == conv_id)).all()
    assert [(c.tool, c.ok) for c in calls] == [("verify_identity", False)] * 2
    assert all("9000000000" not in str(c.args_json) + str(c.result_json) for c in calls)


def test_sec02_channel_comes_from_context_not_args(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    assert "channel" not in bk.NewBookingArgs.model_json_schema()["properties"]
    hotel = make_hotel()
    _book(app_engine, hotel)
    with tenant_session(hotel.id, app_engine) as s:
        assert (
            s.scalars(select(Booking.channel).where(Booking.hotel_id == hotel.id)).one() == "chat"
        )


def test_br30_br32_change_follows_cancel_cutoff(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    """Owner decision (SPEC v1.6): date and room-type changes stop at the cancel cutoff."""
    hotel = make_hotel(cutoff_h=24)
    b = _book(app_engine, hotel, ci=2, co=3)
    deadline = b.start_at - timedelta(hours=24)
    for kw in ({"new_check_out_date": d(4)}, {"new_room_type": "Suite"}):
        args = bk.ChangeBookingArgs(reference=b.reference, phone=PHONE, **kw)
        late = deadline + timedelta(minutes=1)
        for fn in (bk.quote_change, bk.change_booking):
            res = fn(hotel.ctx(), args, now=late, engine=app_engine)
            assert isinstance(res, bk.BookingError) and res.code == "after_cutoff", (kw, fn)
    unchanged = bk.find_booking(
        hotel.ctx(), bk.IdentityArgs(reference=b.reference, phone=PHONE), engine=app_engine
    )
    assert isinstance(unchanged, bk.BookingSummary)
    assert (unchanged.room_type, unchanged.check_out_date) == ("Deluxe", d(3))
    ok = bk.change_booking(
        hotel.ctx(),
        bk.ChangeBookingArgs(reference=b.reference, phone=PHONE, new_check_out_date=d(4)),
        now=deadline,
        engine=app_engine,
    )
    assert isinstance(ok, bk.BookingSummary) and ok.check_out_date == d(4)


def test_br31_extend_is_not_bound_by_cutoff(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(cutoff_h=24)
    b = _book(app_engine, hotel, ci=2, co=3)
    args = bk.ExtendBookingArgs(reference=b.reference, phone=PHONE, new_check_out_date=d(5))
    res = bk.extend_booking(
        hotel.ctx(), args, now=b.start_at + timedelta(hours=1), engine=app_engine
    )
    assert isinstance(res, bk.BookingSummary) and res.extends_reference == b.reference
