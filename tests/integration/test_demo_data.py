"""Production-safe demo data commands (owner, 22 Dec): ``clean-demo-activity`` and
``remove-demo-hotels`` (hotelflow/db/seed/demo_data.py).

The two demo hotels are stood in for by scratch copies of Sunrise Inn (same room types, rooms
and extras), because the shared test database's real demo hotels are used by other tests. A
third scratch hotel plays a hotel that signed up: it must come through both commands with
every row and every photo it had.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from azure.core.exceptions import ResourceNotFoundError
from sqlalchemy import Engine, func, select, text, update

from hotelflow.api import media
from hotelflow.db.models import (
    Alert,
    AuditLog,
    Booking,
    Conversation,
    Extra,
    Hotel,
    Message,
    Room,
    RoomType,
    ToolCall,
    User,
)
from hotelflow.db.scratch import create_scratch_hotel, demo_spec, drop_scratch_hotel
from hotelflow.db.seed import HOTELS, demo_data, demo_hotel_id
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking_rules as rules

NOW = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)


class FakeContainer:
    """The three Blob calls the app makes."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def upload_blob(self, name: str, data: bytes, **_: Any) -> None:
        self.blobs[name] = data

    def download_blob(self, name: str) -> Any:
        raise NotImplementedError

    def delete_blob(self, name: str) -> None:
        if name not in self.blobs:
            raise ResourceNotFoundError("missing")
        del self.blobs[name]


@pytest.fixture
def blobs(monkeypatch: pytest.MonkeyPatch) -> FakeContainer:
    container = FakeContainer()
    monkeypatch.setenv("MEDIA_STORAGE", "azure_blob")
    monkeypatch.setattr(media, "blob_photos", lambda: media.BlobPhotos(container))
    return container


@pytest.fixture
def hotels(owner_engine: Engine) -> Iterator[tuple[list[demo_data.Target], uuid.UUID]]:
    """(two stand-in demo targets, the signed-up hotel's id)."""
    ids = [create_scratch_hotel(owner_engine) for _ in range(3)]
    targets = []
    for hotel_id in ids[:2]:
        with tenant_session(hotel_id, owner_engine, allow_owner=True) as s:
            slug = s.get_one(Hotel, hotel_id).slug
        targets.append(demo_data.Target(hotel_id, slug, demo_spec()))
    yield targets, ids[2]
    for hotel_id in ids:
        drop_scratch_hotel(owner_engine, hotel_id)


def _photo(n: int) -> str:
    return f"/media/rooms/{uuid.UUID(int=n).hex}.webp"


def add_activity(engine: Engine, hotel_id: uuid.UUID, photo_seed: int) -> str:
    """One of everything a visitor leaves behind, plus a current and a replaced photo.
    Returns the conversation id (= checkpoint thread id)."""
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        conv = Conversation(hotel_id=hotel_id, guest_phone="+919800000000")
        s.add(conv)
        s.flush()
        s.add(Message(hotel_id=hotel_id, conversation_id=conv.id, role="user", content="hi"))
        s.add(ToolCall(hotel_id=hotel_id, conversation_id=conv.id, tool="search_rooms", ok=True))
        s.add(Alert(hotel_id=hotel_id, conversation_id=conv.id, reason="guest_request"))
        room = s.scalars(select(Room).where(Room.hotel_id == hotel_id).limit(1)).one()
        start = NOW + timedelta(days=40)
        s.add(
            Booking(
                hotel_id=hotel_id,
                reference=rules.new_reference(),
                room_id=room.id,
                guest_name="Visitor",
                phone="+919800000000",
                start_at=start,
                end_at=start + timedelta(days=1),
                adults=1,
                price_total=Decimal("3500.00"),
                conversation_id=conv.id,
            )
        )
        s.execute(
            text(
                "INSERT INTO checkpoints (thread_id, checkpoint_id, checkpoint) "
                "VALUES (:t, 'c1', '{}'::jsonb)"
            ),
            {"t": str(conv.id)},
        )
        current, replaced = _photo(photo_seed), _photo(photo_seed + 1)
        s.execute(
            update(RoomType)
            .where(RoomType.hotel_id == hotel_id, RoomType.name == "Deluxe")
            .values(image_url=current)
        )
        for url in (replaced, current):
            s.add(
                AuditLog(
                    hotel_id=hotel_id,
                    actor="manager",
                    action="set_room_type_image",
                    entity="room_type",
                    detail_json={"image_url": url},
                )
            )
        s.add(
            User(
                hotel_id=hotel_id,
                email=f"manager@{hotel_id.hex}.test",
                password_hash="x",  # noqa: S106 - not a real hash
                role="manager",
            )
        )
        return str(conv.id)


def snapshot(engine: Engine, hotel_id: uuid.UUID, thread: str) -> dict[str, Any]:
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        out: dict[str, Any] = {
            model.__tablename__: s.scalar(
                select(func.count()).select_from(model).where(model.hotel_id == hotel_id)
            )
            for model in (
                Booking,
                Conversation,
                Message,
                ToolCall,
                Alert,
                AuditLog,
                Room,
                RoomType,
                Extra,
                User,
            )
        }
        out["hotel"] = s.get(Hotel, hotel_id) is not None
    with engine.connect() as c:  # owner (superuser in CI) sees past the checkpoint RLS
        out["checkpoints"] = c.execute(
            text("SELECT count(*) FROM checkpoints WHERE thread_id = :t"), {"t": thread}
        ).scalar_one()
    return out


def test_targets_are_exactly_the_two_demo_hotels() -> None:
    targets = demo_data.demo_targets()
    assert [(t.id, t.slug) for t in targets] == [
        (demo_hotel_id("sunrise-inn"), "sunrise-inn"),
        (demo_hotel_id("lakeview-retreat"), "lakeview-retreat"),
    ]
    assert [t.spec for t in targets] == list(HOTELS)


def test_clean_empties_activity_reseeds_and_spares_the_signed_up_hotel(
    owner_engine: Engine, hotels: tuple[list[demo_data.Target], uuid.UUID], blobs: FakeContainer
) -> None:
    targets, other = hotels
    threads = {t.id: add_activity(owner_engine, t.id, 10 + i * 2) for i, t in enumerate(targets)}
    other_thread = add_activity(owner_engine, other, 90)
    blobs.blobs = {f"rooms/{_photo(n).rsplit('/', 1)[1]}": b"x" for n in (10, 11, 12, 13, 90, 91)}
    before = {t.id: snapshot(owner_engine, t.id, threads[t.id]) for t in targets}
    other_before = snapshot(owner_engine, other, other_thread)

    report = demo_data.clean_demo_activity(owner_engine, targets, now=NOW)

    for t in targets:
        after = snapshot(owner_engine, t.id, threads[t.id])
        assert after["conversations"] == after["messages"] == after["tool_calls"] == 0
        assert after["alerts"] == 0 and after["checkpoints"] == 0
        # Bookings are the freshly seeded ones only: the visitor's booking is gone.
        assert after["bookings"] == report[t.slug]["seeded bookings"] > 0
        with tenant_session(t.id, owner_engine, allow_owner=True) as s:
            assert (
                s.scalar(
                    select(Booking.id).where(
                        Booking.hotel_id == t.id, Booking.guest_name == "Visitor"
                    )
                )
                is None
            )
        # The hotel's setup stays.
        for kept in ("hotel", "rooms", "room_types", "extras", "users", "audit_log"):
            assert after[kept] == before[t.id][kept], kept
    assert snapshot(owner_engine, other, other_thread) == other_before
    assert len(blobs.blobs) == 6  # clean never deletes photos


def test_clean_reseeds_the_same_pattern_as_the_seed(
    owner_engine: Engine, hotels: tuple[list[demo_data.Target], uuid.UUID]
) -> None:
    targets, _ = hotels
    demo_data.clean_demo_activity(owner_engine, targets[:1], now=NOW)
    first = _bookings(owner_engine, targets[0].id)
    demo_data.clean_demo_activity(owner_engine, targets[:1], now=NOW)
    assert _bookings(owner_engine, targets[0].id) == first  # same days, rooms, statuses


def _bookings(engine: Engine, hotel_id: uuid.UUID) -> list[tuple[Any, ...]]:
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        return [
            tuple(r)
            for r in s.execute(
                select(Room.number, Booking.start_at, Booking.end_at, Booking.status)
                .join(Room, Room.id == Booking.room_id)
                .where(Booking.hotel_id == hotel_id)
                .order_by(Room.number, Booking.start_at)
            )
        ]


def test_remove_deletes_hotels_and_their_photos_only(
    owner_engine: Engine, hotels: tuple[list[demo_data.Target], uuid.UUID], blobs: FakeContainer
) -> None:
    targets, other = hotels
    threads = {t.id: add_activity(owner_engine, t.id, 10 + i * 2) for i, t in enumerate(targets)}
    other_thread = add_activity(owner_engine, other, 90)
    names = {n: f"rooms/{_photo(n).rsplit('/', 1)[1]}" for n in (10, 11, 12, 13, 90, 91)}
    blobs.blobs = {name: b"x" for name in names.values()}
    other_before = snapshot(owner_engine, other, other_thread)

    report = demo_data.remove_demo_hotels(owner_engine, targets)

    assert report == {targets[0].slug: 2, targets[1].slug: 2}  # current + replaced photo
    for t in targets:
        after = snapshot(owner_engine, t.id, threads[t.id])
        assert not after["hotel"] and after["checkpoints"] == 0
        assert after["bookings"] == after["users"] == after["rooms"] == 0
    assert set(blobs.blobs) == {names[90], names[91]}
    assert snapshot(owner_engine, other, other_thread) == other_before
    # Running it again is a no-op.
    assert demo_data.remove_demo_hotels(owner_engine, targets) == {}


def test_remove_deletes_local_photos_but_not_web_app_ones(
    owner_engine: Engine,
    hotels: tuple[list[demo_data.Target], uuid.UUID],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    targets, _ = hotels
    monkeypatch.setenv("MEDIA_STORAGE", "local")
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    (tmp_path / "rooms").mkdir()
    ours = tmp_path / "rooms" / _photo(10).rsplit("/", 1)[1]
    ours.write_bytes(b"x")
    with tenant_session(targets[0].id, owner_engine, allow_owner=True) as s:
        s.execute(
            update(RoomType)
            .where(RoomType.hotel_id == targets[0].id, RoomType.name == "Deluxe")
            .values(image_url=_photo(10))
        )
        s.execute(
            update(RoomType)
            .where(RoomType.hotel_id == targets[0].id, RoomType.name == "Suite")
            .values(image_url="/rooms/sunrise-suite.jpg")  # ships with the web app
        )
    assert demo_data.remove_demo_hotels(owner_engine, targets[:1]) == {targets[0].slug: 1}
    assert not ours.exists()


def test_a_hotel_that_only_shares_the_id_is_skipped(
    owner_engine: Engine, hotels: tuple[list[demo_data.Target], uuid.UUID]
) -> None:
    targets, other = hotels
    wrong = demo_data.Target(other, "sunrise-inn", demo_spec())  # slug doesn't match the row
    assert demo_data.remove_demo_hotels(owner_engine, [wrong]) == {}
    assert demo_data.clean_demo_activity(owner_engine, [wrong], now=NOW) == {}
    with tenant_session(other, owner_engine, allow_owner=True) as s:
        assert s.get(Hotel, other) is not None


@pytest.mark.parametrize(
    "argv",
    [
        ["clean-demo-activity"],
        ["clean-demo-activity", "--confirm", "clean demo"],
        ["remove-demo-hotels", "--confirm", "CLEAN DEMO"],
    ],
)
def test_commands_need_the_exact_confirmation(
    argv: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: Any, **__: Any) -> None:
        raise AssertionError("must not run")

    monkeypatch.setattr(demo_data, "clean_demo_activity", boom)
    monkeypatch.setattr(demo_data, "remove_demo_hotels", boom)
    assert demo_data.main(argv) == 2


def test_seed_skips_demo_hotels_when_switched_off(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hotelflow.db import seed as seed_module

    monkeypatch.setenv("SEED_DEMO_HOTELS", "false")
    monkeypatch.setattr(seed_module, "seed_hotel", lambda *_, **__: pytest.fail("seeded"))
    seed_module.seed()
    assert "not seeded" in capsys.readouterr().out
    monkeypatch.setenv("SEED_DEMO_HOTELS", "maybe")
    with pytest.raises(ValueError, match="SEED_DEMO_HOTELS"):
        seed_module.seed_demo_hotels()


def test_action_can_come_from_the_job_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    monkeypatch.setattr(demo_data, "clean_demo_activity", lambda: ran.append("clean"))
    monkeypatch.setattr(demo_data, "remove_demo_hotels", lambda: ran.append("remove"))
    monkeypatch.setenv("DEMO_DATA_ACTION", "remove-demo-hotels")
    monkeypatch.setenv("DEMO_DATA_CONFIRM", "REMOVE DEMO")
    assert demo_data.main([]) == 0 and ran == ["remove"]
    monkeypatch.setenv("DEMO_DATA_CONFIRM", "CLEAN DEMO")
    assert demo_data.main([]) == 2 and ran == ["remove"]
    monkeypatch.delenv("DEMO_DATA_ACTION")
    with pytest.raises(SystemExit):  # nothing set: argparse prints usage, nothing runs
        demo_data.main([])
    assert ran == ["remove"]


def test_demo_pdfs_are_not_ingested_when_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from hotelflow.rag import ingest

    monkeypatch.setenv("SEED_DEMO_HOTELS", "false")
    monkeypatch.setattr(ingest, "default_embedder", lambda: pytest.fail("model loaded"))
    monkeypatch.setattr(ingest, "ingest_pdf", lambda *_, **__: pytest.fail("ingested"))
    ingest.ingest_demo_pdfs()
