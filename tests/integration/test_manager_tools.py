"""Manager report tools (SPEC §5.9, §5.10; SEC-05, SEC-08, BR-41, BR-42, BR-70).

Every figure is checked against bookings made through the real booking engine. Dates are
hotel-local; a stay counts on its check-in date for revenue, extras and booking lists.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import update

from hotelflow.db.models import Alert, Booking, Conversation
from hotelflow.db.session import tenant_session
from hotelflow.tools import analytics, booking, contracts
from hotelflow.tools.contracts import (
    BookingsArgs,
    DateRangeArgs,
    ExtraRequest,
    NewBookingArgs,
    OccupancyArgs,
    ToolError,
)
from tests.conftest import NOW, TEST_EXTRAS, d


def _book(
    h: Any, engine: Any, offset: int, nights: int = 2, room_type: str = "Deluxe", **kw: Any
) -> Any:
    res = booking.create_booking(
        h.ctx(),
        NewBookingArgs(
            guest_name=kw.get("name", "Asha Rao"),
            phone=kw.get("phone", "+919876543210"),
            room_type=room_type,
            check_in=d(offset),
            check_out=d(offset + nights),
            adults=2,
            extras=kw.get("extras") or [],
        ),
        engine=engine,
        now=NOW,
    )
    assert not isinstance(res, ToolError) and not hasattr(res, "code"), res
    return res


@pytest.fixture
def hotel(make_hotel: Any, app_engine: Any) -> Any:
    """Deluxe 101, 102 (₹3,500) and Suite 301 (₹6,500), with the test extras."""
    return make_hotel(extras=TEST_EXTRAS)


def _mgr(h: Any) -> Any:
    return h.ctx("manager")


# ------------------------------------------------------------------ occupancy


def test_occupancy_counts_each_night_of_a_stay(hotel, app_engine) -> None:  # type: ignore[no-untyped-def]
    _book(hotel, app_engine, 1, nights=2)  # nights d1, d2
    _book(hotel, app_engine, 2, nights=1, room_type="Suite")  # night d2
    rep = analytics.occupancy(
        _mgr(hotel), OccupancyArgs(start_date=d(1), end_date=d(3)), engine=app_engine
    )
    assert rep.rooms_in_service == 3
    assert [(n.night, n.rooms_booked, n.rooms_free) for n in rep.nights] == [
        (d(1), 1, 2),
        (d(2), 2, 1),
        (d(3), 0, 3),
    ]
    assert [n.occupancy_pct for n in rep.nights] == [
        Decimal("33.3"),
        Decimal("66.7"),
        Decimal("0.0"),
    ]
    assert rep.average_occupancy_pct == Decimal("33.3")  # 3 room-nights of 9


def test_occupancy_one_night_leaves_out_cancelled_and_out_of_service(
    make_hotel, app_engine
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel(out_of_service=("102",))
    b = _book(h, app_engine, 1, nights=1, room_type="Suite")
    _book(h, app_engine, 1, nights=1)
    with tenant_session(h.id, app_engine) as s:
        s.execute(
            update(Booking)
            .where(Booking.hotel_id == h.id, Booking.reference == b.reference)
            .values(status="cancelled")
        )
    rep = analytics.occupancy(_mgr(h), OccupancyArgs(start_date=d(1)), engine=app_engine)
    assert rep.rooms_in_service == 2 and rep.end_date == d(1)
    assert rep.nights[0].rooms_booked == 1 and rep.nights[0].occupancy_pct == Decimal("50.0")


# ------------------------------------------------------------------ bookings


def test_bookings_list_masks_phones_and_filters(hotel, app_engine) -> None:  # type: ignore[no-untyped-def]
    a = _book(hotel, app_engine, 1, extras=[ExtraRequest(extra="breakfast")])
    b = _book(hotel, app_engine, 5, room_type="Suite", name="Ravi Menon", phone="+919000001111")
    everything = analytics.bookings(_mgr(hotel), BookingsArgs(), engine=app_engine)
    assert everything.count == 2 and not everything.truncated
    assert [r.reference for r in everything.bookings] == [a.reference, b.reference]
    first = everything.bookings[0]
    assert first.phone_masked.endswith("3210") and "98765" not in first.phone_masked  # SEC-08
    assert first.extras == ["Breakfast x4"]  # stored units: 2 guests x 2 nights
    assert first.nights == 2
    assert first.price_total == Decimal(
        "8800.00"
    )  # 2 x 3,500 + breakfast 2 guests x 2 nights x 450
    dumped = everything.model_dump_json()
    assert "+919876543210" not in dumped and "9000001111" not in dumped

    suites = analytics.bookings(_mgr(hotel), BookingsArgs(room_type="suite"), engine=app_engine)
    assert [r.guest_name for r in suites.bookings] == ["Ravi Menon"]
    later = analytics.bookings(
        _mgr(hotel), BookingsArgs(check_in_from=d(2), check_in_to=d(9)), engine=app_engine
    )
    assert [r.reference for r in later.bookings] == [b.reference]
    by_ref = analytics.bookings(
        _mgr(hotel), BookingsArgs(reference=a.reference.lower()), engine=app_engine
    )
    assert by_ref.count == 1
    cancelled = analytics.bookings(_mgr(hotel), BookingsArgs(status="cancelled"), engine=app_engine)
    assert cancelled.count == 0


def test_bookings_unknown_room_type_lists_the_real_ones(hotel, app_engine) -> None:  # type: ignore[no-untyped-def]
    err = analytics.bookings(_mgr(hotel), BookingsArgs(room_type="Villa"), engine=app_engine)
    assert isinstance(err, ToolError) and err.code == "unknown_room_type"
    assert "Deluxe" in err.message and "Suite" in err.message


# ------------------------------------------------------------------ revenue + extras


def test_revenue_splits_room_and_extras_by_check_in_date(hotel, app_engine) -> None:  # type: ignore[no-untyped-def]
    _book(
        hotel,
        app_engine,
        1,
        extras=[ExtraRequest(extra="breakfast"), ExtraRequest(extra="airport_pickup")],
    )
    _book(hotel, app_engine, 3, nights=1, room_type="Suite")
    _book(hotel, app_engine, 10, nights=1)  # outside the range
    rep = analytics.revenue(
        _mgr(hotel), DateRangeArgs(start_date=d(1), end_date=d(3)), engine=app_engine
    )
    assert rep.bookings == 2
    assert rep.room_revenue == Decimal("13500.00")  # 7,000 + 6,500
    assert rep.extras_revenue == Decimal("3000.00")  # breakfast 1,800 + pickup 1,200
    assert rep.total_revenue == Decimal("16500.00")

    sales = analytics.extras_sales(
        _mgr(hotel), DateRangeArgs(start_date=d(1), end_date=d(3)), engine=app_engine
    )
    assert [(x.extra, x.revenue) for x in sales.lines] == [
        ("breakfast", Decimal("1800.00")),
        ("airport_pickup", Decimal("1200.00")),
    ]
    assert sales.total_revenue == Decimal("3000.00")

    empty = analytics.revenue(
        _mgr(hotel), DateRangeArgs(start_date=d(20), end_date=d(21)), engine=app_engine
    )
    assert empty.bookings == 0 and empty.total_revenue == Decimal("0.00")


# ------------------------------------------------------------------ alerts + outcomes


def test_open_alerts_and_conversation_outcomes(hotel, app_engine) -> None:  # type: ignore[no-untyped-def]
    ended = datetime.combine(d(-1), datetime.min.time(), tzinfo=UTC) + timedelta(hours=8)
    with tenant_session(hotel.id, app_engine) as s:
        s.add_all(
            [
                Alert(
                    hotel_id=hotel.id,
                    reason="asked_for_human",
                    summary="Wants a call",
                    status="open",
                ),
                Alert(hotel_id=hotel.id, reason="complaint", summary="Noisy room", status="taken"),
                Alert(hotel_id=hotel.id, reason="complaint", summary="Done", status="resolved"),
            ]
        )
        for outcome, summary in [("booked", "x"), ("booked", None), ("info", "y")]:
            s.add(
                Conversation(
                    hotel_id=hotel.id,
                    status="ended",
                    ended_at=ended,
                    outcome=outcome,
                    summary=summary,
                )
            )
        s.add(Conversation(hotel_id=hotel.id, status="active"))
    alerts = analytics.open_alerts(_mgr(hotel), engine=app_engine)
    assert alerts.count == 2 and {a.status for a in alerts.alerts} == {"open", "taken"}
    assert all(a.created_at.utcoffset() == timedelta(hours=5, minutes=30) for a in alerts.alerts)

    rep = analytics.conversation_outcomes(
        _mgr(hotel), DateRangeArgs(start_date=d(-1), end_date=d(0)), engine=app_engine
    )
    assert rep.ended == 3 and rep.without_summary == 1
    assert rep.by_outcome == {"booked": 2, "changed": 0, "cancelled": 0, "info": 1, "handed_off": 0}


# ------------------------------------------------------------------ manager only


@pytest.mark.parametrize("role", ["guest", "system"])
@pytest.mark.parametrize(
    "tool",
    ["occupancy", "bookings", "revenue", "open_alerts", "conversation_outcomes", "extras_sales"],
)
def test_report_tools_refuse_non_manager_roles(hotel, app_engine, tool, role) -> None:  # type: ignore[no-untyped-def]
    args: dict[str, Any] = {
        "occupancy": {"start_date": str(d(1))},
        "bookings": {},
        "revenue": {"start_date": str(d(1)), "end_date": str(d(2))},
        "open_alerts": {},
        "conversation_outcomes": {"start_date": str(d(1)), "end_date": str(d(2))},
        "extras_sales": {"start_date": str(d(1)), "end_date": str(d(2))},
    }[tool]
    res = contracts.invoke(tool, hotel.ctx(role), args, engine=app_engine)
    assert isinstance(res, ToolError) and res.code == "invalid_request"
