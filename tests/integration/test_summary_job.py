"""BR-42, BR-43, AC-07: the idle-conversation job ends chats after 30 minutes and every ended
conversation gets one summary whose outcome matches the tool-call log.

The guest chats through the real session layer with a scripted LLM (tests/conftest.py); the
job runs once with a clock moved past the idle limit, as the scheduler would.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import Engine, select

from hotelflow.agents import summary as sm
from hotelflow.agents.session import end_conversation
from hotelflow.db.models import Conversation, ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.jobs import conversations as job
from hotelflow.llm.gateway import LLMError, LLMGateway
from tests.conftest import NOW
from tests.fakes import WorkflowLLM
from tests.integration.test_reservation_flows import _book_turn

LATER = NOW + timedelta(minutes=31)


def _hello(g: Any, text: str = "Hi there!") -> Any:
    """A smalltalk turn: no tool, no write (outcome ``info``)."""
    g.llm.push(
        "Plan", {"tasks": [{"id": "t1", "agent": "smalltalk", "goal": "Greet"}], "language": "en"}
    )
    g.llm.push("Reply", {"message": "Hello! How can I help with your stay?"})
    return g.say(text)


def _gateway(*items: Any) -> tuple[LLMGateway, WorkflowLLM]:
    llm = WorkflowLLM()
    llm.push("SummaryText", *items)
    return LLMGateway(provider="groq", model="fake", client=llm, max_retries=0), llm


def _conv(engine: Engine, hotel: Any, conv_id: uuid.UUID) -> Conversation:
    with tenant_session(hotel.id, engine) as s:
        conv = s.get(Conversation, conv_id)
        assert conv is not None
        s.expunge(conv)
        return conv


def _logged(engine: Engine, hotel: Any, conv_id: uuid.UUID) -> list[sm.LoggedCall]:
    with tenant_session(hotel.id, engine) as s:
        rows = s.scalars(
            select(ToolCall).where(
                ToolCall.hotel_id == hotel.id, ToolCall.conversation_id == conv_id
            )
        ).all()
        return [sm.LoggedCall(r.tool, r.ok, r.args_json, r.result_json) for r in rows]


def test_ac07_idle_booking_chat_is_ended_and_summarised_from_the_log(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _book_turn(g)
    g.say("yes")
    gateway, llm = _gateway(
        {"wanted": "A Deluxe room this weekend with breakfast.", "open_items": "none"}
    )

    early = job.run_once(
        engine=app_engine, gateway=gateway, now=NOW + timedelta(minutes=29), hotels=[g.hotel.id]
    )
    assert g.conversation_id not in early.ended  # not idle for 30 minutes yet
    report = job.run_once(engine=app_engine, gateway=gateway, now=LATER, hotels=[g.hotel.id])
    assert g.conversation_id in report.ended and g.conversation_id in report.summarised

    conv = _conv(app_engine, g.hotel, g.conversation_id)
    assert conv.status == "ended" and conv.ended_at == LATER
    assert (
        conv.outcome
        == "booked"
        == sm.outcome_from_log(_logged(app_engine, g.hotel, g.conversation_id))
    )
    lines = (conv.summary or "").splitlines()
    assert lines[0] == "Guest wanted: A Deluxe room this weekend with breakfast."
    assert lines[1] == "Outcome: booked"
    assert lines[2].startswith("Actions: Booked HF-") and "Deluxe" in lines[2]
    # The model saw the transcript (phones masked), never the hotel id (SEC-02, SEC-08).
    [prompt] = llm.requests("SummaryText")
    assert "98765 43210" not in prompt and str(g.hotel.id) not in prompt
    assert "Book a Deluxe this weekend" in prompt


def test_br42_summary_is_written_once(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _hello(g, "Hi there!")
    gateway, llm = _gateway(
        {"wanted": "Said hello.", "open_items": "none"},
        {"wanted": "Something else.", "open_items": "none"},
    )
    job.run_once(engine=app_engine, gateway=gateway, now=LATER, hotels=[g.hotel.id])
    again = job.run_once(
        engine=app_engine, gateway=gateway, now=LATER + timedelta(minutes=5), hotels=[g.hotel.id]
    )
    assert g.conversation_id not in again.summarised
    conv = _conv(app_engine, g.hotel, g.conversation_id)
    assert conv.outcome == "info" and conv.summary.startswith("Guest wanted: Said hello.")  # type: ignore[union-attr]
    assert len(llm.requests("SummaryText")) == 1
    assert (
        sm.summarize_conversation(g.hotel.id, g.conversation_id, engine=app_engine, gateway=gateway)
        == conv.summary
    )


def test_br42_chat_closed_by_the_guest_is_summarised(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _hello(g, "Hi there!")
    assert end_conversation(
        g.hotel.id, g.conversation_id, now=NOW + timedelta(minutes=2), engine=app_engine
    )
    gateway, _ = _gateway({"wanted": "Said hello.", "open_items": "none"})
    report = job.run_once(
        engine=app_engine, gateway=gateway, now=NOW + timedelta(minutes=3), hotels=[g.hotel.id]
    )
    assert g.conversation_id in report.summarised and g.conversation_id not in report.ended


def test_ac07_hand_off_outcome_and_open_alert(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.say("I want to speak to a human")
    gateway, _ = _gateway({"wanted": "To speak to a person.", "open_items": "none"})
    job.run_once(engine=app_engine, gateway=gateway, now=LATER, hotels=[g.hotel.id])
    conv = _conv(app_engine, g.hotel, g.conversation_id)
    assert conv.outcome == "handed_off"
    assert "Handed off to the manager (asked_for_human)" in (conv.summary or "")
    assert "Manager to follow up: open alert (asked_for_human)" in (conv.summary or "")


def test_br43_model_claim_without_a_write_falls_back_to_code_text(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _hello(g, "Hi there!")
    gateway, _ = _gateway({"wanted": "A Suite, which has been booked.", "open_items": "none"})
    job.run_once(engine=app_engine, gateway=gateway, now=LATER, hotels=[g.hotel.id])
    conv = _conv(app_engine, g.hotel, g.conversation_id)
    assert conv.outcome == "info"
    assert conv.summary.splitlines()[0] == 'Guest wanted: (first message) "Hi there!"'  # type: ignore[union-attr]


def test_br42_model_error_still_writes_a_code_summary(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _book_turn(g)
    g.say("yes")
    gateway, _ = _gateway(LLMError("down"))
    report = job.run_once(engine=app_engine, gateway=gateway, now=LATER, hotels=[g.hotel.id])
    assert g.conversation_id in report.summarised
    conv = _conv(app_engine, g.hotel, g.conversation_id)
    assert conv.outcome == "booked" and "Actions: Booked HF-" in (conv.summary or "")
    assert "98765 43210" not in (conv.summary or "")  # SEC-08: first message is masked


def test_br42_unanswered_read_back_is_an_open_item(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _book_turn(g)  # read-back sent, the guest never said yes
    gateway, _ = _gateway({"wanted": "A Deluxe room this weekend.", "open_items": "none"})
    job.run_once(engine=app_engine, gateway=gateway, now=LATER, hotels=[g.hotel.id])
    conv = _conv(app_engine, g.hotel, g.conversation_id)
    assert conv.outcome == "info"
    assert "Not confirmed by the guest: a booking read-back" in (conv.summary or "")


def test_job_skips_when_another_run_holds_the_lock(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    _hello(g, "Hi there!")
    gateway, _ = _gateway({"wanted": "Said hello.", "open_items": "none"})
    with job.run_lock(app_engine) as got:
        assert got
        report = job.run_once(engine=app_engine, gateway=gateway, now=LATER, hotels=[g.hotel.id])
    assert report.skipped and not report.ended


def test_job_lists_every_hotel_through_the_id_lookup(make_hotel, app_engine) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    ids = job.hotel_ids(app_engine)
    assert {a.id, b.id} <= set(ids)
