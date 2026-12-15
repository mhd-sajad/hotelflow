"""AC-15 / SPEC §5.8: a repeated "yes" or a repeated client_message_id creates one booking."""

from __future__ import annotations

import threading
from typing import Any

from sqlalchemy import func, select

from hotelflow.db.models import Booking, Message
from hotelflow.db.session import tenant_session
from tests.integration.test_reservation_flows import _book_turn, _bookings


def test_ac15_yes_twice_creates_one_booking(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _book_turn(g)
    first = g.say("yes")
    g.llm.push("Classification", {"task": "none", "language": "en"})
    second = g.say("yes")  # no pending action any more: a new turn, nothing to confirm
    assert first.reply.startswith("Your booking is confirmed")
    assert "confirm_gate" not in second.path and "execute" not in second.path
    assert len(_bookings(app_engine, g.hotel)) == 1


def test_ac15_same_client_message_id_is_processed_once(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _book_turn(g)
    first = g.say("yes", client_message_id="msg-42")
    again = g.say("yes", client_message_id="msg-42")  # double click / network retry
    assert again.duplicate and again.reply == first.reply and again.path == []
    assert len(_bookings(app_engine, g.hotel)) == 1
    with tenant_session(g.hotel.id, app_engine) as s:
        n = s.scalar(
            select(func.count()).select_from(Message).where(Message.client_message_id == "msg-42")
        )
    assert n == 1


def test_ac15_concurrent_duplicate_messages_wait_for_the_lock(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    """Two copies of the same "yes" at once: the second waits for the conversation lock, then
    finds the stored reply. Exactly one booking."""
    g = guest()
    _book_turn(g)
    results: list[Any] = []

    def send() -> None:
        from hotelflow.agents.session import handle_message

        results.append(
            handle_message(
                g.deps, "yes", conversation_id=g.conversation_id, client_message_id="dup"
            )
        )

    threads = [threading.Thread(target=send) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r.duplicate for r in results) == [False, True]
    assert results[0].reply == results[1].reply
    assert len(_bookings(app_engine, g.hotel)) == 1


def test_ac15_execute_replayed_with_the_same_key_returns_the_first_booking(
    guest, app_engine
) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    from hotelflow.tools import contracts

    g = guest()
    pending = _book_turn(g).state["pending_action"]
    g.say("yes")
    again = contracts.invoke(
        "create_booking",
        g.hotel.ctx(conversation_id=g.conversation_id),
        pending["args"],
        idempotency_key=pending["idempotency_key"],
        expires_at=datetime.fromisoformat(pending["expires_at"]),
        engine=app_engine,
    )
    [b] = _bookings(app_engine, g.hotel)
    assert again.reference == b.reference
    with tenant_session(g.hotel.id, app_engine) as s:
        assert s.scalar(select(func.count()).select_from(Booking)) == 1
