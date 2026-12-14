"""Bookable extras in the booking engine (BR-70..BR-74, AC-16 engine part).

Prices come only from the ``extras`` table (BR-71); each extra is priced at quote time and
stored in ``booking_extras`` (BR-73); the stored booking total = room + extras (AC-16).
Each test makes its own hotel with ``TEST_EXTRAS`` (see conftest); the clock is fixed.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine, select, text, update
from sqlalchemy.exc import IntegrityError

from hotelflow.db.models import Booking, BookingExtra, Extra
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking as bk
from hotelflow.tools import booking_rules as rules
from hotelflow.tools.contracts import ExtraRequest
from tests.conftest import NOW, TEST_EXTRAS, d

PHONE = "98765 43210"
# Owner-role updates below bypass RLS, so they always target this test hotel's row by id.


def _x(extra: str, count: int | None = None) -> ExtraRequest:
    return ExtraRequest(extra=extra, count=count)


def _quote(engine: Engine, hotel, extras, room_type="Deluxe", ci=3, co=5, adults=2, children=0):  # type: ignore[no-untyped-def]
    args = bk.PriceQuoteArgs(
        room_type=room_type,
        check_in=d(ci),
        check_out=d(co),
        adults=adults,
        children=children,
        extras=extras,
    )
    return bk.get_price_quote(hotel.ctx(), args, engine=engine)


def _book(engine: Engine, hotel, extras, ci=3, co=5, adults=2, children=0):  # type: ignore[no-untyped-def]
    args = bk.NewBookingArgs(
        guest_name="Asha Rao",
        phone=PHONE,
        room_type="Deluxe",
        check_in=d(ci),
        check_out=d(co),
        adults=adults,
        children=children,
        extras=extras,
    )
    return bk.create_booking(hotel.ctx(), args, now=NOW, engine=engine)


def _stored(engine: Engine, hotel, reference: str) -> tuple[Decimal, list[BookingExtra]]:  # type: ignore[no-untyped-def]
    with tenant_session(hotel.id, engine) as s:
        b = s.scalars(
            select(Booking).where(Booking.hotel_id == hotel.id, Booking.reference == reference)
        ).one()
        rows = list(
            s.scalars(
                select(BookingExtra).where(
                    BookingExtra.hotel_id == hotel.id, BookingExtra.booking_id == b.id
                )
            )
        )
        return b.price_total, rows


# ------------------------------------------------------------------ pure pricing rules


@pytest.mark.parametrize(
    ("unit", "count", "nights", "units"),
    [
        ("per_stay", 1, 3, 1),
        ("per_stay", 2, 3, 2),
        ("per_night", 1, 3, 3),
        ("per_night", 2, 3, 6),
        ("per_guest_per_night", 3, 2, 6),
    ],
)
def test_br70_extra_units(unit: rules.ExtraUnit, count: int, nights: int, units: int) -> None:
    assert rules.extra_units(unit, count, nights) == units


def test_br73_extra_total_is_decimal_money() -> None:
    assert rules.extra_total(Decimal("450.00"), 6) == Decimal("2700.00")
    with pytest.raises(TypeError):
        rules.extra_total(450.0, 6)  # type: ignore[arg-type]
    with pytest.raises(rules.BookingRuleError):
        rules.extra_units("per_night", 0, 2)


# ------------------------------------------------------------------ get_extras (BR-70, BR-71)


def test_br71_get_extras_lists_active_extras_from_db(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    extras = bk.get_extras(hotel.ctx(), engine=app_engine)
    assert isinstance(extras, list)
    assert [(e.key, e.price, e.unit) for e in extras] == [
        ("airport_pickup", Decimal("1200.00"), "per_stay"),
        ("breakfast", Decimal("450.00"), "per_guest_per_night"),
        ("extra_bed", Decimal("800.00"), "per_night"),
    ]  # by name; the switched-off spa is not offered (BR-70 on/off)


def test_br71_get_extras_empty_for_hotel_without_extras(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    assert bk.get_extras(make_hotel().ctx(), engine=app_engine) == []


def test_br71_price_change_in_db_changes_the_next_quote(
    app_engine: Engine, owner_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    with tenant_session(hotel.id, owner_engine, allow_owner=True) as s:
        s.execute(
            update(Extra)
            .where(Extra.id == hotel.extras["breakfast"])
            .values(price=Decimal("500.00"))
        )
    q = _quote(app_engine, hotel, [_x("breakfast")])
    assert q.extras[0].unit_price == Decimal("500.00")


# ------------------------------------------------------------------ quotes (BR-13, BR-73)


def test_br73_quote_prices_each_unit_type(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    # Deluxe 3500 x 2 nights = 7000; 2 adults + 1 child
    q = _quote(
        app_engine,
        hotel,
        [_x("Breakfast"), _x("extra bed"), _x("airport_pickup", 2)],
        adults=2,
        children=1,
    )
    assert isinstance(q, bk.PriceQuote), q
    lines = {line.key: line for line in q.extras}
    assert (lines["breakfast"].count, lines["breakfast"].quantity) == (3, 6)  # 3 guests x 2 n
    assert lines["breakfast"].total_price == Decimal("2700.00")
    assert (lines["extra_bed"].count, lines["extra_bed"].quantity) == (1, 2)
    assert lines["extra_bed"].total_price == Decimal("1600.00")
    assert (lines["airport_pickup"].count, lines["airport_pickup"].quantity) == (2, 2)
    assert lines["airport_pickup"].total_price == Decimal("2400.00")
    assert q.room_total == Decimal("7000.00")
    assert q.extras_total == Decimal("6700.00")
    assert q.price_total == q.room_total + q.extras_total == Decimal("13700.00")


def test_br73_quote_without_extras_is_room_only(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    q = _quote(app_engine, make_hotel(extras=TEST_EXTRAS), [])
    assert (q.extras, q.extras_total, q.price_total) == ([], Decimal("0.00"), Decimal("7000.00"))


def test_br73_breakfast_for_some_guests_only(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    q = _quote(app_engine, make_hotel(extras=TEST_EXTRAS), [_x("breakfast", 1)])
    assert (q.extras[0].count, q.extras[0].total_price) == (1, Decimal("900.00"))


def test_br73_per_guest_count_cannot_exceed_party(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    res = _quote(app_engine, make_hotel(extras=TEST_EXTRAS), [_x("breakfast", 3)], adults=2)
    assert isinstance(res, bk.BookingError) and res.code == "invalid_request"


@pytest.mark.parametrize("name", ["minibar", "spa", "Spa session"])
def test_br74_unknown_or_switched_off_extra(app_engine: Engine, make_hotel, name: str) -> None:  # type: ignore[no-untyped-def]
    res = _quote(app_engine, make_hotel(extras=TEST_EXTRAS), [_x(name)])
    assert isinstance(res, bk.BookingError) and res.code == "unknown_extra"
    assert name.lower() not in res.message.lower()  # guest text is not echoed back


def test_br72_duplicate_extras_rejected_by_schema() -> None:
    with pytest.raises(ValidationError):
        bk.PriceQuoteArgs(
            room_type="Deluxe",
            check_in=d(1),
            check_out=d(2),
            adults=1,
            extras=[_x("breakfast"), _x("Breakfast ")],
        )


def test_br73_quote_booking_runs_create_checks_and_writes_nothing(
    app_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    args = bk.NewBookingArgs(
        guest_name="Asha Rao",
        phone=PHONE,
        room_type="Deluxe",
        check_in=d(3),
        check_out=d(5),
        adults=2,
        extras=[_x("breakfast")],
    )
    q = bk.quote_booking(hotel.ctx(), args, now=NOW, engine=app_engine)
    assert isinstance(q, bk.PriceQuote) and q.price_total == Decimal("8800.00")
    past = args.model_copy(update={"check_in": d(-1)})
    assert bk.quote_booking(hotel.ctx(), past, now=NOW, engine=app_engine).code == "past_date"
    with tenant_session(hotel.id, app_engine) as s:
        assert s.scalar(text("SELECT count(*) FROM bookings")) == 0


# ------------------------------------------------------------------ create (AC-16)


def test_ac16_stored_total_is_room_plus_extras(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    extras = [_x("breakfast"), _x("airport_pickup")]
    quote = _quote(app_engine, hotel, extras)
    b = _book(app_engine, hotel, extras)
    assert isinstance(b, bk.BookingSummary), b
    # read-back (quote) and confirmation (summary) list the same extras and total (BR-73)
    assert [(e.key, e.quantity, e.total_price) for e in b.extras] == [
        (e.key, e.quantity, e.total_price) for e in sorted(quote.extras, key=lambda e: e.name)
    ]
    assert b.price_total == quote.price_total == Decimal("10000.00")  # 7000 + 1800 + 1200
    assert b.extras_total == Decimal("3000.00")
    total, rows = _stored(app_engine, hotel, b.reference)
    assert total == Decimal("10000.00")
    assert total == Decimal("7000.00") + sum(r.total_price for r in rows)
    assert all(r.total_price == r.unit_price * r.quantity for r in rows)


def test_ac16_unknown_extra_creates_no_booking(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    res = _book(app_engine, hotel, [_x("breakfast"), _x("helicopter")])
    assert isinstance(res, bk.BookingError) and res.code == "unknown_extra"
    with tenant_session(hotel.id, app_engine) as s:
        assert s.scalar(text("SELECT count(*) FROM bookings")) == 0
        assert s.scalar(text("SELECT count(*) FROM booking_extras")) == 0


def test_br73_later_price_change_does_not_touch_stored_booking(
    app_engine: Engine, owner_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("breakfast")])
    with tenant_session(hotel.id, owner_engine, allow_owner=True) as s:
        s.execute(
            update(Extra)
            .where(Extra.id == hotel.extras["breakfast"])
            .values(price=Decimal("999.00"))
        )
    found = bk.find_booking(
        hotel.ctx(), bk.IdentityArgs(reference=b.reference, phone=PHONE), engine=app_engine
    )
    assert isinstance(found, bk.BookingSummary)
    assert found.extras[0].unit_price == Decimal("450.00")
    assert found.price_total == b.price_total == Decimal("8800.00")


def test_br73_db_rejects_inconsistent_booking_extra_total(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [])
    with pytest.raises(IntegrityError):
        with tenant_session(hotel.id, app_engine) as s:
            booking_id = s.scalar(select(Booking.id).where(Booking.reference == b.reference))
            s.add(
                BookingExtra(
                    hotel_id=hotel.id,
                    booking_id=booking_id,
                    extra_id=hotel.extras["breakfast"],
                    quantity=2,
                    unit_price=Decimal("450.00"),
                    total_price=Decimal("1.00"),
                )
            )
            s.flush()


# ------------------------------------------------------------------ change (BR-30, BR-72)


def _change(engine: Engine, hotel, reference: str, **kw):  # type: ignore[no-untyped-def]
    args = bk.ChangeBookingArgs(reference=reference, phone=PHONE, **kw)
    quote = bk.quote_change(hotel.ctx(), args, now=NOW, engine=engine)
    result = bk.change_booking(hotel.ctx(), args, now=NOW, engine=engine)
    return quote, result


def _raise_price(
    owner_engine: Engine, hotel, *, room: str | None = None, extra: str | None = None, price: str
) -> None:  # type: ignore[no-untyped-def]
    """Manager changes a price after the booking (owner role, so target this hotel's row by id)."""
    with tenant_session(hotel.id, owner_engine, allow_owner=True) as s:
        if room:
            s.execute(
                text("UPDATE room_types SET nightly_price = :p WHERE id = :id"),
                {"p": Decimal(price), "id": hotel.room_types[room]},
            )
        if extra:
            s.execute(
                update(Extra).where(Extra.id == hotel.extras[extra]).values(price=Decimal(price))
            )


def test_br72_change_reprices_room_and_all_extras(
    app_engine: Engine, owner_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    """Owner, 14 Dec: a change re-prices the room and every extra at today's prices (Day 1 rule)."""
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("extra_bed")])  # 7000 + 2 x 800 = 8600
    _raise_price(owner_engine, hotel, room="Deluxe", price="4000.00")
    _raise_price(owner_engine, hotel, extra="extra_bed", price="900.00")
    quote, res = _change(app_engine, hotel, b.reference, extras=[_x("extra_bed"), _x("breakfast")])
    assert isinstance(quote, bk.ChangeQuote) and isinstance(res, bk.BookingSummary), (quote, res)
    assert quote.previous_price_total == Decimal("8600.00")
    assert quote.room_total == Decimal("8000.00")  # 2 x 4000, not the booked 7000
    lines = {e.key: e for e in quote.extras}
    assert lines["extra_bed"].unit_price == Decimal("900.00")  # not the booked 800
    assert lines["breakfast"].total_price == Decimal("1800.00")
    # read-back total == stored total == room + extras (AC-16)
    assert quote.price_total == res.price_total == Decimal("11600.00")  # 8000 + 1800 + 1800
    total, rows = _stored(app_engine, hotel, b.reference)
    assert total == Decimal("11600.00") and len(rows) == 2


def test_br72_remove_all_extras(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("breakfast"), _x("extra_bed")])
    _, res = _change(app_engine, hotel, b.reference, extras=[])
    assert isinstance(res, bk.BookingSummary)
    assert (res.extras, res.price_total) == ([], Decimal("7000.00"))
    assert _stored(app_engine, hotel, b.reference) == (Decimal("7000.00"), [])


def test_br72_date_change_keeps_extras_at_current_prices(
    app_engine: Engine, owner_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("breakfast"), _x("airport_pickup")])  # 2 nights
    _raise_price(owner_engine, hotel, extra="breakfast", price="500.00")
    quote, res = _change(app_engine, hotel, b.reference, new_check_out=d(6))  # now 3 nights
    assert isinstance(res, bk.BookingSummary), res
    lines = {e.key: e for e in res.extras}
    # breakfast re-priced at today's 500 for 2 guests x 3 nights; the pickup stays once
    assert (lines["breakfast"].unit_price, lines["breakfast"].quantity) == (Decimal("500.00"), 6)
    assert lines["airport_pickup"].quantity == 1
    expected = Decimal("10500.00") + Decimal("3000.00") + Decimal("1200.00")
    assert quote.price_total == res.price_total == expected
    total, rows = _stored(app_engine, hotel, b.reference)
    assert total == expected and len(rows) == 2


def _switch_off(owner_engine: Engine, hotel, key: str) -> None:  # type: ignore[no-untyped-def]
    with tenant_session(hotel.id, owner_engine, allow_owner=True) as s:
        s.execute(update(Extra).where(Extra.id == hotel.extras[key]).values(active=False))


def test_br72_change_drops_switched_off_extra_and_says_so(
    app_engine: Engine, owner_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    """Owner, 14 Dec: a change never refuses because the booking has a switched-off extra. The
    extra is dropped, the read-back names it, and the new total leaves it out."""
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("breakfast"), _x("extra_bed")])  # 7000 + 1800 + 1600
    _switch_off(owner_engine, hotel, "breakfast")
    quote, res = _change(app_engine, hotel, b.reference, new_check_in=d(4), new_check_out=d(6))
    assert isinstance(quote, bk.ChangeQuote) and isinstance(res, bk.BookingSummary), (quote, res)
    assert [(x.key, x.name, x.reason) for x in quote.dropped_extras] == [
        ("breakfast", "Breakfast", "no_longer_offered")
    ]
    assert [e.key for e in quote.extras] == [e.key for e in res.extras] == ["extra_bed"]
    assert quote.previous_price_total == Decimal("10400.00")
    assert quote.price_total == res.price_total == Decimal("8600.00")  # 7000 + 1600
    total, rows = _stored(app_engine, hotel, b.reference)
    assert total == Decimal("8600.00") and len(rows) == 1
    # A new booking can't get it any more (BR-74)
    assert _book(app_engine, hotel, [_x("breakfast")], ci=10, co=11).code == "unknown_extra"


def test_br72_explicit_list_with_switched_off_booked_extra_drops_it(
    app_engine: Engine, owner_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    """Adding an extra sends the full list, incl. the switched-off breakfast: still no refusal."""
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("breakfast")])
    _switch_off(owner_engine, hotel, "breakfast")
    quote, res = _change(
        app_engine, hotel, b.reference, extras=[_x("Breakfast"), _x("airport_pickup")]
    )
    assert isinstance(res, bk.BookingSummary), res
    assert [x.key for x in quote.dropped_extras] == ["breakfast"]
    assert [e.key for e in res.extras] == ["airport_pickup"]
    assert quote.price_total == res.price_total == Decimal("8200.00")  # 7000 + 1200
    # Removing it on purpose is not reported as dropped
    quote, _ = _change(app_engine, hotel, b.reference, extras=[])
    assert quote.dropped_extras == []


def test_br74_switched_off_extra_not_on_booking_is_still_unknown(
    app_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [])
    quote, res = _change(app_engine, hotel, b.reference, extras=[_x("spa")])
    assert quote.code == res.code == "unknown_extra"


def test_br72_extras_change_follows_cutoff(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [], ci=0, co=2)  # check-in today: past the 24 h cutoff
    quote, res = _change(app_engine, hotel, b.reference, extras=[_x("breakfast")])
    assert quote.code == res.code == "after_cutoff"


def test_br72_extras_change_needs_identity(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [])
    args = bk.ChangeBookingArgs(reference=b.reference, phone="9000000000", extras=[_x("spa")])
    res = bk.change_booking(hotel.ctx(), args, now=NOW, engine=app_engine)
    assert isinstance(res, bk.BookingError) and res.code == "not_verified"
    assert res.message == bk.NOT_VERIFIED_MESSAGE


# ------------------------------------------------------------------ extend (BR-31)


def _extend(engine: Engine, hotel, reference: str, co: int):  # type: ignore[no-untyped-def]
    args = bk.ExtendBookingArgs(reference=reference, phone=PHONE, new_check_out=d(co))
    quote = bk.quote_extend(hotel.ctx(), args, now=NOW, engine=engine)
    return quote, bk.extend_booking(hotel.ctx(), args, now=NOW, engine=engine)


def test_br31_extension_copies_nightly_extras_priced_for_new_nights(
    app_engine: Engine, owner_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    """Owner, 14 Dec: the extension copies the extras, priced for the new nights, in the
    read-back. One-off per-stay extras (the pickup) are not charged again."""
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("breakfast"), _x("extra_bed"), _x("airport_pickup")])
    _raise_price(owner_engine, hotel, extra="breakfast", price="500.00")
    quote, ext = _extend(app_engine, hotel, b.reference, co=8)  # nights d5..d8 = 3
    assert isinstance(quote, bk.ChangeQuote) and isinstance(ext, bk.BookingSummary), (quote, ext)
    q_lines = {e.key: e for e in quote.extras}
    assert set(q_lines) == {"breakfast", "extra_bed"}
    assert (q_lines["breakfast"].unit_price, q_lines["breakfast"].quantity) == (
        Decimal("500.00"),
        6,  # 2 guests x 3 new nights, today's price
    )
    assert q_lines["extra_bed"].quantity == 3
    expected = Decimal("10500.00") + Decimal("3000.00") + Decimal("2400.00")
    assert quote.room_total == Decimal("10500.00")
    assert quote.price_total == ext.price_total == expected  # read-back == stored (AC-16)
    assert [(e.key, e.total_price) for e in ext.extras] == [
        (e.key, e.total_price) for e in sorted(quote.extras, key=lambda e: e.name)
    ]
    total, rows = _stored(app_engine, hotel, ext.reference)
    assert total == expected and len(rows) == 2
    original = bk.find_booking(
        hotel.ctx(), bk.IdentityArgs(reference=b.reference, phone=PHONE), engine=app_engine
    )
    assert {e.key for e in original.extras} == {"breakfast", "extra_bed", "airport_pickup"}
    assert original.price_total == b.price_total  # the original booking is untouched


def test_br31_extension_skips_switched_off_extras(
    app_engine: Engine, owner_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("breakfast"), _x("extra_bed")])
    _switch_off(owner_engine, hotel, "breakfast")
    quote, ext = _extend(app_engine, hotel, b.reference, co=7)
    assert [e.key for e in quote.extras] == [e.key for e in ext.extras] == ["extra_bed"]
    assert [x.key for x in quote.dropped_extras] == ["breakfast"]  # read-back says so
    assert ext.price_total == Decimal("7000.00") + Decimal("1600.00")


def test_br31_extension_without_extras_stays_room_only(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    b = _book(app_engine, hotel, [_x("airport_pickup")])
    quote, ext = _extend(app_engine, hotel, b.reference, co=7)
    assert quote.extras == ext.extras == []
    assert ext.price_total == quote.price_total == Decimal("7000.00")


# ------------------------------------------------------------------ availability errors (§5.9)


def test_br33_check_availability_for_one_type_returns_typed_errors(
    app_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel()
    args = bk.CheckAvailabilityArgs(check_in=d(3), check_out=d(5), adults=3, room_type="Deluxe")
    res = bk.check_availability(hotel.ctx(), args, now=NOW, engine=app_engine)
    assert isinstance(res, bk.BookingError) and res.code == "party_too_large"
    assert [t.room_type for t in res.alternatives.other_room_types] == ["Suite"]
    _book(app_engine, hotel, [])
    _book(app_engine, hotel, [])  # both Deluxe rooms now taken
    args = bk.CheckAvailabilityArgs(check_in=d(3), check_out=d(5), adults=2, room_type="Deluxe")
    res = bk.check_availability(hotel.ctx(), args, now=NOW, engine=app_engine)
    assert isinstance(res, bk.BookingError) and res.code == "not_available"
    assert res.alternatives and res.alternatives.nearest_dates
