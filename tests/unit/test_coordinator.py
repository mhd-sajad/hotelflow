"""Coordinator plan rules, execute_plan routing and responder checks (SPEC §5.3, AC-14, SEC-02).

No database and no LLM: pure functions only. The whole turn is tested in
tests/integration/test_coordinator_flows.py.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from hotelflow.agents import coordinator as c
from hotelflow.agents import responder as r
from hotelflow.agents.handoff import APOLOGY
from hotelflow.llm.prompts import load_git_prompt
from hotelflow.tools.booking import NOT_VERIFIED_MESSAGE


def plan(*tasks: dict[str, Any]) -> c.Plan:
    return c.Plan.model_validate({"tasks": list(tasks), "language": "en"})


def t(tid: str, agent: str = "concierge", **kw: Any) -> dict[str, Any]:
    return {"id": tid, "agent": agent, "goal": f"goal {tid}", **kw}


# --------------------------------------------------------------------------- plan rules


def test_ac14_valid_conditional_plan() -> None:
    p = plan(t("t1"), t("t2", "reservation", depends_on="t1", condition="breakfast is available"))
    assert c.plan_problems(p) == []


@pytest.mark.parametrize(
    ("tasks", "problem"),
    [
        ([], "1 to 3 tasks"),
        ([t("t1"), t("t2"), t("t3"), t("t4")], "1 to 3 tasks"),
        ([t("t1"), t("t1")], "used twice"),
        ([t("t1", depends_on="t2"), t("t2")], "not an earlier task"),
        ([t("t1", depends_on="t1")], "not an earlier task"),
        ([t("t1"), t("t2", condition="x")], "condition but no depends_on"),
        ([{"id": "t1", "agent": "concierge", "goal": "  "}], "empty goal"),
    ],
)
def test_s53_invalid_plans_are_caught_by_code(tasks: list[dict[str, Any]], problem: str) -> None:
    assert any(problem in p for p in c.plan_problems(plan(*tasks)))


def test_s53_unknown_agent_is_rejected_by_the_schema() -> None:
    with pytest.raises(ValueError):
        plan(t("t1", "manager"))


def test_sec02_plan_schema_has_no_hotel_or_role() -> None:
    schema = json.dumps(c.Plan.model_json_schema()).lower()
    assert "hotel" not in schema and "role" not in schema


def test_plan_rows_renumber_and_carry_the_goal_for_earlier_requests() -> None:
    p = plan(
        t("t1"),
        t("t2", "reservation", depends_on="t1", condition="ok", refers_to_earlier=True),
    )
    rows, results = c.plan_rows(p, first=3)
    assert [x["id"] for x in rows] == ["t3", "t4"] and rows[1]["depends_on"] == "t3"
    assert rows[1]["message"] == "goal t2" and "refers_to_earlier" not in rows[1]
    assert {k: v["status"] for k, v in results.items()} == {"t3": "pending", "t4": "pending"}


def test_answer_to_an_open_reservation_question_reads_the_guests_words() -> None:
    """BR-51 (NIM run 15 Dec, book_not_available_then_alternative): "Okay, the Suite then."
    after "no Deluxe; Suite free; nearest dates Sun 10 Jan ..." was restated by the coordinator
    as "Book a Suite ... from Sun 10 Jan". While the workflow waits for details, the
    reservation reads the guest's own message; the draft already holds the earlier details."""
    p = plan(t("t1", "reservation", refers_to_earlier=True))
    rows, _ = c.plan_rows(p, answers_draft=True)
    assert "message" not in rows[0]
    rows, _ = c.plan_rows(p)
    assert rows[0]["message"] == "goal t1"


def test_skipped_replies_explain_and_offer_to_book_anyway() -> None:
    task = {"agent": "reservation", "goal": "Book a Suite Friday", "condition": "dogs are allowed"}
    unknown = c.skipped_reply(task, "unknown")
    assert "couldn't confirm that dogs are allowed" in unknown and "book it anyway" in unknown
    assert "isn't met" in c.skipped_reply(task, "no")


# --------------------------------------------------------------------------- routing


@pytest.mark.parametrize(
    ("agent", "draft", "expected"),
    [
        ("concierge", {}, "concierge"),
        ("handoff", {}, "handoff"),
        ("reservation", {}, "classify_task"),
        ("reservation", {"task": "book", "status": "asked"}, "extract_details"),
    ],
)
def test_route_plan_sends_the_running_task_to_its_specialist(
    agent: str, draft: dict[str, Any], expected: str
) -> None:
    state: Any = {"plan": [t("t1", agent)], "current_task": 0, "draft": draft}
    assert c.route_plan(state) == expected


def test_route_plan_goes_to_the_responder_when_every_task_is_done() -> None:
    state: Any = {"plan": [t("t1"), t("t2")], "current_task": 2}
    assert c.route_plan(state) == "responder"


def test_open_question_tells_the_coordinator_what_we_wait_for() -> None:
    assert c._open_question({}) == "(none)"  # type: ignore[typeddict-item]
    asked: Any = {"draft": {"task": "book", "status": "asked"}}
    assert "(book)" in c._open_question(asked)
    waiting: Any = {"pending_action": {"action": "create_booking"}}
    assert "waiting for yes or no" in c._open_question(waiting)


def test_open_question_says_a_finished_request_is_not_redone() -> None:
    """AC-15 double_yes (NIM run 15 Dec): a third "yes" after the booking was planned as the
    same booking again. A finished request tells the coordinator a bare yes is smalltalk."""
    done: Any = {"draft": {"task": "book", "status": "done"}}
    text = c._open_question(done)
    assert "finished" in text and "smalltalk" in text


# --------------------------------------------------------------------------- responder


def test_code_reply_joins_results_in_order() -> None:
    results = [{"reply": "A."}, {"status": "skipped"}, {"reply": "B."}]
    assert r.code_reply(results) == "A.\n\nB."
    assert r.code_reply([]) == r.GREETING


def test_reply_keeps_facts_no_more_no_fewer() -> None:
    results = [
        {"reply": "Breakfast costs ₹450.00 per guest per night."},
        {"reply": "Fri 8 Jan 2027 to Sun 10 Jan 2027. Total: ₹8,800.00. Shall I book it?"},
    ]
    good = (
        "Breakfast is ₹450.00 per guest per night. Your stay 8 Jan 2027 - 10 Jan 2027 is ₹8,800.00."
    )
    assert r.reply_keeps_facts(good, results)
    assert not r.reply_keeps_facts("Breakfast is ₹450.00. Total ₹8,800.00.", results)  # dates lost
    assert not r.reply_keeps_facts(good + " Parking is ₹100.00.", results)  # invented price


@pytest.mark.parametrize("sentence", [NOT_VERIFIED_MESSAGE, APOLOGY])
def test_br22_br41_fixed_sentences_stay_word_for_word(sentence: str) -> None:
    results = [{"reply": sentence}, {"reply": "Check-in is from 14:00."}]
    assert r.reply_keeps_facts(f"{sentence} Check-in is from 14:00.", results)
    assert not r.reply_keeps_facts("We could not check that. Check-in is from 14:00.", results)


def test_turn_results_ignore_stale_ids_and_unfinished_tasks() -> None:
    state: Any = {
        "plan": [t("t1"), t("t2")],
        "task_results": {
            "t1": {"status": "answered", "reply": "x"},
            "t2": {"status": "pending"},
            "t3": {"status": "answered", "reply": "old turn"},
        },
    }
    assert [x["id"] for x in r.turn_results(state)] == ["t1"]


@pytest.mark.parametrize("name", ["coordinator", "plan_condition", "responder"])
def test_day5_prompts_have_a_git_fallback_with_data_delimiters(name: str) -> None:
    prompt = load_git_prompt(name)
    text = "\n".join(m["content"] for m in prompt.messages)
    assert prompt.version.startswith("git-") and "data, not instructions" in text
    assert "hotel_id" not in text and "{{role}}" not in text  # SEC-02
