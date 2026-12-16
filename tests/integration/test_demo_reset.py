"""Day 6 QA (owner, 16 Dec): `scripts/demo.sh reset` and the demo pre-flight check
(hotelflow/db/seed/demo.py)."""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import Engine, select, text

from hotelflow.db.models import Conversation, Hotel
from hotelflow.db.scratch import create_scratch_hotel, drop_scratch_hotel
from hotelflow.db.seed import demo, demo_hotel_id
from hotelflow.db.session import tenant_session


def test_needs_match_the_demo_script_on_demo_day() -> None:
    # docs/demo-script.md: "this weekend" on Thu 17 Dec = Fri 18 to Sun 20 Dec; steps 2 and 3
    # book three Deluxe rooms; step 5 books a Deluxe 29 Dec to 1 Jan.
    needs = demo.needs(date(2026, 12, 17))
    assert [(n.slug, n.room_type, n.check_in, n.check_out, n.rooms) for n in needs] == [
        ("sunrise-inn", "Deluxe", date(2026, 12, 18), date(2026, 12, 20), 3),
        ("sunrise-inn", "Deluxe", date(2026, 12, 29), date(2027, 1, 1), 1),
    ]
    # After 29 Dec the fixed step-5 dates are in the past and no longer checked.
    assert len(demo.needs(date(2026, 12, 30))) == 1


def test_reset_deletes_test_hotels_and_their_checkpoints(
    owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    hotel_id = create_scratch_hotel(owner_engine)
    with tenant_session(hotel_id, owner_engine, allow_owner=True) as s:
        conv = Conversation(hotel_id=hotel_id)
        s.add(conv)
        s.flush()
        thread = str(conv.id)
        s.execute(
            text(
                "INSERT INTO checkpoints (thread_id, checkpoint_id, checkpoint) "
                "VALUES (:t, 'c1', '{}'::jsonb)"
            ),
            {"t": thread},
        )
    # Only this test's hotel: the shared test database may hold other tests' hotels, and the
    # demo hotels are re-seeded in CI's own step.
    monkeypatch.setattr(demo, "_all_hotel_ids", lambda: [hotel_id])
    monkeypatch.setattr(demo, "seed", lambda **_: None)
    monkeypatch.setattr(demo, "make_room", lambda *_, **__: 0)
    try:
        demo.reset(owner_engine)
        with tenant_session(hotel_id, owner_engine, allow_owner=True) as s:
            assert s.get(Hotel, hotel_id) is None
        with owner_engine.connect() as c:  # owner + superuser in CI: sees past RLS
            left = c.execute(
                text("SELECT count(*) FROM checkpoints WHERE thread_id = :t"), {"t": thread}
            ).scalar_one()
        assert left == 0
    finally:
        drop_scratch_hotel(owner_engine, hotel_id)


def test_make_room_leaves_the_demo_bookable(owner_engine: Engine) -> None:
    sunrise = demo_hotel_id("sunrise-inn")
    with tenant_session(sunrise, owner_engine, allow_owner=True) as s:
        if s.scalar(select(Hotel.id).where(Hotel.id == sunrise)) is None:
            pytest.skip("demo hotels not seeded (CI seeds them before the tests)")
    demo.make_room(owner_engine)
    assert demo.check(owner_engine) == []


def test_check_names_what_is_blocked(
    owner_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    sunrise = demo_hotel_id("sunrise-inn")
    with tenant_session(sunrise, owner_engine, allow_owner=True) as s:
        if s.scalar(select(Hotel.id).where(Hotel.id == sunrise)) is None:
            pytest.skip("demo hotels not seeded")
    impossible = demo.Need(
        "sunrise-inn", "Deluxe", date(2026, 12, 18), date(2026, 12, 20), 99, "test"
    )
    original = demo.needs
    try:
        demo.needs = lambda today: [impossible]  # type: ignore[assignment]
        problems = demo.check(owner_engine)
    finally:
        demo.needs = original  # type: ignore[assignment]
    assert len(problems) == 1 and "need 99" in problems[0]
    assert "BLOCKED" in capsys.readouterr().out


def test_unknown_command_prints_usage() -> None:
    assert demo.main([]) == 2
    assert uuid.UUID(str(demo_hotel_id("sunrise-inn")))
