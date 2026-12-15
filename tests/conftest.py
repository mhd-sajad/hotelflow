"""Shared fixtures. DB tests need Postgres 16 + pgvector + btree_gist (docker compose `db`, or
the CI service) with DATABASE_URL (app role) and MIGRATION_DATABASE_URL (owner role).

Every DB test builds its own throw-away hotel(s) with random slugs, so tests never depend on
seed data or on each other.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, delete

from hotelflow.db.config import app_database_url, owner_database_url
from hotelflow.db.models import Extra, Hotel, Room, RoomType
from hotelflow.db.session import tenant_session
from hotelflow.tools.context import ToolContext

ROOT = Path(__file__).resolve().parents[1]

# The DeBERTa injection classifier (~700 MB) is never loaded by the mocked suite: tests that
# need it pass a fake classifier or patch guards.injection.default_classifier.
os.environ["INJECTION_CLASSIFIER"] = "off"


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """Real-LLM tests (`-m llm`) never pass or fail on a fallback reply (SPEC §9.4).

    Any failed gateway call fails the test, even when the agent hid it behind its fallback
    reply; a Groq per-day limit stops the whole session with QUOTA_EXIT_CODE, which CI reports
    as "Groq daily quota exhausted, evals not run" (docs/decisions.md).
    """
    from hotelflow.llm.gateway import QUOTA_EXIT_CODE, QuotaExhausted, take_failures

    if item.get_closest_marker("llm") is None:
        return (yield)
    take_failures()
    try:
        return (yield)
    except QuotaExhausted as exc:  # raised straight out of the test (no agent fallback)
        pytest.exit(f"Groq daily quota exhausted, evals not run: {exc}", QUOTA_EXIT_CODE)
    finally:
        # Also when the test failed on the fallback reply: the failed call is the real cause.
        failures = take_failures()
        quota = [f for f in failures if isinstance(f, QuotaExhausted)]
        if quota:
            pytest.exit(f"Groq daily quota exhausted, evals not run: {quota[0]}", QUOTA_EXIT_CODE)
        if failures:
            pytest.fail(f"LLM call failed, result not scored: {failures[0]!r}", pytrace=False)


# Fixed clock: Mon 4 Jan 2027, 10:00 in India (04:30 UTC). TODAY is the hotel-local date.
NOW = datetime(2027, 1, 4, 4, 30, tzinfo=UTC)
TODAY = date(2027, 1, 4)


def d(offset: int) -> date:
    """A date `offset` days after TODAY."""
    return TODAY + timedelta(days=offset)


@dataclass
class HotelFixture:
    id: uuid.UUID
    slug: str
    room_types: dict[str, uuid.UUID]
    rooms: dict[str, uuid.UUID]  # number -> id
    extras: dict[str, uuid.UUID] = field(default_factory=dict)  # key -> id

    def ctx(self, role: str = "guest", conversation_id: uuid.UUID | None = None) -> ToolContext:
        return ToolContext(hotel_id=self.id, role=role, conversation_id=conversation_id)  # type: ignore[arg-type]


@pytest.fixture(scope="session")
def migrated() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def owner_engine(migrated: None) -> Iterator[Engine]:
    engine = create_engine(owner_database_url())
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine(migrated: None) -> Iterator[Engine]:
    engine = create_engine(app_database_url(), pool_size=10, max_overflow=60)
    yield engine
    engine.dispose()


DEFAULT_TYPES: dict[str, tuple[int, int, str, list[str]]] = {
    # name: (adults, children, nightly price, room numbers)
    "Deluxe": (2, 1, "3500.00", ["101", "102"]),
    "Suite": (3, 2, "6500.00", ["301"]),
}


# key: (name, price, unit, active). Opt-in: make_hotel(extras=TEST_EXTRAS).
TEST_EXTRAS: dict[str, tuple[str, str, str, bool]] = {
    "breakfast": ("Breakfast", "450.00", "per_guest_per_night", True),
    "extra_bed": ("Extra bed", "800.00", "per_night", True),
    "airport_pickup": ("Airport pickup", "1200.00", "per_stay", True),
    "spa": ("Spa session", "2500.00", "per_stay", False),  # switched off
}


@pytest.fixture
def make_hotel(owner_engine: Engine) -> Iterator[Callable[..., HotelFixture]]:
    created: list[uuid.UUID] = []

    def _make(
        types: dict[str, tuple[int, int, str, list[str]]] | None = None,
        *,
        checkin: time = time(12, 0),
        checkout: time = time(11, 0),
        cutoff_h: int = 24,
        max_advance_days: int = 90,
        out_of_service: tuple[str, ...] = (),
        extras: dict[str, tuple[str, str, str, bool]] | None = None,
    ) -> HotelFixture:
        hotel_id = uuid.uuid4()
        slug = f"t-{hotel_id.hex[:12]}"
        rt_ids: dict[str, uuid.UUID] = {}
        room_ids: dict[str, uuid.UUID] = {}
        with tenant_session(hotel_id, owner_engine, allow_owner=True) as s:
            s.add(
                Hotel(
                    id=hotel_id,
                    slug=slug,
                    name=f"Test {slug}",
                    timezone="Asia/Kolkata",
                    checkin_time=checkin,
                    checkout_time=checkout,
                    cancel_cutoff_h=cutoff_h,
                    max_advance_days=max_advance_days,
                )
            )
            s.flush()
            for name, (adults, children, price, numbers) in (types or DEFAULT_TYPES).items():
                rt = RoomType(
                    hotel_id=hotel_id,
                    name=name,
                    capacity_adults=adults,
                    capacity_children=children,
                    nightly_price=Decimal(price),
                )
                s.add(rt)
                s.flush()
                rt_ids[name] = rt.id
                for number in numbers:
                    room = Room(
                        hotel_id=hotel_id,
                        room_type_id=rt.id,
                        number=number,
                        status="out_of_service" if number in out_of_service else "ready",
                    )
                    s.add(room)
                    s.flush()
                    room_ids[number] = room.id
            extra_ids: dict[str, uuid.UUID] = {}
            for key, (name, price, unit, active) in (extras or {}).items():
                extra = Extra(
                    hotel_id=hotel_id,
                    key=key,
                    name=name,
                    price=Decimal(price),
                    unit=unit,
                    active=active,
                )
                s.add(extra)
                s.flush()
                extra_ids[key] = extra.id
        created.append(hotel_id)
        return HotelFixture(
            id=hotel_id, slug=slug, room_types=rt_ids, rooms=room_ids, extras=extra_ids
        )

    yield _make

    for hotel_id in created:
        with tenant_session(hotel_id, owner_engine, allow_owner=True) as s:
            s.execute(delete(Hotel).where(Hotel.id == hotel_id))


# --------------------------------------------------------------------------- Day 2: LLM / RAG


@pytest.fixture(scope="session", autouse=True)
def _tracing_off() -> Iterator[None]:
    """Tests never send traces to a real Langfuse, even if keys are in the environment."""
    from hotelflow.llm import tracing

    tracing.configure(enabled=False)
    yield
    tracing.configure(enabled=False)


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Langfuse on, exporting to memory: inspect what would be traced (SPEC §9.2)."""
    # The SDK reads this itself and would override tracing_enabled=True (CI sets it to false).
    monkeypatch.delenv("LANGFUSE_TRACING_ENABLED", raising=False)
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from hotelflow.llm import tracing

    exporter = InMemorySpanExporter()
    tracing.configure(span_exporter=exporter, enabled=True)
    yield exporter
    tracing.configure(enabled=False)


@pytest.fixture(scope="session")
def hash_embedder() -> Any:
    from tests.fakes import HashEmbedder

    return HashEmbedder()


@pytest.fixture(scope="session")
def e5_embedder() -> Any:
    """The real multilingual-e5-small (downloads ~470 MB once). Only for `-m llm` tests."""
    from hotelflow.rag.embed import default_embedder

    return default_embedder()


SEED_DIR = ROOT / "hotelflow" / "db" / "seed"
DEMO_PDF = {
    "sunrise": SEED_DIR / "sunrise-inn-policies.pdf",
    "lakeview": SEED_DIR / "lakeview-retreat-policies.pdf",
}


@pytest.fixture
def conversation(app_engine: Engine) -> Callable[[HotelFixture], uuid.UUID]:
    """Create a conversation row so tool calls can be logged against it (BR-43)."""
    from hotelflow.db.models import Conversation

    def _make(hotel: HotelFixture) -> uuid.UUID:
        with tenant_session(hotel.id, app_engine) as s:
            conv = Conversation(hotel_id=hotel.id, channel="chat")
            s.add(conv)
            s.flush()
            return conv.id

    return _make


# --------------------------------------------------------------------------- Day 4: guest graph


@dataclass
class Guest:
    """A guest chatting with one test hotel through the real session layer, LLM faked."""

    hotel: HotelFixture
    llm: Any
    deps: Any
    conversation_id: uuid.UUID | None = None
    last: Any = None

    def llm_requests(self, schema: str) -> list[str]:
        return list(self.llm.requests(schema))

    def say(self, text: str, client_message_id: str | None = None, **kw: Any) -> Any:
        from hotelflow.agents.session import handle_message

        self.last = handle_message(
            self.deps,
            text,
            conversation_id=self.conversation_id,
            client_message_id=client_message_id,
            **kw,
        )
        self.conversation_id = self.last.conversation_id
        return self.last


@pytest.fixture
def guest(
    app_engine: Engine, make_hotel: Callable[..., HotelFixture], monkeypatch
) -> Callable[..., Guest]:  # type: ignore[no-untyped-def]
    """``guest(hotel=None, now=NOW)``: a Guest on a fresh hotel with TEST_EXTRAS.

    Phrasing uses code-built texts (``RESERVATION_PHRASING=template``) unless a test turns it
    on, so scripts only need Classification / ExtractedDetails / ConfirmReply items.
    """
    from hotelflow.agents.state import GuestDeps
    from hotelflow.llm.gateway import LLMGateway
    from tests.fakes import HashEmbedder, WorkflowLLM

    monkeypatch.setenv("RESERVATION_PHRASING", "template")

    def _make(hotel: HotelFixture | None = None, now: datetime = NOW) -> Guest:
        h = hotel or make_hotel(extras=TEST_EXTRAS)
        llm = WorkflowLLM()
        deps = GuestDeps(
            ctx=h.ctx(),
            gateway=LLMGateway(provider="groq", model="fake", client=llm, max_retries=0),
            engine=app_engine,
            now=now,
            embedder=HashEmbedder(),
        )
        return Guest(hotel=h, llm=llm, deps=deps)

    return _make


# --------------------------------------------------------------------------- Day 5: API

API_SECRET = "test-secret-0123456789-0123456789-0123456789"  # noqa: S105 (test only)
PASSWORD = "correct horse battery"  # noqa: S105 (test only)


@pytest.fixture
def api_settings() -> Any:
    from hotelflow.api.settings import ApiSettings

    return ApiSettings(jwt_secret=API_SECRET, rate_limit_per_min=0, auth_rate_limit_per_min=0)


@pytest.fixture
def api(app_engine: Engine, owner_engine: Engine, api_settings: Any) -> Iterator[Any]:
    """A TestClient on the real app, app-role engine, fixed JWT secret, no rate limits.

    Hotels made through ``POST /api/signup`` are deleted afterwards (``api.signed_up``).
    """
    from fastapi.testclient import TestClient

    from hotelflow.api.deps import get_engine
    from hotelflow.api.main import create_app
    from hotelflow.api.ratelimit import limiter
    from hotelflow.api.settings import get_settings

    app = create_app()
    app.dependency_overrides[get_engine] = lambda: app_engine
    app.dependency_overrides[get_settings] = lambda: api_settings
    limiter.reset()
    client = TestClient(app)
    client.app_ref = app  # type: ignore[attr-defined]
    client.signed_up = []  # type: ignore[attr-defined]
    yield client
    limiter.reset()
    for hotel_id in client.signed_up:  # type: ignore[attr-defined]
        with tenant_session(hotel_id, owner_engine, allow_owner=True) as s:
            s.execute(delete(Hotel).where(Hotel.id == hotel_id))


@pytest.fixture
def staff_user(owner_engine: Engine) -> Callable[..., str]:
    """``staff_user(hotel, role="manager") -> email``: a user with PASSWORD (deleted with the
    hotel)."""
    from hotelflow.api.security import hash_password
    from hotelflow.db.models import User

    def _make(hotel: HotelFixture, role: str = "manager") -> str:
        email = f"{role}-{uuid.uuid4().hex[:10]}@example.test"
        with tenant_session(hotel.id, owner_engine, allow_owner=True) as s:
            s.add(
                User(
                    hotel_id=hotel.id, email=email, password_hash=hash_password(PASSWORD), role=role
                )
            )
        return email

    return _make


@pytest.fixture
def staff_headers(api_settings: Any) -> Callable[..., dict[str, str]]:
    """``staff_headers(hotel, role="manager")``: an Authorization header with a fresh JWT."""
    from hotelflow.api.security import StaffClaims, create_token

    def _make(hotel: HotelFixture, role: str = "manager") -> dict[str, str]:
        claims = StaffClaims(uuid.uuid4(), hotel.id, hotel.slug, role, f"{role}@example.test")  # type: ignore[arg-type]
        return {"Authorization": f"Bearer {create_token(claims, api_settings)}"}

    return _make
