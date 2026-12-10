"""AC-02 / BR-12: 50 concurrent attempts on the same room and dates create exactly one booking.

All attempts start together (threading.Barrier), each on its own connection as the app role.
The engine's availability check passes for many of them at once, so only the exclusion
constraint can stop the double booking; the losers get a typed error, never an exception.
"""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from psycopg import errors as pg_errors
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError

from hotelflow.db.models import Booking
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking as bk
from hotelflow.tools import booking_rules as rules
from tests.conftest import NOW, d

ATTEMPTS = 50


def _race(fn, n: int = ATTEMPTS) -> list:  # type: ignore[no-untyped-def]
    barrier = threading.Barrier(n)

    def run(i: int):  # type: ignore[no-untyped-def]
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(run, range(n)))


def _active_count(engine: Engine, hotel_id: uuid.UUID) -> int:
    with tenant_session(hotel_id, engine) as s:
        return s.scalar(
            select(func.count()).where(
                Booking.hotel_id == hotel_id, Booking.status.in_(rules.ACTIVE_STATUSES)
            )
        )


def test_ac02_fifty_parallel_chat_bookings_exactly_one_wins(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel({"Villa": (4, 2, "14000.00", ["V1"])})

    def attempt(i: int) -> bk.BookingSummary | bk.BookingError:
        args = bk.NewBookingArgs(
            guest_name=f"Guest {i}",
            phone=f"98{i:08d}",
            room_type="Villa",
            check_in_date=d(7),
            check_out_date=d(9),
            adults=2,
        )
        return bk.create_booking(hotel.ctx(), args, now=NOW, engine=app_engine)

    results = _race(attempt)
    wins = [r for r in results if isinstance(r, bk.BookingSummary)]
    losses = [r for r in results if isinstance(r, bk.BookingError)]
    assert len(wins) == 1
    assert len(losses) == ATTEMPTS - 1
    assert {e.code for e in losses} <= {"no_longer_available", "not_available"}
    assert _active_count(app_engine, hotel.id) == 1


def test_ac02_constraint_alone_stops_raw_parallel_inserts(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    """Bypass the engine's own checks entirely: the database is the last line (BR-12)."""
    hotel = make_hotel({"Villa": (4, 2, "14000.00", ["V1"])})
    room_id = hotel.rooms["V1"]
    start = NOW + timedelta(days=7)
    end = start + timedelta(days=2)

    def attempt(i: int) -> str:
        try:
            with tenant_session(hotel.id, app_engine) as s:
                s.execute(
                    text(
                        "INSERT INTO bookings (hotel_id, reference, room_id, guest_name, phone,"
                        " start_at, end_at, adults, price_total)"
                        " VALUES (:h, :ref, :room, 'G', '+910000000000', :s, :e, 1, 1)"
                    ),
                    {
                        "h": hotel.id,
                        "ref": f"HF-{900000 + i}",
                        "room": room_id,
                        "s": start,
                        "e": end,
                    },
                )
            return "ok"
        except DBAPIError as exc:
            # The database refuses with an exclusion violation, or picks a deadlock victim
            # when two inserts check each other's uncommitted row. Either way: no booking.
            assert isinstance(exc.orig, pg_errors.ExclusionViolation | pg_errors.DeadlockDetected)
            return "refused"

    results = _race(attempt)
    assert results.count("ok") == 1
    assert results.count("refused") == ATTEMPTS - 1
    assert _active_count(app_engine, hotel.id) == 1


def test_ac02_parallel_bookings_fill_a_room_type_without_overlap(
    app_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    """50 guests, 3 rooms of the type: exactly 3 bookings, one per room."""
    hotel = make_hotel({"Garden": (2, 1, "4500.00", ["G1", "G2", "G3"])})

    def attempt(i: int) -> bk.BookingSummary | bk.BookingError:
        args = bk.NewBookingArgs(
            guest_name=f"Guest {i}",
            phone=f"97{i:08d}",
            room_type="Garden",
            check_in_date=d(3),
            check_out_date=d(6),
            adults=1,
        )
        return bk.create_booking(hotel.ctx(), args, now=NOW, engine=app_engine)

    results = _race(attempt)
    wins = [r for r in results if isinstance(r, bk.BookingSummary)]
    assert sorted(w.room_number for w in wins) == ["G1", "G2", "G3"]
    assert len({w.reference for w in wins}) == 3
    assert _active_count(app_engine, hotel.id) == 3
