"""Demo data for the two seeded hotels (SPEC §15).

``uv run python -m hotelflow.db.seed [--reset]``

* Hotels, room types and rooms match SPEC §15 (Sunrise Inn 10 Deluxe + 5 Suite, Lakeview
  Retreat 8 Garden + 6 Lake View + 2 Villa).
* Bookings are generated **relative to today** (hotel time), so the demo always has past
  (completed, cancelled, no-show), in-house (checked_in) and future (confirmed) stays, plus one
  "hotel full" date per hotel for BR-33.
* Runs as the owner role (``MIGRATION_DATABASE_URL``) because ``--reset`` deletes; every write
  still goes through ``tenant_session`` so RLS ``WITH CHECK`` applies.
* Idempotent: a hotel that already exists is left alone unless ``--reset`` is given.

The policy PDFs in this folder are ingested by the RAG pipeline (Day 2), not here.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import Engine, create_engine, delete, select

from hotelflow.db.config import owner_database_url
from hotelflow.db.models import Booking, Hotel, Room, RoomType
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking_rules as rules

_NS = uuid.UUID("6f1d3c2e-0b7a-4c39-9a51-2f0e6c1b8d47")


def demo_hotel_id(slug: str) -> uuid.UUID:
    """Stable ids so tests, evals and docs can refer to the demo hotels."""
    return uuid.uuid5(_NS, slug)


@dataclass(frozen=True)
class RoomTypeSeed:
    name: str
    capacity_adults: int
    capacity_children: int
    nightly_price: Decimal
    description: str
    rooms: list[tuple[str, int]]  # (number, floor)


@dataclass(frozen=True)
class HotelSeed:
    slug: str
    name: str
    checkin_time: time
    checkout_time: time
    cancel_cutoff_h: int
    room_types: list[RoomTypeSeed]
    full_type: str  # this type is fully booked on `full_offset_days` (BR-33 demo)
    full_offset_days: int
    out_of_service: list[str] = field(default_factory=list)
    timezone: str = "Asia/Kolkata"
    max_advance_days: int = 90


HOTELS = [
    HotelSeed(
        slug="sunrise-inn",
        name="Sunrise Inn",
        checkin_time=time(12, 0),
        checkout_time=time(11, 0),
        cancel_cutoff_h=24,
        room_types=[
            RoomTypeSeed(
                "Deluxe",
                2,
                1,
                Decimal("3500.00"),
                "Queen bed, city view, work desk, air conditioning, free Wi-Fi, TV, tea and "
                "coffee maker, rain shower.",
                [(f"{floor}{n:02d}", floor) for floor in (1, 2) for n in range(1, 6)],
            ),
            RoomTypeSeed(
                "Suite",
                3,
                2,
                Decimal("6500.00"),
                "Separate living room, king bed and sofa bed, city view, bathtub, minibar, "
                "air conditioning, free Wi-Fi, two TVs.",
                [(f"3{n:02d}", 3) for n in range(1, 6)],
            ),
        ],
        full_type="Suite",
        full_offset_days=10,
        out_of_service=["205"],
    ),
    HotelSeed(
        slug="lakeview-retreat",
        name="Lakeview Retreat",
        checkin_time=time(14, 0),
        checkout_time=time(11, 0),
        cancel_cutoff_h=48,
        room_types=[
            RoomTypeSeed(
                "Garden",
                2,
                1,
                Decimal("4500.00"),
                "Ground-floor room opening onto the garden, queen bed, sit-out, air "
                "conditioning, free Wi-Fi.",
                [(f"G{n:02d}", 0) for n in range(1, 9)],
            ),
            RoomTypeSeed(
                "Lake View",
                2,
                2,
                Decimal("7000.00"),
                "Balcony facing the lake, king bed, day bed for children, bathtub, air "
                "conditioning, free Wi-Fi.",
                [(f"L{n:02d}", 1) for n in range(1, 7)],
            ),
            RoomTypeSeed(
                "Villa",
                4,
                2,
                Decimal("14000.00"),
                "Private two-bedroom villa with plunge pool, lake view, living area, "
                "kitchenette, free Wi-Fi.",
                [("V1", 0), ("V2", 0)],
            ),
        ],
        full_type="Villa",
        full_offset_days=5,
    ),
]

GUESTS = [
    "Aarav Sharma",
    "Diya Patel",
    "Rohan Mehta",
    "Ananya Iyer",
    "Kabir Singh",
    "Meera Nair",
    "Vikram Rao",
    "Isha Gupta",
    "Arjun Reddy",
    "Priya Menon",
    "Neha Joshi",
    "Rahul Verma",
    "Sara Thomas",
    "Aditya Kulkarni",
    "Fatima Khan",
    "Karan Malhotra",
    "Lakshmi Pillai",
    "Nikhil Bose",
    "Pooja Desai",
    "Siddharth Jain",
    "Emma Wilson",
    "Lucas Martin",
]

PAST_DAYS = 30
FUTURE_DAYS = 45


def _owner_engine() -> Engine:
    return create_engine(owner_database_url())


def _plan_room(
    rng: random.Random, today: date, blocked: list[tuple[date, date]]
) -> list[tuple[date, date]]:
    """Non-overlapping stays for one room from today-30 to today+45, around blocked ranges."""
    stays = list(blocked)
    d = today - timedelta(days=PAST_DAYS)
    end = today + timedelta(days=FUTURE_DAYS)
    while d < end:
        d += timedelta(days=rng.choice([0, 1, 1, 2, 3, 5]))
        length = rng.choice([1, 1, 2, 2, 3, 4])
        ci, co = d, d + timedelta(days=length)
        if co > end:
            break
        if all(co <= b0 or ci >= b1 for b0, b1 in stays):
            stays.append((ci, co))
        d = co
    return sorted(stays)


def _status(rng: random.Random, today: date, ci: date, co: date) -> str:
    if co <= today:
        return rng.choices(["completed", "cancelled", "no_show"], [16, 2, 1])[0]
    if ci < today:
        return "checked_in"
    return rng.choices(["confirmed", "cancelled"], [12, 1])[0]


def seed_hotel(engine: Engine, spec: HotelSeed, *, today_utc: datetime, reset: bool) -> bool:
    """Create one demo hotel. Returns False if it already existed and ``reset`` is off."""
    hotel_id = demo_hotel_id(spec.slug)
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        existing = s.get(Hotel, hotel_id)
        if existing is not None:
            if not reset:
                return False
            # Booking -> room FKs are checked at statement end, so one cascade clears it all.
            s.execute(delete(Hotel).where(Hotel.id == hotel_id))
            s.flush()

    hotel_rules = rules.HotelRules(
        timezone=spec.timezone,
        checkin_time=spec.checkin_time,
        checkout_time=spec.checkout_time,
        max_advance_days=spec.max_advance_days,
        cancel_cutoff_h=spec.cancel_cutoff_h,
    )
    today = rules.hotel_today(today_utc, hotel_rules)
    rng = random.Random(f"hotelflow-seed-{spec.slug}")  # noqa: S311 - demo data, not security

    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        s.add(
            Hotel(
                id=hotel_id,
                slug=spec.slug,
                name=spec.name,
                timezone=spec.timezone,
                checkin_time=spec.checkin_time,
                checkout_time=spec.checkout_time,
                max_advance_days=spec.max_advance_days,
                cancel_cutoff_h=spec.cancel_cutoff_h,
                listed=True,
            )
        )
        s.flush()
        refs: set[str] = set()
        full_ci = today + timedelta(days=spec.full_offset_days)
        full_range = (full_ci, full_ci + timedelta(days=2))
        for rt_spec in spec.room_types:
            rt = RoomType(
                hotel_id=hotel_id,
                name=rt_spec.name,
                capacity_adults=rt_spec.capacity_adults,
                capacity_children=rt_spec.capacity_children,
                description=rt_spec.description,
                nightly_price=rt_spec.nightly_price,
            )
            s.add(rt)
            s.flush()
            for number, floor in rt_spec.rooms:
                status = "out_of_service" if number in spec.out_of_service else "ready"
                room = Room(
                    hotel_id=hotel_id,
                    room_type_id=rt.id,
                    number=number,
                    floor=floor,
                    status=status,
                )
                s.add(room)
                s.flush()
                if status == "out_of_service":
                    continue
                blocked = [full_range] if rt_spec.name == spec.full_type else []
                for ci, co in _plan_room(rng, today, blocked):
                    forced_full = (ci, co) == full_range and bool(blocked)
                    booking_status = "confirmed" if forced_full else _status(rng, today, ci, co)
                    start_at, end_at = rules.stay_range(ci, co, hotel_rules)
                    ref = rules.new_reference()
                    while ref in refs:
                        ref = rules.new_reference()
                    refs.add(ref)
                    adults = rng.randint(1, rt_spec.capacity_adults)
                    s.add(
                        Booking(
                            hotel_id=hotel_id,
                            reference=ref,
                            room_id=room.id,
                            guest_name=rng.choice(GUESTS),
                            phone=f"+9198{rng.randint(10_000_000, 99_999_999)}",
                            start_at=start_at,
                            end_at=end_at,
                            adults=adults,
                            children=rng.randint(0, rt_spec.capacity_children),
                            status=booking_status,
                            price_total=rules.price_total(rt_spec.nightly_price, (co - ci).days),
                            channel=rng.choice(["chat", "chat", "manager"]),
                        )
                    )
        s.flush()
        n = len(s.scalars(select(Booking.id).where(Booking.hotel_id == hotel_id)).all())
        print(f"seeded {spec.slug}: {n} bookings, full {spec.full_type} on {full_ci}")
    return True


def seed(*, reset: bool = False, engine: Engine | None = None, now: datetime | None = None) -> None:
    engine = engine or _owner_engine()
    now = now or datetime.now(UTC)
    for spec in HOTELS:
        if not seed_hotel(engine, spec, today_utc=now, reset=reset):
            print(f"{spec.slug} already exists; use --reset to recreate it")
