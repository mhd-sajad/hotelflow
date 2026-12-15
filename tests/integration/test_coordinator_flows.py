"""Coordinator, execute_plan and responder through the guest graph and session layer, with a
scripted LLM (SPEC §5.2, §5.3, AC-14, AC-18).

Each test scripts the coordinator's plan, checks the path the turn took, the one combined reply
and the database. The clock is fixed at Mon 4 Jan 2027 10:00 hotel time (tests/conftest.py).
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Engine, select

from hotelflow.agents.handoff import APOLOGY
from hotelflow.agents.responder import DEFERRED_TEXT, GREETING, PENDING_REMINDER
from hotelflow.db.models import Alert, Booking
from hotelflow.db.session import tenant_session
from tests.fakes import completion, tool_call
from tests.integration.test_reservation_flows import BOOK_ALL, END, GUARD, START

BREAKFAST_ANSWER = "Yes, breakfast is available: ₹450.00 per guest per night."
NO_BREAKFAST = "Sorry, breakfast is not offered at this hotel."
READ_BACK = ["check_missing", "check_and_quote", "propose", *END, "confirm_gate"]


def _plan(*tasks: dict[str, Any], language: str = "en") -> dict[str, Any]:
    return {"tasks": list(tasks), "language": language}


def _task(tid: str, agent: str, goal: str, **kw: Any) -> dict[str, Any]:
    return {"id": tid, "agent": agent, "goal": goal, **kw}


def _concierge_answers(g: Any, answer: str) -> None:
    """The concierge calls get_extras once, then answers."""
    g.llm.push("chat", completion(None, [tool_call("get_extras", {})]), completion(answer))


def _joined_reply(kwargs: dict[str, Any]) -> dict[str, str]:
    """A responder reply that keeps every result: a lead sentence + each result."""
    prompt = kwargs["messages"][-1]["content"]
    rows = json.loads(prompt.split("Task results (in order):\n", 1)[1])
    parts = [r.get("result") or f"(skipped: {r.get('reason')})" for r in rows]
    return {"message": "Here you go.\n\n" + "\n\n".join(parts)}


def _bookings(engine: Engine, hotel: Any) -> list[Booking]:
    with tenant_session(hotel.id, engine) as s:
        return list(s.scalars(select(Booking).where(Booking.hotel_id == hotel.id)))


def _alerts(engine: Engine, hotel: Any) -> list[Alert]:
    with tenant_session(hotel.id, engine) as s:
        return list(s.scalars(select(Alert).where(Alert.hotel_id == hotel.id)))


MULTI = "Is breakfast available? If yes, book me a Deluxe this weekend for 2 with breakfast."
CONDITIONAL_PLAN = _plan(
    _task("t1", "concierge", "Is breakfast available, and what does it cost?"),
    _task(
        "t2",
        "reservation",
        "Book a Deluxe room this weekend for 2 adults with breakfast",
        depends_on="t1",
        condition="breakfast is available",
    ),
)


# --------------------------------------------------------------------------- AC-14


def test_ac14_two_tasks_condition_holds_one_combined_reply(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Plan", CONDITIONAL_PLAN)
    _concierge_answers(g, BREAKFAST_ANSWER)
    g.llm.push("ConditionCheck", {"holds": True})
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", BOOK_ALL)
    g.llm.push("Reply", _joined_reply)
    t1 = g.say(MULTI)
    assert t1.path == [
        *START,
        "concierge",
        "execute_plan",
        "classify_task",
        "extract_details",
        *READ_BACK,
    ]
    assert [t["agent"] for t in t1.state["plan"]] == ["concierge", "reservation"]
    results = t1.state["task_results"]
    assert results["t1"]["status"] == "answered" and results["t1"]["tools"] == ["get_extras"]
    assert results["t2"]["status"] == "proposed"
    # One reply with both answers: the concierge's and the read-back.
    assert BREAKFAST_ANSWER in t1.reply and "Total: ₹8,800.00" in t1.reply
    assert t1.awaiting_confirmation and _bookings(app_engine, g.hotel) == []  # BR-20

    t2 = g.say("yes")
    assert t2.path == ["confirm_gate", "execute", "result", *END]
    assert t2.reply.startswith("Your booking is confirmed. Reference: HF-")
    assert len(_bookings(app_engine, g.hotel)) == 1


def test_ac14_condition_does_not_hold_skips_the_booking(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Plan", CONDITIONAL_PLAN)
    _concierge_answers(g, NO_BREAKFAST)
    g.llm.push("ConditionCheck", {"holds": False})
    g.llm.push("Reply", _joined_reply)
    t1 = g.say(MULTI)
    assert t1.path == [*START, "concierge", *END]  # the reservation never ran
    assert t1.state["task_results"]["t2"]["status"] == "skipped"
    assert "condition not met" in t1.state["task_results"]["t2"]["reason"]
    assert NO_BREAKFAST in t1.reply and not t1.awaiting_confirmation
    assert "Classification" not in g.llm.calls
    assert _bookings(app_engine, g.hotel) == []


def test_ac14_condition_check_error_means_no(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    from hotelflow.llm.gateway import LLMError

    g = guest()
    g.llm.push("Plan", CONDITIONAL_PLAN)
    _concierge_answers(g, BREAKFAST_ANSWER)
    g.llm.push("ConditionCheck", LLMError("down"), LLMError("down"))
    g.llm.push("Reply", _joined_reply)
    t1 = g.say(MULTI)
    assert t1.state["task_results"]["t2"]["status"] == "skipped"  # never act on a guess
    assert _bookings(app_engine, g.hotel) == []


def test_ac14_two_independent_tasks_run_in_order(guest) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push(
        "Plan",
        _plan(
            _task("t1", "smalltalk", "Say hello"),
            _task("t2", "concierge", "Is breakfast available?"),
        ),
    )
    _concierge_answers(g, BREAKFAST_ANSWER)
    g.llm.push("Reply", {"message": "Hello! " + BREAKFAST_ANSWER})
    t1 = g.say("Hi there! Do you serve breakfast?")
    assert t1.path == [*START, "concierge", *END]  # smalltalk has no node (SPEC §5.2)
    assert t1.state["task_results"]["t1"]["status"] == "smalltalk"
    assert t1.reply == "Hello! " + BREAKFAST_ANSWER


# --------------------------------------------------------------------------- single tasks


def test_smalltalk_goes_straight_to_the_responder_without_tools(guest) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Plan", _plan(_task("t1", "smalltalk", "Greet the guest")))
    g.llm.push("Reply", {"message": "Hello! How can I help with your stay?"})
    t1 = g.say("hello!")
    assert t1.path == [*START, "responder", "output_guard"]
    assert t1.reply == "Hello! How can I help with your stay?"
    assert "chat" not in g.llm.calls  # no tool-using call
    assert t1.state["tool_log"] == []


def test_smalltalk_reply_with_an_invented_price_falls_back(guest) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Plan", _plan(_task("t1", "smalltalk", "Greet the guest")))
    g.llm.push("Reply", {"message": "Hi! Rooms start at ₹999.00 tonight."})  # not from a tool
    t1 = g.say("hello!")
    assert t1.reply == GREETING


def test_single_concierge_task_reply_is_used_as_is(guest) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Plan", _plan(_task("t1", "concierge", "Is breakfast available?")))
    _concierge_answers(g, BREAKFAST_ANSWER)
    t1 = g.say("Do you serve breakfast?")
    assert t1.path == [*START, "concierge", *END]
    assert t1.reply == BREAKFAST_ANSWER
    assert "Reply" not in g.llm.calls  # one result: no responder LLM call
    assert [e["tool"] for e in t1.state["tool_log"]] == ["get_extras"]
    # The concierge got the guest's own words (single task keeps their language and wording).
    chat_calls = [c for c in g.llm.calls if c == "chat"]
    assert len(chat_calls) == 2


def test_coordinator_handoff_task_creates_an_alert(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push(
        "Plan",
        _plan(_task("t1", "handoff", "Guest wants a refund", handoff_reason="unsupported_request")),
    )
    t1 = g.say("I was charged twice last month, please sort it out. My number is 98765 43210")
    assert t1.path == [*START, "handoff", *END]
    assert APOLOGY in t1.reply
    assert [a.reason for a in _alerts(app_engine, g.hotel)] == ["unsupported_request"]


def test_invalid_plan_retries_once_then_hands_off(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    four = [_task(f"t{i}", "concierge", "q") for i in range(1, 5)]  # more than 3 tasks
    bad_dep = [_task("t1", "reservation", "book", depends_on="t9", condition="x")]
    g.llm.push("Plan", _plan(*four), _plan(*bad_dep))
    t1 = g.say("blah")
    assert g.llm.calls.count("Plan") == 2  # one retry (SPEC §5.3)
    assert t1.path == [*START[:3], "handoff", *END]
    assert APOLOGY in t1.reply
    assert [a.reason for a in _alerts(app_engine, g.hotel)] == ["agent_error"]


def test_second_reservation_task_is_deferred(guest) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push(
        "Plan",
        _plan(
            _task("t1", "reservation", "Book a Deluxe this weekend"),
            _task("t2", "reservation", "Cancel booking HF-123456"),
        ),
    )
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", BOOK_ALL)
    g.llm.push("Reply", _joined_reply)
    t1 = g.say("Book a Deluxe this weekend for 2, and cancel HF-123456")
    assert t1.state["task_results"]["t2"]["status"] == "deferred"
    assert t1.awaiting_confirmation
    assert DEFERRED_TEXT in t1.reply or "Here you go." in t1.reply


# --------------------------------------------------------------------------- at the confirm gate


def test_question_at_the_confirm_gate_is_answered_and_the_read_back_keeps_waiting(
    guest, app_engine
) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", BOOK_ALL)
    t1 = g.say("Book a Deluxe this weekend for 2 with breakfast")
    assert t1.awaiting_confirmation
    key = t1.state["pending_action"]["idempotency_key"]

    g.llm.push("ConfirmReply", {"decision": "other"})
    g.llm.push("Plan", _plan(_task("t1", "concierge", "What time is check-in?")))
    g.llm.push("chat", completion(None, [tool_call("get_hotel_rules", {})]))
    g.llm.push("chat", completion("Check-in is from 14:00."))
    t2 = g.say("Before I say yes, what time is check-in?")
    assert t2.path == ["confirm_gate", *GUARD, "coordinator", "execute_plan", "concierge", *END,
                       "confirm_gate"]  # fmt: skip
    assert t2.reply == f"Check-in is from 14:00.\n\n{PENDING_REMINDER}"
    assert t2.awaiting_confirmation and t2.state["pending_action"]["idempotency_key"] == key
    assert _bookings(app_engine, g.hotel) == []

    t3 = g.say("yes")
    assert t3.path == ["confirm_gate", "execute", "result", *END]
    [b] = _bookings(app_engine, g.hotel)
    assert str(b.idempotency_key) == key


def test_new_turn_plan_replaces_the_previous_turns_results(guest) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Plan", CONDITIONAL_PLAN)
    _concierge_answers(g, NO_BREAKFAST)
    g.llm.push("ConditionCheck", {"holds": False})
    g.llm.push("Reply", _joined_reply)
    g.say(MULTI)
    g.llm.push("Plan", _plan(_task("t1", "smalltalk", "Thank the guest")))
    g.llm.push("Reply", {"message": "You're welcome!"})
    t2 = g.say("ok thanks")
    assert t2.reply == "You're welcome!"  # the old t2 result is not part of this turn
