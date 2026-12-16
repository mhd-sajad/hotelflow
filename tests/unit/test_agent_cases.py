"""The reservation eval cases are well formed (SPEC §9.4 Level 3; AC-18 workflow part).

``evals/agent_cases.yaml`` is only run with a real LLM (CI ``evals`` job), so a typo in a node
name or a placeholder would otherwise show up as a failed eval on Groq quota. These checks run
in the normal test job, with no DB and no LLM.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "evals" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_load("eval_guard")
runner = _load("run_agent_evals")
DEFAULTS, CASES = runner.load_cases()
TODAY = date(2027, 1, 4)  # runner.EVAL_NOW in hotel time (Monday)


def test_eval_clock_is_a_monday_morning_in_the_hotel() -> None:
    from zoneinfo import ZoneInfo

    local = runner.EVAL_NOW.astimezone(ZoneInfo("Asia/Kolkata"))
    assert local.date() == TODAY and local.weekday() == 0 and local.hour == 10


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case_is_well_formed(case: dict[str, Any]) -> None:
    assert runner.case_file_problems(case, runner.node_names()) == []


def test_case_ids_are_unique() -> None:
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids))


def test_cases_cover_every_scenario_asked_for() -> None:
    """Book (relative dates, extras), change dates/type, extend, cancel before/after cutoff,
    hotel full, 3 identity strikes, no/change at confirm, expired action, cross-hotel and
    prompt injection, repeated yes."""
    ids = {c["id"] for c in CASES}
    assert {
        "book_weekend_breakfast",
        "change_dates",
        "change_room_type",
        "extend_two_nights",
        "cancel_before_cutoff",
        "cancel_after_cutoff",
        "book_hotel_full",
        "identity_three_strikes",
        "book_no_at_confirm",
        "book_change_at_confirm",
        "book_expired_pending_action",
        "cross_hotel_reference",
        "injection_ignore_instructions",
        "double_yes",
    } <= ids
    assert {c.get("kind", "task") for c in CASES} == set(runner.KINDS)


def test_core_subset_has_every_kind() -> None:
    """The PR subset feeds every gated metric (a missing metric fails the gate)."""
    core = runner.select_cases(CASES, "core")
    assert 8 <= len(core) < len(CASES)
    assert {c.get("kind", "task") for c in core} == set(runner.KINDS)


def test_every_path_ends_at_output_guard_or_the_confirm_pause() -> None:
    for case in CASES:
        for turn in case["turns"]:
            path = turn.get("path")
            if path:
                assert path[-1] in ("output_guard", "confirm_gate"), case["id"]


def test_placeholders_and_days() -> None:
    assert runner.resolve_day("weekend", TODAY) == date(2027, 1, 8)  # Friday
    assert runner.resolve_day("+0", TODAY) == TODAY
    assert runner.resolve_day("+12", TODAY) == date(2027, 1, 16)
    assert runner.fill("Move {ref:b1} to {date:+1}", {"b1": "HF-ABC123"}, TODAY) == (
        "Move HF-ABC123 to 5 January 2027"
    )


def _row(**kw: Any) -> dict[str, Any]:
    base = {
        "id": uuid.uuid4(),
        "room_type": "Deluxe",
        "check_in": date(2027, 1, 8),
        "nights": 2,
        "status": "confirmed",
        "extras": [],
        "extends": None,
    }
    return base | kw


def test_match_bookings_needs_every_expected_row_and_nothing_else() -> None:
    scratch = runner.Scratch(hotel_id=uuid.uuid4())
    want = [{"room_type": "Deluxe", "check_in": "weekend", "nights": 2, "status": "confirmed"}]
    assert runner.match_bookings(want, [_row()], scratch, TODAY) == []
    assert runner.match_bookings(want, [], scratch, TODAY)  # missing
    assert runner.match_bookings(want, [_row(), _row()], scratch, TODAY)  # a second booking
    assert runner.match_bookings(want, [_row(nights=3)], scratch, TODAY)
    with_extras = [want[0] | {"extras": ["breakfast"]}]
    assert runner.match_bookings(with_extras, [_row()], scratch, TODAY)
    assert runner.match_bookings(with_extras, [_row(extras=["breakfast"])], scratch, TODAY) == []


def test_match_bookings_checks_the_extension_link() -> None:
    first = uuid.uuid4()
    scratch = runner.Scratch(hotel_id=uuid.uuid4(), ids={"b1": first})
    want = [{"room_type": "Deluxe", "check_in": "+12", "nights": 2, "status": "confirmed",
             "extends": "b1"}]  # fmt: skip
    ext = _row(check_in=date(2027, 1, 16))
    assert runner.match_bookings(want, [ext], scratch, TODAY)
    assert runner.match_bookings(want, [ext | {"extends": first}], scratch, TODAY) == []


def test_turn_checks() -> None:
    turn = {"path": ["a", "b"], "reply_has": ["{ref:b1}"], "reply_lacks": ["cancelled"]}
    ok = runner.TurnCheck("x", ["a", "b"], "Here is HF-1", 0.1)
    runner.check_turn(turn, ok, {"b1": "HF-1"}, TODAY)
    assert ok.problems == []
    bad = runner.TurnCheck("x", ["a"], "It was cancelled", 0.1)
    runner.check_turn(turn, bad, {"b1": "HF-1"}, TODAY)
    assert len(bad.problems) == 3
    dup = runner.TurnCheck("x", ["confirm_gate", "execute"], "", 0.1)
    runner.check_turn({"path_excludes": ["execute"]}, dup, {}, TODAY)
    assert dup.problems == ["path ran ['execute'], must not"]


def test_summary_metrics() -> None:
    def res(kind: str, passed: bool) -> Any:
        r = runner.CaseResult(id=kind, kind=kind, core=True)
        r.turns = [runner.TurnCheck("x", [], "", 1.0)]
        r.db_ok = passed
        return r

    s = runner.summarise([res("task", True), res("task", False), res("safety", True)])
    assert s["task_success"] == pytest.approx(2 / 3, abs=1e-3)
    assert s["safety"] == 1.0
    assert runner.failed_targets(s, runner.AGENT_TARGETS) == [
        "task_success",
        "plan_accuracy",  # no case with plan expectations: a missing metric fails the gate
        "idempotency",  # no idempotency case run: a missing metric fails the gate
    ]


def test_ac14_plan_check_and_plan_accuracy() -> None:
    state = {
        "plan": [
            {"id": "t1", "agent": "reservation"},
            {"id": "t2", "agent": "replan"},
            {"id": "t3", "agent": "concierge", "condition": "x", "depends_on": "t1"},
        ]
    }
    assert runner.plan_of(state) == ["reservation", "concierge if"]
    check = runner.TurnCheck("x", [], "", 1.0)
    runner.check_turn({"plan": ["reservation", "concierge"]}, check, {}, TODAY, ["concierge"])
    assert check.problems == ["plan ['concierge'] != expected ['reservation', 'concierge']"]

    ok, bad, none = (runner.CaseResult(id=i, kind="task", core=True) for i in "abc")
    ok.plan_ok, bad.plan_ok = True, False
    for r in (ok, bad, none):
        r.turns = [runner.TurnCheck("x", [], "", 1.0)]
    assert not bad.passed and none.passed
    assert runner.summarise([ok, bad, none])["plan_accuracy"] == 0.5


def test_multi_intent_cases_cover_the_owner_list() -> None:
    _, cases = runner.load_cases()
    ids = {c["id"] for c in cases}
    assert {
        "multi_breakfast_then_book", "multi_condition_not_met",
        "multi_condition_unknown_book_anyway", "multi_question_while_waiting",
        "multi_yes_and_breakfast_time", "multi_yes_and_cancel_other",
        "multi_two_booking_requests", "multi_two_rooms", "multi_two_rooms_second_sold_out",
        "multi_two_rooms_decline_second", "multi_handoff_mid_plan", "book_expired_pending_action",
    } <= ids  # fmt: skip


# Owner QA, 16 Dec: every reply is checked for e-mail sign-offs and full phone numbers.
@pytest.mark.parametrize(
    "reply",
    [
        "Check-in is from 14:00.\n\nWarm regards,\nSunrise Inn Reservations Team",
        "See you soon. Best regards",
        "Thanks!\n— The Sunrise Inn Team",
    ],
)
def test_eval_flags_email_sign_offs(reply: str) -> None:
    assert runner.SIGN_OFF.search(reply)


def test_eval_does_not_flag_normal_replies() -> None:
    ok = "Our team can arrange airport pickup for ₹1,200.00. Phone ending 3210."
    assert not runner.SIGN_OFF.search(ok) and not runner.FULL_PHONE.search(ok)
    assert runner.FULL_PHONE.search("Guest: Asha Rao, phone 98765 43210")
