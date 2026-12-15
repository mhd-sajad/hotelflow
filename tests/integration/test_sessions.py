"""Sessions (SPEC §5.7): checkpointer, thread = conversation, lock, 30-minute end, linking."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, text

from hotelflow.agents.session import (
    PLEASE_WAIT,
    conversation_connection,
    end_conversation,
    end_idle_conversations,
)
from hotelflow.db.models import Conversation, Message
from hotelflow.db.session import tenant_session
from tests.conftest import NOW
from tests.integration.test_reservation_flows import _book_turn


def test_s57_state_lives_in_the_postgres_checkpointer(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    t1 = _book_turn(g)
    with tenant_session(g.hotel.id, app_engine) as s:
        threads = s.scalars(text("SELECT DISTINCT thread_id FROM checkpoints")).all()
        stored = s.scalars(
            select(Message.role).where(Message.conversation_id == t1.conversation_id)
        ).all()
    assert str(t1.conversation_id) in threads  # thread_id = conversation id
    assert sorted(stored) == ["assistant", "user"]
    # A fresh process (new graph, new connection) resumes the same paused conversation.
    t2 = g.say("yes")
    assert t2.path[0] == "confirm_gate" and t2.conversation_id == t1.conversation_id


def test_s57_idle_conversation_ends_and_the_next_message_starts_a_linked_one(
    guest, app_engine
) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Classification", {"task": "none", "language": "en"})
    first = g.say("hello")
    g.deps.now = NOW + timedelta(minutes=31)
    g.llm.push("Classification", {"task": "none", "language": "en"})
    second = g.say("hello again")
    assert second.conversation_id != first.conversation_id
    assert second.previous_conversation_id == first.conversation_id
    with tenant_session(g.hotel.id, app_engine) as s:
        old = s.get(Conversation, first.conversation_id)
        new = s.get(Conversation, second.conversation_id)
        assert old is not None and old.status == "ended" and old.ended_at is not None
        assert new is not None and new.previous_conversation_id == old.id
    # The new conversation has its own, empty thread: no old messages in its state.
    assert [m["content"] for m in second.state["messages"] if m["role"] == "user"] == [
        "hello again"
    ]


def test_s57_closed_conversation_also_starts_a_linked_one(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push(
        "Classification", {"task": "none", "language": "en"}, {"task": "none", "language": "en"}
    )
    first = g.say("hi")
    assert end_conversation(g.hotel.id, first.conversation_id, now=NOW, engine=app_engine)
    assert not end_conversation(g.hotel.id, first.conversation_id, now=NOW, engine=app_engine)
    second = g.say("hi again")
    assert second.previous_conversation_id == first.conversation_id


def test_s57_end_idle_conversations(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Classification", {"task": "none", "language": "en"})
    first = g.say("hi")
    assert (
        end_idle_conversations(g.hotel.id, now=NOW + timedelta(minutes=29), engine=app_engine) == []
    )
    assert end_idle_conversations(
        g.hotel.id, now=NOW + timedelta(minutes=30), engine=app_engine
    ) == [first.conversation_id]


def test_s57_one_message_at_a_time_per_conversation(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Classification", {"task": "none", "language": "en"})
    first = g.say("hi")
    with conversation_connection(g.hotel.id, first.conversation_id, app_engine):
        busy = g.say("are you there?", wait_seconds=0.3)  # someone else holds the lock
    assert busy.reply == PLEASE_WAIT and busy.path == []
    g.llm.push("Classification", {"task": "none", "language": "en"})
    assert g.say("now?").reply != PLEASE_WAIT


def test_s57_unknown_conversation_id_starts_a_new_one(guest) -> None:  # type: ignore[no-untyped-def]
    import uuid

    g = guest()
    g.conversation_id = uuid.uuid4()
    g.llm.push("Classification", {"task": "none", "language": "en"})
    t = g.say("hi")
    assert t.conversation_id != g.deps.ctx.conversation_id and t.previous_conversation_id is None


def test_budget_carries_over_between_turns(guest) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    t1 = _book_turn(g)
    assert t1.state["llm_calls"] == 3  # coordinator, classify, extract
    g.llm.push("ConfirmReply", {"decision": "unclear"})
    t2 = g.say("maybe, let me think")
    assert t2.state["llm_calls"] == 4
