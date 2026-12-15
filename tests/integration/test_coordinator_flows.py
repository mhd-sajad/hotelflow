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
from hotelflow.agents.responder import GREETING, PENDING_REMINDER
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
    g.llm.push("ConditionCheck", {"answer": "yes"})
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
    g.llm.push("ConditionCheck", {"answer": "no"})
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
    assert "right after you confirm this one" in t1.reply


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
    g.llm.push("ConditionCheck", {"answer": "no"})
    g.llm.push("Reply", _joined_reply)
    g.say(MULTI)
    g.llm.push("Plan", _plan(_task("t1", "smalltalk", "Thank the guest")))
    g.llm.push("Reply", {"message": "You're welcome!"})
    t2 = g.say("ok thanks")
    assert t2.reply == "You're welcome!"  # the old t2 result is not part of this turn


# --------------------------------------------------------------------------- owner rules, 15 Dec


def test_condition_that_cannot_be_checked_offers_to_book_anyway(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Plan", CONDITIONAL_PLAN)
    _concierge_answers(g, "I'm not sure whether breakfast is served; I can ask the manager.")
    g.llm.push("ConditionCheck", {"answer": "unknown"})
    g.llm.push("Reply", _joined_reply)
    t1 = g.say(MULTI)
    skipped = t1.state["task_results"]["t2"]
    assert skipped["status"] == "skipped" and "could not be checked" in skipped["reason"]
    assert "couldn't confirm that breakfast is available" in t1.reply
    assert "book it anyway" in t1.reply and _bookings(app_engine, g.hotel) == []

    # "Yes, book it anyway": the reservation reads the earlier request (the task goal).
    goal = "Book a Deluxe room this weekend for 2 adults with breakfast, Asha Rao, 98765 43210"
    g.llm.push("Plan", _plan(_task("t1", "reservation", goal, refers_to_earlier=True)))
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", BOOK_ALL)
    t2 = g.say("yes, book it anyway")
    extract_prompt = g.llm_requests("ExtractedDetails")[-1]
    assert f"<guest>{goal}</guest>" in extract_prompt
    assert t2.awaiting_confirmation and "Total: ₹8,800.00" in t2.reply
    assert _bookings(app_engine, g.hotel) == []  # still only after "yes" (BR-20)


def test_second_booking_request_starts_after_the_first_is_confirmed(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    second = "Book a Suite from 2027-01-15 to 2027-01-16 for 2 adults, Asha Rao, 98765 43210"
    g.llm.push(
        "Plan",
        _plan(
            _task("t1", "reservation", "Book a Deluxe this weekend"),
            _task("t2", "reservation", second),
        ),
    )
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", BOOK_ALL)
    g.llm.push("Reply", _joined_reply)
    t1 = g.say("Book a Deluxe this weekend for 2 with breakfast, and a Suite on the 15th")
    assert t1.state["task_results"]["t2"]["status"] == "deferred"
    assert "right after you confirm this one" in t1.reply

    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push(
        "ExtractedDetails",
        {"check_in": "2027-01-15", "check_out": "2027-01-16", "room_type": "Suite", "adults": 2,
         "guest_name": "Asha Rao", "phone": "98765 43210"},
    )  # fmt: skip
    g.llm.push("Reply", _joined_reply)
    t2 = g.say("yes")
    assert t2.path == ["confirm_gate", "execute", "result", "execute_plan", "classify_task",
                       "extract_details", *READ_BACK]  # fmt: skip
    assert "Your booking is confirmed" in t2.reply and "Suite" in t2.reply
    assert f"<guest>{second}</guest>" in g.llm_requests("ExtractedDetails")[-1]
    assert t2.awaiting_confirmation and len(_bookings(app_engine, g.hotel)) == 1

    t3 = g.say("yes")
    assert len(_bookings(app_engine, g.hotel)) == 2
    assert t3.state["task_results"]["deferred"]["status"] == "started"


def test_yes_and_a_question_confirms_and_answers(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", BOOK_ALL)
    g.say("Book a Deluxe this weekend for 2 with breakfast")
    g.llm.push("ConfirmReply", {"decision": "yes", "other_request": "what time is breakfast?"})
    g.llm.push("Plan", _plan(_task("t1", "concierge", "What time is breakfast served?")))
    _concierge_answers(g, "Breakfast is served from 7:00 to 10:30.")
    g.llm.push("Reply", _joined_reply)
    t2 = g.say("yes, and what time is breakfast?")
    assert t2.path == ["confirm_gate", "execute", "result", "execute_plan", "coordinator",
                       "execute_plan", "concierge", *END]  # fmt: skip
    assert [t["id"] for t in t2.state["plan"]] == ["t1", "t2", "t3"]  # t2 = the re-plan task
    assert "Your booking is confirmed" in t2.reply and "7:00 to 10:30" in t2.reply
    assert len(_bookings(app_engine, g.hotel)) == 1 and not t2.awaiting_confirmation


def test_yes_and_cancel_my_other_booking_needs_its_own_confirm(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    from tests.integration.test_reservation_flows import PHONE, _existing

    g = guest()
    ref = _existing(g, app_engine, check_in=20, nights=2)
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", BOOK_ALL)
    g.say("Book a Deluxe this weekend for 2 with breakfast")
    other = f"cancel my other booking {ref}, phone {PHONE}"
    g.llm.push("ConfirmReply", {"decision": "yes", "other_request": other})
    g.llm.push("Plan", _plan(_task("t1", "reservation", f"Cancel booking {ref}")))
    g.llm.push("Classification", {"task": "cancel", "language": "en"})
    g.llm.push("ExtractedDetails", {"reference": ref, "phone": PHONE})
    g.llm.push("Reply", _joined_reply)
    t2 = g.say(f"yes, and {other}")
    # The cancel reads its own goal, never the "yes" of the first booking.
    assert f"<guest>Cancel booking {ref}</guest>" in g.llm_requests("Classification")[-1]
    assert "Your booking is confirmed" in t2.reply
    assert t2.awaiting_confirmation and t2.state["pending_action"]["action"] == "cancel_booking"
    statuses = sorted(b.status for b in _bookings(app_engine, g.hotel))
    assert statuses == ["confirmed", "confirmed"]  # the cancel waits for its own "yes"
    t3 = g.say("yes")
    assert sorted(b.status for b in _bookings(app_engine, g.hotel)) == ["cancelled", "confirmed"]
    assert "cancel" in t3.reply.lower()


def test_handoff_mid_plan_lists_the_tasks_that_did_not_run(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push(
        "Plan",
        _plan(
            _task("t1", "handoff", "Cake in the room", handoff_reason="unsupported_request"),
            _task("t2", "concierge", "What time is checkout?"),
        ),
    )
    t1 = g.say("Can you put a birthday cake in our room? And what time is checkout? 98765 43210")
    assert t1.path == [*START, "handoff", *END]
    assert t1.state["task_results"]["t2"]["status"] == "skipped"
    [alert] = _alerts(app_engine, g.hotel)
    assert "Not done (the hand-off stopped them): What time is checkout?" in alert.summary


def test_br17_two_rooms_is_one_task_and_two_bookings_one_by_one(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    g = guest()
    g.llm.push("Plan", _plan(_task("t1", "reservation", "Book two Deluxe rooms this weekend")))
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", {**BOOK_ALL, "rooms": 2})
    t1 = g.say(
        "Two Deluxe rooms this weekend for 2 adults each with breakfast, Asha Rao 98765 43210"
    )
    assert [t["agent"] for t in t1.state["plan"]] == ["reservation"]  # one task, not two
    assert (
        "Bookings are one room each, so I'll book the first Deluxe now and set up the second"
        in t1.reply
    )
    deferred = t1.state["task_results"]["deferred"]
    assert deferred["status"] == "waiting"
    assert "1 more Deluxe room from 2027-01-08 to 2027-01-10" in deferred["goal"]

    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", {**BOOK_ALL, "check_in_text": None, "check_in": "2027-01-08",
                                    "check_out": "2027-01-10", "rooms": 1})  # fmt: skip
    g.llm.push("Reply", _joined_reply)
    t2 = g.say("yes")
    assert "Your booking is confirmed" in t2.reply and t2.awaiting_confirmation
    assert "one room each" not in t2.state["pending_action"]["read_back"]  # the last room
    t3 = g.say("yes")
    rooms = {b.room_id for b in _bookings(app_engine, g.hotel)}
    assert len(rooms) == 2 and not t3.awaiting_confirmation  # BR-17: two bookings, two rooms


def _two_rooms_read_back(g: Any, rooms: int = 2, room_type: str = "Deluxe") -> Any:
    g.llm.push("Plan", _plan(_task("t1", "reservation", f"Book {rooms} {room_type} rooms")))
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", {**BOOK_ALL, "room_type": room_type, "rooms": rooms})
    return g.say(
        f"{rooms} {room_type} rooms this weekend, 2 adults each, breakfast, Asha 98765 43210"
    )


def _next_room(g: Any, room_type: str = "Deluxe", rooms: int = 1) -> None:
    """What the model reads from the deferred goal: exact dates, same guest (BR-17)."""
    g.llm.push("Classification", {"task": "book", "language": "en"})
    g.llm.push("ExtractedDetails", {**BOOK_ALL, "check_in_text": None, "check_in": "2027-01-08",
                                    "check_out": "2027-01-10", "room_type": room_type,
                                    "rooms": rooms})  # fmt: skip
    g.llm.push("Reply", _joined_reply)


def test_br17_room_2_sold_out_after_room_1_keeps_room_1(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    from tests.integration.test_reservation_flows import _existing

    g = guest()
    t1 = _two_rooms_read_back(g)
    assert "one room each" in t1.reply
    _existing(g, app_engine, check_in=4, nights=2)  # someone else takes a Deluxe meanwhile
    _next_room(g)
    t2 = g.say("yes")
    assert "Your booking is confirmed" in t2.reply  # room 1 is booked
    assert "No Deluxe rooms are free" in t2.reply and "Suite" in t2.reply  # alternatives
    assert not t2.awaiting_confirmation
    mine = [b for b in _bookings(app_engine, g.hotel) if b.guest_name == "Asha Rao"]
    assert len(mine) == 1 and mine[0].status == "confirmed"


def test_br17_guest_declines_room_2_room_1_stays(guest, app_engine) -> None:  # type: ignore[no-untyped-def]
    from hotelflow.agents.reservation import DECLINED

    g = guest()
    _two_rooms_read_back(g)
    _next_room(g)
    t2 = g.say("yes")
    key2 = t2.state["pending_action"]["idempotency_key"]
    [b1] = _bookings(app_engine, g.hotel)
    assert str(b1.idempotency_key) != key2  # its own pending action and key
    t3 = g.say("no")
    assert t3.reply == DECLINED
    assert [b.status for b in _bookings(app_engine, g.hotel)] == ["confirmed"]


def test_br17_three_rooms_one_at_a_time(guest, app_engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    from tests.conftest import TEST_EXTRAS

    rooms = {"Standard": (2, 1, "2500.00", ["201", "202", "203"])}
    g = guest(make_hotel(rooms, extras=TEST_EXTRAS))
    t1 = _two_rooms_read_back(g, rooms=3, room_type="Standard")
    assert "set up the other 2, one at a time," in t1.reply
    assert "2 more Standard rooms" in t1.state["task_results"]["deferred"]["goal"]
    _next_room(g, "Standard", rooms=2)
    t2 = g.say("yes")
    assert "set up the second right after" in t2.reply  # room 2 of 3 says so again
    _next_room(g, "Standard", rooms=1)
    t3 = g.say("yes")
    assert t3.awaiting_confirmation and "one room each" not in t3.reply.split("confirmed")[-1]
    g.say("yes")
    assert len(_bookings(app_engine, g.hotel)) == 3
