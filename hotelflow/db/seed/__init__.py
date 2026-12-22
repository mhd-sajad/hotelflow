"""Demo data for the two seeded hotels (SPEC §15).

``uv run python -m hotelflow.db.seed [--reset]``

* Hotels, room types and rooms match SPEC §15 (Sunrise Inn 10 Deluxe + 5 Suite, Lakeview
  Retreat 8 Garden + 6 Lake View + 2 Villa).
* Bookings are generated **relative to today** (hotel time), so the demo always has past
  (completed, cancelled, no-show), in-house (checked_in) and future (confirmed) stays, plus one
  "hotel full" date per hotel for BR-33.
* Runs as the owner role (``MIGRATION_DATABASE_URL``) because ``--reset`` deletes; every write
  still goes through ``tenant_session`` so RLS ``WITH CHECK`` applies.
* Extras (BR-70, Day 3): each hotel gets its bookable extras; a demo hotel that already exists
  gets any missing extras added, so an existing dev database needs no ``--reset``. About a third
  of the generated bookings carry breakfast, priced like the engine does (BR-73).
* Staff logins (Day 6, owner 15 Dec): each hotel gets ``manager@<slug>.demo`` and
  ``housekeeping@<slug>.demo`` with the password ``demo-password`` (``STAFF_PASSWORD``), so the
  manager portal and the housekeeping page open in the local demo. Local demo only: these
  are public credentials, so a hosted copy must not run this seed as is.
* Idempotent: a hotel that already exists is left alone (apart from missing extras and staff
  logins) unless ``--reset`` is given.

The policy PDFs in this folder are ingested by the RAG pipeline (Day 2), not here.
"""

from __future__ import annotations

import os
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import Engine, create_engine, delete, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from hotelflow.db.config import owner_database_url
from hotelflow.db.models import Booking, BookingExtra, Extra, Hotel, Room, RoomType, User
from hotelflow.db.session import tenant_session
from hotelflow.runtime import is_production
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
    # Demo photo served by the web app from web/public/rooms/ (licences in LICENSES.md there)
    image_url: str | None = None


@dataclass(frozen=True)
class ExtraSeed:
    key: str
    name: str
    price: Decimal
    unit: rules.ExtraUnit
    description: str
    active: bool = True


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
    extras: list[ExtraSeed] = field(default_factory=list)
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
                image_url="/rooms/city.jpg",
            ),
            RoomTypeSeed(
                "Suite",
                3,
                2,
                Decimal("6500.00"),
                "Separate living room, king bed and sofa bed, city view, bathtub, minibar, "
                "air conditioning, free Wi-Fi, two TVs.",
                [(f"3{n:02d}", 3) for n in range(1, 6)],
                image_url="/rooms/suite.jpg",
            ),
        ],
        full_type="Suite",
        full_offset_days=10,
        out_of_service=["205"],
        extras=[
            ExtraSeed(
                "breakfast",
                "Breakfast",
                Decimal("450.00"),
                "per_guest_per_night",
                "Buffet breakfast at Morning Table, 7:00 to 10:30 am.",
            ),
            ExtraSeed(
                "extra_bed",
                "Extra bed",
                Decimal("800.00"),
                "per_night",
                "Folding bed with linen, set up before arrival.",
            ),
            ExtraSeed(
                "airport_transfer",
                "Airport transfer",
                Decimal("1500.00"),
                "per_stay",
                "Private car, one way, airport to hotel or hotel to airport.",
            ),
            ExtraSeed(
                "city_tour",
                "Half-day city tour",
                Decimal("1800.00"),
                "per_stay",
                "Guided half-day tour by car.",
                active=False,  # switched off: shows BR-70 on/off and BR-74
            ),
        ],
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
                image_url="/rooms/garden.jpg",
            ),
            RoomTypeSeed(
                "Lake View",
                2,
                2,
                Decimal("7000.00"),
                "Balcony facing the lake, king bed, day bed for children, bathtub, air "
                "conditioning, free Wi-Fi.",
                [(f"L{n:02d}", 1) for n in range(1, 7)],
                image_url="/rooms/lake.jpg",
            ),
            RoomTypeSeed(
                "Villa",
                4,
                2,
                Decimal("14000.00"),
                "Private two-bedroom villa with plunge pool, lake view, living area, "
                "kitchenette, free Wi-Fi.",
                [("V1", 0), ("V2", 0)],
                image_url="/rooms/villa.jpg",
            ),
        ],
        full_type="Villa",
        full_offset_days=5,
        # No airport extra: the Lakeview PDF deliberately says nothing about airports (AC-12).
        extras=[
            ExtraSeed(
                "breakfast",
                "Breakfast",
                Decimal("600.00"),
                "per_guest_per_night",
                "Breakfast at the Lakeside Restaurant, 7:30 to 10:30 am.",
            ),
            ExtraSeed(
                "extra_bed",
                "Extra bed",
                Decimal("1000.00"),
                "per_night",
                "Extra bed with linen, set up before arrival.",
            ),
            ExtraSeed(
                "spa_massage",
                "Ayurvedic massage",
                Decimal("2500.00"),
                "per_stay",
                "One 60-minute Ayurvedic massage at the spa.",
            ),
        ],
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


def _add_missing_extras(s: Session, hotel_id: uuid.UUID, spec: HotelSeed) -> dict[str, Extra]:
    existing = {e.key: e for e in s.scalars(select(Extra).where(Extra.hotel_id == hotel_id))}
    for x in spec.extras:
        if x.key in existing:
            continue
        extra = Extra(
            hotel_id=hotel_id,
            key=x.key,
            name=x.name,
            description=x.description,
            price=x.price,
            unit=x.unit,
            active=x.active,
        )
        s.add(extra)
        s.flush()
        existing[x.key] = extra
    return existing


def seed_extras(engine: Engine, spec: HotelSeed) -> dict[str, Extra]:
    """Add the hotel's extras whose key is missing (BR-70). Existing rows are left alone."""
    with tenant_session(demo_hotel_id(spec.slug), engine, allow_owner=True) as s:
        return _add_missing_extras(s, demo_hotel_id(spec.slug), spec)


STAFF_PASSWORD = "demo-password"  # noqa: S105 - public demo login, local demo only
STAFF_ROLES = ("manager", "housekeeping")
MIN_PRODUCTION_PASSWORD = 12
LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "db", ""}  # "db" = the compose service


def staff_password() -> str:
    """The demo staff password: ``STAFF_PASSWORD`` if set, else ``demo-password`` locally.

    In production (``HOTELFLOW_ENV=production``, docs/deployment.md §4) it must be set, differ
    from ``demo-password`` and have 12+ characters: visitors may chat with the demo hotels, but
    their manager portals are not public (SEC-06).
    """
    value = os.environ.get("STAFF_PASSWORD", "")
    if is_production():
        if not value or value == STAFF_PASSWORD or len(value) < MIN_PRODUCTION_PASSWORD:
            raise RuntimeError(
                "production seed needs STAFF_PASSWORD: 12+ characters, not the demo password"
            )
        return value
    return value or STAFF_PASSWORD


def ensure_local_reset(database_url: str) -> None:
    """Refuse to delete or recreate data in production or on a database that isn't local.

    ``seed --reset`` and ``scripts/demo.sh reset`` (``seed.demo reset``) delete every hotel's
    conversations and every non-demo hotel; that must never reach the Azure database."""
    host = make_url(database_url).host or ""
    if is_production() or host not in LOCAL_DB_HOSTS:
        raise RuntimeError(
            f"refusing to reset demo data on {host or 'this database'}: resets are for the "
            "local demo only (HOTELFLOW_ENV=local and a local database host)"
        )


def staff_email(slug: str, role: str) -> str:
    return f"{role}@{slug}.demo"


def seed_staff(engine: Engine, spec: HotelSeed) -> list[str]:
    """Add the demo manager and housekeeping logins that are missing and set the current
    ``staff_password()`` on existing ones; returns the emails that were added."""
    from hotelflow.api.security import (
        hash_password,  # same argon2id settings as sign-up
        verify_password,
    )

    password = staff_password()
    hotel_id = demo_hotel_id(spec.slug)
    added: list[str] = []
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        for role in STAFF_ROLES:
            email = staff_email(spec.slug, role)
            user = s.scalar(select(User).where(User.email == email))
            if user is None:
                s.add(
                    User(
                        hotel_id=hotel_id,
                        email=email,
                        password_hash=hash_password(password),
                        role=role,
                    )
                )
                added.append(email)
            elif not verify_password(password, user.password_hash):
                # STAFF_PASSWORD changed (rotation, or a first production seed over a copy
                # made with the demo password): the next seed run sets the new one.
                user.password_hash = hash_password(password)
    return added


def seed_bookings(
    s: Session, hotel_id: uuid.UUID, spec: HotelSeed, today: date, extras: dict[str, Extra]
) -> date:
    """Generate the demo bookings, relative to ``today`` (hotel date), for a hotel whose room
    types and rooms already exist (seed, and ``demo_data clean-demo-activity``). Same random
    pattern every time for the same ``today``. Returns the "hotel full" check-in date."""
    hotel_rules = rules.HotelRules(
        timezone=spec.timezone,
        checkin_time=spec.checkin_time,
        checkout_time=spec.checkout_time,
        max_advance_days=spec.max_advance_days,
        cancel_cutoff_h=spec.cancel_cutoff_h,
    )
    rng = random.Random(f"hotelflow-seed-{spec.slug}")  # noqa: S311 - demo data, not security
    breakfast = extras.get("breakfast")
    # Separate RNG so adding extras doesn't change the Day 1 booking pattern.
    xrng = random.Random(f"hotelflow-seed-extras-{spec.slug}")  # noqa: S311 - demo data
    rooms = {
        (rt_name, room.number): room
        for room, rt_name in s.execute(
            select(Room, RoomType.name)
            .join(RoomType, RoomType.id == Room.room_type_id)
            .where(Room.hotel_id == hotel_id)
        )
    }
    refs: set[str] = set()
    full_ci = today + timedelta(days=spec.full_offset_days)
    full_range = (full_ci, full_ci + timedelta(days=2))
    for rt_spec in spec.room_types:
        for number, _floor in rt_spec.rooms:
            room = rooms.get((rt_spec.name, number))
            if room is None or room.status == "out_of_service":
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
                booking = Booking(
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
                s.add(booking)
                if breakfast is not None and xrng.random() < 0.33:
                    s.flush()
                    units = rules.extra_units(
                        "per_guest_per_night", booking.adults + booking.children, (co - ci).days
                    )
                    total = rules.extra_total(breakfast.price, units)
                    s.add(
                        BookingExtra(
                            hotel_id=hotel_id,
                            booking_id=booking.id,
                            extra_id=breakfast.id,
                            quantity=units,
                            unit_price=breakfast.price,
                            total_price=total,
                        )
                    )
                    booking.price_total += total  # stored total = room + extras (AC-16)
    s.flush()
    return full_ci


def seed_hotel(engine: Engine, spec: HotelSeed, *, today_utc: datetime, reset: bool) -> bool:
    """Create one demo hotel. Returns False if it already existed and ``reset`` is off."""
    hotel_id = demo_hotel_id(spec.slug)
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        existing = s.get(Hotel, hotel_id)
        if existing is not None and reset:
            # Booking -> room FKs are checked at statement end, so one cascade clears it all.
            s.execute(delete(Hotel).where(Hotel.id == hotel_id))
            s.flush()
    if existing is not None and not reset:
        seed_extras(engine, spec)  # Day 3: an existing dev database gets the new extras
        seed_staff(engine, spec)  # Day 6: ... and the demo staff logins
        return False

    hotel_rules = rules.HotelRules(
        timezone=spec.timezone,
        checkin_time=spec.checkin_time,
        checkout_time=spec.checkout_time,
        max_advance_days=spec.max_advance_days,
        cancel_cutoff_h=spec.cancel_cutoff_h,
    )
    today = rules.hotel_today(today_utc, hotel_rules)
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
        extras = _add_missing_extras(s, hotel_id, spec)
        for rt_spec in spec.room_types:
            rt = RoomType(
                hotel_id=hotel_id,
                name=rt_spec.name,
                capacity_adults=rt_spec.capacity_adults,
                capacity_children=rt_spec.capacity_children,
                description=rt_spec.description,
                nightly_price=rt_spec.nightly_price,
                image_url=rt_spec.image_url,
            )
            s.add(rt)
            s.flush()
            for number, floor in rt_spec.rooms:
                status = "out_of_service" if number in spec.out_of_service else "ready"
                s.add(
                    Room(
                        hotel_id=hotel_id,
                        room_type_id=rt.id,
                        number=number,
                        floor=floor,
                        status=status,
                    )
                )
            s.flush()
        full_ci = seed_bookings(s, hotel_id, spec, today, extras)
        s.flush()
        n = len(s.scalars(select(Booking.id).where(Booking.hotel_id == hotel_id)).all())
        print(
            f"seeded {spec.slug}: {n} bookings, {len(extras)} extras, "
            f"full {spec.full_type} on {full_ci}"
        )
    return True


def seed_demo_hotels() -> bool:
    """``SEED_DEMO_HOTELS`` (default true). The Azure migrate job seeds on every deploy, so after
    ``demo_data remove-demo-hotels`` this is set to false to keep them removed."""
    value = os.environ.get("SEED_DEMO_HOTELS", "true").strip().lower() or "true"
    if value not in {"true", "false"}:
        raise ValueError(f"SEED_DEMO_HOTELS must be true or false, not {value!r}")
    return value == "true"


def seed(*, reset: bool = False, engine: Engine | None = None, now: datetime | None = None) -> None:
    if not seed_demo_hotels():
        print("SEED_DEMO_HOTELS=false: demo hotels not seeded")
        return
    engine = engine or _owner_engine()
    if reset:
        ensure_local_reset(engine.url.render_as_string(hide_password=True))
    staff_password()  # fail before writing anything when production has no proper password
    now = now or datetime.now(UTC)
    for spec in HOTELS:
        if not seed_hotel(engine, spec, today_utc=now, reset=reset):
            print(f"{spec.slug} already exists; use --reset to recreate it")
        seed_staff(engine, spec)
        logins = ", ".join(staff_email(spec.slug, r) for r in STAFF_ROLES)
        # Never print a real password (CLAUDE.md §5.8); the local demo one is public.
        shown = "from STAFF_PASSWORD" if os.environ.get("STAFF_PASSWORD") else STAFF_PASSWORD
        print(f"{spec.slug} staff logins: {logins} (password {shown})")
