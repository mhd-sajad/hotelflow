"""Demo-day data: reset and pre-flight check (Day 6 QA, owner 16 Dec).

``uv run python -m hotelflow.db.seed.demo reset``  (``scripts/demo.sh reset``)
``uv run python -m hotelflow.db.seed.demo check``  (run by ``scripts/demo.sh start`` and ``reset``)

* **reset** deletes every hotel that is not one of the two demo hotels (sign-up test hotels,
  leftover scratch hotels), then recreates the demo hotels with ``seed(reset=True)``: all their
  bookings, conversations, messages, alerts, documents and summaries go, and fresh seed data comes
  back. Each hotel's LangGraph checkpoint rows are deleted first, inside its tenant session
  (their RLS policy only shows them through a live conversation). The demo PDFs must be
  ingested again afterwards (``scripts/demo.sh reset`` does it).
  The seed fills rooms at random, so reset then frees the rooms that ``docs/demo-script.md``
  books (``NEEDS``) by deleting generated future bookings on those dates, until each need has
  one spare room. Local demo only: it deletes data.
* **check** reports, for each need, how many rooms of that type are free on those dates and
  prints ``OK`` or exactly what is blocked. Exit code 1 when something is blocked.

Runs as the owner role (``MIGRATION_DATABASE_URL``) like the seed; every delete still goes
through ``tenant_session``. Hotel ids are listed through ``hotelflow_hotel_ids()`` as the app
role (``DATABASE_URL``), the same SECURITY DEFINER lookup the BR-42 job uses.
"""

from __future__ import annotations

import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, Engine, delete, func, select, text
from sqlalchemy.orm import Session

from hotelflow.agents.dates import weekend
from hotelflow.db.models import Booking, Hotel, Room, RoomType
from hotelflow.db.seed import HOTELS, _owner_engine, demo_hotel_id, ensure_local_reset, seed
from hotelflow.db.session import app_engine, tenant_session
from hotelflow.tools.booking_rules import ACTIVE_STATUSES, HotelRules, hotel_today, stay_range

DEMO_SLUGS = {spec.slug for spec in HOTELS}
CHECKPOINT_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")

# Step 5 of docs/demo-script.md books these exact dates.
EXTRAS_STAY = (date(2026, 12, 29), date(2027, 1, 1))


@dataclass(frozen=True)
class Need:
    slug: str
    room_type: str
    check_in: date
    check_out: date
    rooms: int
    why: str


def needs(today: date) -> list[Need]:
    """Rooms the demo script books (docs/demo-script.md), for a demo run on ``today``."""
    sat_in, sat_out = weekend(today)
    out = [
        Need("sunrise-inn", "Deluxe", sat_in, sat_out, 3, "steps 2-3: 1 + 2 Deluxe this weekend"),
    ]
    if today < EXTRAS_STAY[0]:
        out.append(Need("sunrise-inn", "Deluxe", *EXTRAS_STAY, 1, "step 5: Deluxe with extras"))
    return out


def _rules(hotel: Hotel) -> HotelRules:
    return HotelRules(
        timezone=hotel.timezone,
        checkin_time=hotel.checkin_time,
        checkout_time=hotel.checkout_time,
        max_advance_days=hotel.max_advance_days,
        cancel_cutoff_h=hotel.cancel_cutoff_h,
    )


def _overlap(start_at: datetime, end_at: datetime) -> Any:
    return func.tstzrange(Booking.start_at, Booking.end_at, "[)").op("&&")(
        func.tstzrange(start_at, end_at, "[)")
    )


def _free_and_blockers(
    engine: Engine, need: Need
) -> tuple[int, int, list[tuple[str, str, datetime]]]:
    """(free rooms, rooms in service, [(room, reference, start)] of bookings in the way)."""
    hotel_id = demo_hotel_id(need.slug)
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        hotel = s.get(Hotel, hotel_id)
        if hotel is None:
            return 0, 0, []
        start_at, end_at = stay_range(need.check_in, need.check_out, _rules(hotel))
        rows = s.execute(
            select(Room.number, Booking.reference, Booking.start_at)
            .join(RoomType, RoomType.id == Room.room_type_id)
            .outerjoin(
                Booking,
                (Booking.room_id == Room.id)
                & Booking.status.in_(ACTIVE_STATUSES)
                & _overlap(start_at, end_at),
            )
            .where(
                Room.hotel_id == hotel_id,
                RoomType.name == need.room_type,
                Room.status != "out_of_service",
            )
            .order_by(Room.number)
        ).all()
    rooms = {r.number for r in rows}
    blocked = [(r.number, r.reference, r.start_at) for r in rows if r.reference is not None]
    return len(rooms - {b[0] for b in blocked}), len(rooms), blocked


def check(engine: Engine | None = None, *, now: datetime | None = None) -> list[str]:
    """Problems that would break the demo script (empty list = OK). Prints a line per need."""
    engine = engine or _owner_engine()
    today = _today(engine, now)
    problems: list[str] = []
    for need in needs(today):
        free, total, _ = _free_and_blockers(engine, need)
        span = f"{need.check_in:%a %d %b} to {need.check_out:%a %d %b}"
        line = (
            f"{need.slug} {need.room_type} {span}: {free} of {total} free, "
            f"need {need.rooms} ({need.why})"
        )
        print(("ok       " if free >= need.rooms else "BLOCKED  ") + line)
        if free < need.rooms:
            problems.append(line)
    return problems


def _today(engine: Engine, now: datetime | None) -> date:
    hotel_id = demo_hotel_id(HOTELS[0].slug)
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        hotel = s.get(Hotel, hotel_id)
        if hotel is None:
            raise SystemExit(f"{HOTELS[0].slug} is not seeded: run scripts/demo.sh reset")
        return hotel_today(now or datetime.now(UTC), _rules(hotel))


def _drop_checkpoints(session: Session, hotel_id: uuid.UUID) -> None:
    for table in CHECKPOINT_TABLES:
        session.execute(
            text(
                f"DELETE FROM {table} WHERE thread_id IN "  # noqa: S608 - fixed table names
                "(SELECT id::text FROM conversations WHERE hotel_id = :h)"
            ),
            {"h": hotel_id},
        )


def _all_hotel_ids() -> list[uuid.UUID]:
    with app_engine().connect() as conn:
        return list(conn.execute(text("SELECT hotelflow_hotel_ids()")).scalars())


def make_room(engine: Engine, *, now: datetime | None = None, spare: int = 1) -> int:
    """Delete generated future bookings in the way of each need until it has ``spare`` extra
    rooms. Only bookings that start after today and are not checked in. Returns how many."""
    today = _today(engine, now)
    removed = 0
    for need in needs(today):
        free, _, blocked = _free_and_blockers(engine, need)
        missing = need.rooms + spare - free
        hotel_id = demo_hotel_id(need.slug)
        for room, reference, start_at in blocked:
            if missing <= 0:
                break
            with tenant_session(hotel_id, engine, allow_owner=True) as s:
                hotel = s.get(Hotel, hotel_id)
                if hotel is None:
                    break
                tomorrow, _ = stay_range(
                    today + timedelta(days=1), today + timedelta(days=2), _rules(hotel)
                )
                if start_at < tomorrow:
                    continue  # in-house or arriving today: leave it
                # Free the whole room for the stay: every booking on it in that window.
                start, end = stay_range(need.check_in, need.check_out, _rules(hotel))
                room_id = s.scalar(
                    select(Room.id).where(Room.hotel_id == hotel_id, Room.number == room)
                )
                result = s.execute(
                    delete(Booking).where(
                        Booking.hotel_id == hotel_id,
                        Booking.room_id == room_id,
                        Booking.status.in_(ACTIVE_STATUSES),
                        Booking.start_at >= tomorrow,
                        _overlap(start, end),
                    )
                )
                gone = cast(CursorResult[Any], result).rowcount
            if gone:
                removed += gone
                missing -= 1
                print(f"freed room {room} for {need.why} (removed seeded booking {reference})")
    return removed


def reset(engine: Engine | None = None, *, now: datetime | None = None) -> None:
    engine = engine or _owner_engine()
    # Deletes every non-demo hotel: local demo only, never production (docs/deployment.md §4).
    ensure_local_reset(engine.url.render_as_string(hide_password=True))
    for hotel_id in _all_hotel_ids():
        with tenant_session(hotel_id, engine, allow_owner=True) as s:
            hotel = s.get(Hotel, hotel_id)
            if hotel is None:
                continue
            _drop_checkpoints(s, hotel_id)
            if hotel.slug not in DEMO_SLUGS:
                s.execute(delete(Hotel).where(Hotel.id == hotel_id))
                print(f"deleted test hotel {hotel.slug}")
    seed(reset=True, engine=engine, now=now)
    make_room(engine, now=now)


def main(argv: list[str]) -> int:
    if argv[:1] == ["reset"]:
        reset()  # scripts/demo.sh then re-ingests the PDFs and runs `check`
        return 0
    if argv[:1] == ["check"]:
        problems = check()
        if problems:
            print("Demo pre-flight: BLOCKED. Run scripts/demo.sh reset, or free these rooms.")
            return 1
        print("Demo pre-flight: OK")
        return 0
    print("usage: python -m hotelflow.db.seed.demo reset|check")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
