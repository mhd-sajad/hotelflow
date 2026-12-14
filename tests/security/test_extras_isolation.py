"""AC-05 / SEC-03 for extras through the booking engine: a hotel never sees, quotes or books
another hotel's extras (BR-71: price and existence come only from *this* hotel's rows)."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import Engine

from hotelflow.tools import booking as bk
from hotelflow.tools.contracts import ExtraRequest
from tests.conftest import NOW, TEST_EXTRAS, d

B_ONLY = {"helicopter": ("Helicopter transfer", "25000.00", "per_stay", True)}
B_CHEAP_BREAKFAST = {"breakfast": ("Breakfast", "1.00", "per_guest_per_night", True)}


def test_ac05_get_extras_returns_only_own_hotel(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    a = make_hotel(extras=TEST_EXTRAS)
    b = make_hotel(extras=B_ONLY)
    assert {e.key for e in bk.get_extras(a.ctx(), engine=app_engine)} == {
        "breakfast",
        "extra_bed",
        "airport_pickup",
    }
    assert [e.key for e in bk.get_extras(b.ctx(), engine=app_engine)] == ["helicopter"]


def test_ac05_other_hotels_extra_is_unknown(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    a = make_hotel(extras=TEST_EXTRAS)
    make_hotel(extras=B_ONLY)
    args = bk.NewBookingArgs(
        guest_name="Asha Rao",
        phone="98765 43210",
        room_type="Deluxe",
        check_in=d(3),
        check_out=d(4),
        adults=1,
        extras=[ExtraRequest(extra="helicopter")],
    )
    res = bk.create_booking(a.ctx(), args, now=NOW, engine=app_engine)
    assert isinstance(res, bk.BookingError) and res.code == "unknown_extra"


def test_ac05_same_key_is_priced_by_own_hotel(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    a = make_hotel(extras=TEST_EXTRAS)
    make_hotel(extras=B_CHEAP_BREAKFAST)
    q = bk.get_price_quote(
        a.ctx(),
        bk.PriceQuoteArgs(
            room_type="Deluxe",
            check_in=d(3),
            check_out=d(4),
            adults=1,
            extras=[ExtraRequest(extra="breakfast")],
        ),
        engine=app_engine,
    )
    assert isinstance(q, bk.PriceQuote) and q.extras[0].unit_price == Decimal("450.00")
