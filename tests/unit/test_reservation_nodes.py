"""Reservation workflow transitions (SPEC §5.4, AC-18): every arrow is a code decision.

Routers, detail merging, missing-field rules, tool arguments and confirmation reading are pure
code and tested here without a database or an LLM. Whole conversations through the nodes are in
tests/integration/test_reservation_flows.py.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from datetime import date
from typing import Any

import pytest

from hotelflow.agents import reservation as r
from hotelflow.agents.reservation import ExtraAsk, ExtractedDetails

TODAY = date(2027, 1, 4)  # Monday


def st(**kw: Any) -> dict[str, Any]:
    return kw


# --------------------------------------------------------------------------- routers


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (st(), "classify_task"),
        (st(draft={"task": "book", "status": "asked"}), "extract_details"),
        (st(draft={"task": "book", "status": "unavailable"}), "extract_details"),
        (st(draft={"task": "cancel", "status": "not_verified"}), "extract_details"),
        (st(draft={"task": "book", "status": "done"}), "classify_task"),
        (st(draft={"guest_name": "Asha"}), "classify_task"),
    ],
)
def test_route_start(state: dict[str, Any], expected: str) -> None:
    assert r.route_start(state) == expected  # type: ignore[arg-type]


HANDOFF = {"handoff": {"pending": True, "reason": "agent_error"}}


@pytest.mark.parametrize(
    ("router", "state", "expected"),
    [
        (r.route_after_classify, st(draft={"task": "none"}), "result"),
        (r.route_after_classify, st(draft={"task": "book"}), "extract_details"),
        (r.route_after_classify, st(draft={"task": "book"}, **HANDOFF), "handoff"),
        (r.route_after_extract, st(draft={"task": "book"}), "check_missing"),
        (r.route_after_extract, st(**HANDOFF), "handoff"),
        (
            r.route_after_missing,
            st(missing_fields=["phone"], draft={"task": "book"}),
            "ask_for_details",
        ),
        (r.route_after_missing, st(missing_fields=[], draft={"task": "book"}), "check_and_quote"),
        (
            r.route_after_missing,
            st(missing_fields=[], draft={"task": "cancel", "reference": "HF-1"}),
            "verify_identity",
        ),
        (
            r.route_after_missing,
            st(
                missing_fields=[],
                verified_reference="HF-1",
                draft={"task": "cancel", "reference": "hf-1", "booking": {"reference": "HF-1"}},
            ),
            "check_and_quote",
        ),
        (
            r.route_after_missing,  # another reference than the verified one: check again
            st(
                missing_fields=[],
                verified_reference="HF-1",
                draft={"task": "cancel", "reference": "HF-2", "booking": {"reference": "HF-1"}},
            ),
            "verify_identity",
        ),
        (r.route_after_verify, st(draft={"status": "not_verified"}), "__end__"),
        (r.route_after_verify, st(draft={"status": "done"}), "__end__"),
        (r.route_after_verify, st(draft={"status": "asked"}), "check_and_quote"),
        (r.route_after_verify, st(**HANDOFF), "handoff"),
        (r.route_after_quote, st(draft={"status": "quoted"}), "propose"),
        (r.route_after_quote, st(draft={"status": "unavailable"}), "__end__"),
        (r.route_after_quote, st(**HANDOFF), "handoff"),
        (r.route_after_propose, st(pending_action={"action": "x"}), "__gate__"),
        (r.route_after_propose, st(pending_action=None), "__end__"),
        (r.route_after_confirm, st(draft={"confirm": "yes"}), "execute"),
        (r.route_after_confirm, st(draft={"confirm": "expired"}), "check_and_quote"),
        (r.route_after_confirm, st(draft={"confirm": "no"}), "result"),
        (r.route_after_confirm, st(draft={"confirm": "change"}), "extract_details"),
        (r.route_after_confirm, st(draft={"confirm": "unclear"}), "reask"),
        (r.route_after_confirm, st(**HANDOFF), "handoff"),
        (r.route_after_reask, st(), "__gate__"),
        (r.route_after_reask, st(**HANDOFF), "handoff"),
        (r.route_after_execute, st(draft={"status": "done"}), "result"),
        (r.route_after_execute, st(draft={"confirm": "expired"}), "check_and_quote"),
        (r.route_after_execute, st(draft={"status": "unavailable"}), "__end__"),
        (r.route_after_execute, st(**HANDOFF), "handoff"),
        (r.route_after_ask, st(), "__end__"),
        (r.route_after_ask, st(**HANDOFF), "handoff"),
    ],
)
def test_ac18_every_transition_is_decided_by_code(router: Any, state: Any, expected: str) -> None:
    assert router(state) == expected


def test_ac18_edges_cover_every_router_target() -> None:
    for node, (_router, targets) in r.EDGES.items():
        assert node in r.NODES and set(targets) <= {
            *r.NODES,
            "handoff",
            "__end__",
            "__gate__",
            "__replan__",
        }, node
    assert set(r.NODES) - set(r.EDGES) == {"result"}  # result always ends the turn


def test_build_reservation_graph_has_every_step() -> None:
    nodes = set(r.build_reservation_graph().get_graph().nodes)
    assert {*r.NODES, "handoff"} <= nodes


# --------------------------------------------------------------------------- details (BR-51)


def test_br51_weekend_words_win_over_the_models_arithmetic() -> None:
    got = ExtractedDetails(
        check_in_text="this weekend", check_in="2027-01-09", room_type="Deluxe", adults=2
    )
    draft = r.apply_details({"task": "book"}, got, TODAY)
    assert (draft["check_in"], draft["check_out"]) == ("2027-01-08", "2027-01-10")
    assert draft["room_type"] == "Deluxe" and draft["adults"] == 2


def test_br51_iso_fallback_and_nights() -> None:
    got = ExtractedDetails(check_in="2027-01-12", nights_text="3 nights")
    draft = r.apply_details({"task": "book"}, got, TODAY)
    assert (draft["check_in"], draft["check_out"]) == ("2027-01-12", "2027-01-15")
    later = r.apply_details(draft, ExtractedDetails(nights_text="actually 2 nights"), TODAY)
    assert later["check_out"] == "2027-01-14"


def test_change_and_extend_dates_are_the_new_ones() -> None:
    got = ExtractedDetails(check_in_text="next friday", room_type="Suite", reference="hf-12")
    change = r.apply_details({"task": "change"}, got, TODAY)
    assert change["new_check_in"] == "2027-01-15" and change["new_room_type"] == "Suite"
    assert change["reference"] == "HF-12" and "check_in" not in change
    ext = r.apply_details({"task": "extend"}, ExtractedDetails(nights_text="2 more nights"), TODAY)
    assert ext["extra_nights"] == 2


def test_extras_merge_and_remove() -> None:
    d = r.apply_details(
        {"task": "book", "extras": [{"extra": "breakfast", "count": None}]},
        ExtractedDetails(extras=[ExtraAsk(extra="extra_bed", count=1)], remove_extras=["Spa"]),
        TODAY,
    )
    assert d["extras"] == [
        {"extra": "breakfast", "count": None},
        {"extra": "extra_bed", "count": 1},
    ]
    assert d["remove_extras"] == ["spa"]


@pytest.mark.parametrize(
    ("draft", "missing"),
    [
        ({"task": "book"}, ["check_in", "check_out", "room_type", "adults", "guest_name", "phone"]),
        (
            {
                "task": "book",
                "check_in": "x",
                "check_out": "y",
                "room_type": "Deluxe",
                "adults": 2,
                "guest_name": "A",
                "phone": "1",
            },
            [],
        ),
        ({"task": "cancel", "reference": "HF-1"}, ["phone"]),
        ({"task": "change", "reference": "HF-1", "phone": "1"}, ["what_to_change"]),
        ({"task": "change", "reference": "HF-1", "phone": "1", "new_room_type": "Suite"}, []),
        ({"task": "extend", "reference": "HF-1", "phone": "1"}, ["new_check_out"]),
        ({"task": "extend", "reference": "HF-1", "phone": "1", "extra_nights": 1}, []),
        ({"task": "add_extras", "reference": "HF-1", "phone": "1"}, ["extras"]),
        ({"task": "lookup"}, ["reference", "phone"]),
    ],
)
def test_br16_br21_missing_fields(draft: dict[str, Any], missing: list[str]) -> None:
    assert r.missing_for(draft) == missing


BOOKING = {
    "reference": "HF-1",
    "check_in": "2027-01-08",
    "check_out": "2027-01-10",
    "extras": [{"extra": "breakfast", "count": 2}, {"extra": "airport_pickup", "count": 1}],
}


def test_build_tool_args_for_every_task() -> None:
    who = {"reference": "HF-1", "phone": "+919876543210"}
    name, raw = r.build_tool_args(
        {
            "task": "book",
            "guest_name": "A",
            "phone": "9",
            "room_type": "Deluxe",
            "check_in": "2027-01-08",
            "check_out": "2027-01-10",
            "adults": 2,
            "extras": [{"extra": "breakfast", "count": None}],
        }
    )
    assert name == "propose_booking"
    assert raw["extras"] == [{"extra": "breakfast"}] and raw["children"] == 0
    assert r.build_tool_args({"task": "cancel", **who}) == ("propose_cancel", who)
    assert r.build_tool_args({"task": "extend", **who, "extra_nights": 2, "booking": BOOKING}) == (
        "propose_extend",
        {**who, "new_check_out": "2027-01-12"},
    )
    # A new check-in alone keeps the stay's length.
    _, change = r.build_tool_args(
        {"task": "change", **who, "new_check_in": "2027-01-15", "booking": BOOKING}
    )
    assert (change["new_check_in"], change["new_check_out"]) == ("2027-01-15", "2027-01-17")
    # Adding extras sends the full new list (BR-72); removing drops one.
    _, add = r.build_tool_args(
        {"task": "add_extras", **who, "extras": [{"extra": "extra_bed"}], "booking": BOOKING}
    )
    assert add["extras"] == [*BOOKING["extras"], {"extra": "extra_bed"}]
    _, rm = r.build_tool_args(
        {"task": "change", **who, "remove_extras": ["airport_pickup"], "booking": BOOKING}
    )
    assert rm["extras"] == [{"extra": "breakfast", "count": 2}]


@pytest.mark.parametrize(
    ("text", "decision"),
    [
        ("yes", "yes"),
        ("Yes please!", "yes"),
        ("ok", "yes"),
        ("go ahead", "yes"),
        ("no", "no"),
        ("No thanks", "no"),
        ("never mind", "no"),
        ("yes but make it 3 nights", "unclear"),
        ("what about breakfast?", "unclear"),
    ],
)
def test_br20_plain_confirmations_are_read_by_code(text: str, decision: str) -> None:
    assert r.read_confirmation(text) == decision


def test_br20_confirm_gate_interrupts_before_anything_else() -> None:
    """§5.8: LangGraph re-runs the node from its start on resume, so the interrupt() call must
    come before any side effect: only reading state may precede it."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(r.confirm_gate)))
    body = [n for n in tree.body[0].body if not isinstance(n, ast.Expr)]  # type: ignore[attr-defined]
    first_two = [ast.unparse(n) for n in body[:2]]
    assert first_two[0].startswith("pending = state.get(")
    assert "interrupt(" in first_two[1]


def test_br20_only_execute_calls_a_write_tool() -> None:
    for name, fn in r.NODES.items():
        src = inspect.getsource(fn)
        calls_write = (
            any(f'"{w}"' in src or f"'{w}'" in src for w in r.WRITE_TOOLS)
            or 'pending["action"]' in src
        )
        assert calls_write == (name == "execute"), name


# --------------------------------------------------------------------------- phrasing (BR-71)

DRAFT = "Please confirm: Deluxe, Fri 8 Jan 2027 to Sun 10 Jan 2027. Total: ₹8,800.00."


@pytest.mark.parametrize(
    ("phrased", "kept"),
    [
        ("Shall I book the Deluxe, Fri 8 Jan 2027 to Sun 10 Jan 2027, ₹8,800.00 in all?", True),
        ("Deluxe from Fri 8 Jan 2027 to Sun 10 Jan 2027?", False),  # dropped the total
        # Added a price the code never quoted (security review, Day 4): rejected too.
        ("Deluxe, Fri 8 Jan 2027 to Sun 10 Jan 2027, ₹8,800.00, or ₹7,000.00 today only!", False),
        ("Booked! Deluxe, Fri 8 Jan 2027 to Sun 10 Jan 2027, ₹8,800.00.", False),  # unbacked claim
        # Echoed a prompt variable under the read-back (NIM run, 15 Dec): rejected.
        ("Deluxe, Fri 8 Jan 2027 to Sun 10 Jan 2027, ₹8,800.00?\n\nlanguage: en", False),
    ],
)
def test_phrasing_may_reword_but_never_change_facts(
    phrased: str, kept: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import uuid

    from hotelflow.agents.state import GuestDeps
    from hotelflow.llm.gateway import LLMGateway
    from hotelflow.tools.context import ToolContext
    from tests.fakes import ScriptedLLM, completion

    monkeypatch.setenv("RESERVATION_PHRASING", "llm")
    monkeypatch.setattr(r, "_hotel_name", lambda _deps: "Sunrise Inn")
    deps = GuestDeps(
        ctx=ToolContext(hotel_id=uuid.uuid4(), role="guest"),  # type: ignore[arg-type]
        gateway=LLMGateway(
            provider="groq",
            model="fake",
            client=ScriptedLLM([completion(json.dumps({"message": phrased}))]),
            max_retries=0,
        ),
    )
    text, _ = r.say(st(messages=[{"role": "user", "content": "book"}]), deps, "read_back", DRAFT)  # type: ignore[arg-type]
    assert text == (phrased if kept else DRAFT)


def test_claim_check_sees_only_this_turns_writes() -> None:
    """A booking made two turns ago doesn't let a later reply claim a new one."""
    state = st(
        messages=[
            {"role": "user", "content": "book"},
            {"role": "assistant", "content": "read-back"},
            {"role": "user", "content": "yes"},
            {"role": "assistant", "content": "booked"},
            {"role": "user", "content": "cancel it"},
        ],
        tool_log=[{"tool": "create_booking", "ok": True, "turn": 2}],
    )
    assert r.turn_number(state) == 3  # type: ignore[arg-type]
    assert r.this_turn_log(state) == []  # type: ignore[arg-type]


def test_not_verified_at_propose_counts_as_an_identity_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BR-21/22: details that stop matching after verify_identity count too; 3 → hand-off."""
    import uuid

    from hotelflow.agents.state import GuestDeps
    from hotelflow.tools.context import ToolContext
    from hotelflow.tools.contracts import ToolError

    monkeypatch.setenv("RESERVATION_PHRASING", "template")
    deps = GuestDeps(ctx=ToolContext(hotel_id=uuid.uuid4(), role="guest"))  # type: ignore[arg-type]
    err = ToolError(code="not_verified", message="x")
    first = r._on_error(st(draft={"task": "cancel"}), deps, err, {"tool": "propose_cancel"})  # type: ignore[arg-type]
    assert first["failed_identity_checks"] == 1
    assert first["task_results"]["t1"]["reply"] == r.NOT_VERIFIED_MESSAGE
    third = r._on_error(
        st(draft={"task": "cancel"}, failed_identity_checks=2),  # type: ignore[arg-type]
        deps,
        err,
        {"tool": "propose_cancel"},
    )
    assert third["handoff"]["reason"] == "identity_check_failed"


# ---- masked phone and validation errors (owner, 15 Dec; BR-21, BR-40, SEC-08) ----------------

FULL = {
    "task": "book",
    "phone": "+91 98765 43210",
    "guest_name": "Asha Rao",
    "check_in": "2027-01-08",
    "check_out": "2027-01-10",
    "room_type": "Suite",
    "adults": 2,
}


@pytest.mark.parametrize("value", ["••••••3210", "******3210", "xxxxxx3210", "+91 ••••• 43210"])
def test_a_masked_phone_is_never_taken_as_the_guests_phone(value: str) -> None:
    kept = r.apply_details(dict(FULL), ExtractedDetails(phone=value), TODAY)
    assert kept["phone"] == FULL["phone"]
    fresh = r.apply_details({"task": "book"}, ExtractedDetails(phone=value), TODAY)
    assert "phone" not in fresh and "phone" in r.missing_for(fresh)


def test_the_last_digits_of_the_masked_phone_are_not_a_new_phone() -> None:
    """Nemotron copied "3210" from the masked read-back (15 Dec run)."""
    kept = r.apply_details(dict(FULL), ExtractedDetails(phone="3210"), TODAY)
    assert kept["phone"] == FULL["phone"]


def test_a_real_new_phone_still_replaces_the_old_one() -> None:
    new = r.apply_details(dict(FULL), ExtractedDetails(phone="+91 91234 56789"), TODAY)
    assert new["phone"] == "+91 91234 56789"


def _deps() -> Any:
    import uuid

    from hotelflow.agents.state import GuestDeps
    from hotelflow.tools.context import ToolContext

    return GuestDeps(ctx=ToolContext(hotel_id=uuid.uuid4(), role="guest"))  # type: ignore[arg-type]


def test_a_validation_error_never_reaches_the_guest(monkeypatch: pytest.MonkeyPatch) -> None:
    from hotelflow.tools.contracts import ToolError

    monkeypatch.setenv("RESERVATION_PHRASING", "template")
    raw = "phone: Value error, That phone number doesn't look valid."
    err = ToolError(code="invalid_request", message=raw)
    out = r._on_error(st(draft=dict(FULL)), _deps(), err, {"tool": "propose_booking"})  # type: ignore[arg-type]
    reply = out["task_results"]["t1"]["reply"]
    assert "Value error" not in reply and "phone:" not in reply
    assert "phone number" in reply  # asks for it again
    assert "phone" not in out["draft"] and out["missing_fields"] == ["phone"]
    assert out["clarifications_in_a_row"] == 1


def test_an_unparsable_validation_error_still_becomes_a_question(monkeypatch) -> None:
    from hotelflow.tools.contracts import ToolError

    monkeypatch.setenv("RESERVATION_PHRASING", "template")
    err = ToolError(code="invalid_request", message="extras.0.count: Input should be <= 10")
    out = r._on_error(st(draft=dict(FULL)), _deps(), err, {"tool": "propose_booking"})  # type: ignore[arg-type]
    reply = out["task_results"]["t1"]["reply"]
    assert "Input should" not in reply and "extras.0" not in reply
    assert reply.endswith("?")


def test_repeated_validation_errors_count_toward_the_clarification_hand_off(monkeypatch) -> None:
    from hotelflow.tools.contracts import ToolError

    monkeypatch.setenv("RESERVATION_PHRASING", "template")
    err = ToolError(code="invalid_request", message="phone: Value error, bad")
    state = st(draft=dict(FULL), clarifications_in_a_row=r.MAX_CLARIFICATIONS - 1)
    out = r._on_error(state, _deps(), err, {"tool": "propose_booking"})  # type: ignore[arg-type]
    assert out["handoff"]["reason"] == "clarification_loop"


def test_dates_only_offered_by_the_assistant_are_not_taken() -> None:
    """BR-51 (NIM run 15 Dec, book_not_available_then_alternative): after "no Deluxe, a Suite is
    free; nearest dates Sun 10 Jan …", the guest said "Okay, the Suite then." and the model
    also returned the offered Sunday. Dates must come from the guest's own words."""
    draft = {"task": "book", "check_in": "2027-01-08", "check_out": "2027-01-10"}
    got = ExtractedDetails(
        room_type="Suite", check_in_text="Sun 10 Jan 2027", check_in="2027-01-10", nights_text="2"
    )
    new = r.apply_details(draft, got, TODAY, said="Okay, the Suite then.")
    assert (new["check_in"], new["check_out"]) == ("2027-01-08", "2027-01-10")
    assert new["room_type"] == "Suite"
    iso_only = ExtractedDetails(room_type="Suite", check_in="2027-01-10", check_out="2027-01-12")
    new = r.apply_details(draft, iso_only, TODAY, said="Okay, the Suite then.")
    assert (new["check_in"], new["check_out"]) == ("2027-01-08", "2027-01-10")


def test_dates_the_guest_says_still_change_the_draft() -> None:
    draft = {"task": "book", "check_in": "2027-01-08", "check_out": "2027-01-10"}
    got = ExtractedDetails(check_in_text="next friday", nights_text="for 2 nights")
    new = r.apply_details(draft, got, TODAY, said="Make it next Friday for 2 nights")
    assert (new["check_in"], new["check_out"]) == ("2027-01-15", "2027-01-17")


OFFER = (
    "No Deluxe rooms are free for those dates.\n"
    "Nearest dates with a room free:\n"
    "- Sun 10 Jan 2027 to Tue 12 Jan 2027\n"
    "Would one of these work for you?"
)


def test_offered_stays_are_read_from_the_assistants_text() -> None:
    assert r.offered_stays(OFFER) == {(date(2027, 1, 10), date(2027, 1, 12))}
    assert r.offered_stays("Hello") == set()


@pytest.mark.parametrize("said", ["ok, those dates work", "yes, that's fine"])
def test_br33_accepting_offered_dates_takes_them(said: str) -> None:
    """Owner, 16 Dec: an acceptance without date words may take the dates the assistant offered
    in its LAST message (BR-33 nearest dates); the read-back still asks for a yes (BR-20)."""
    draft = {
        "task": "book",
        "room_type": "Deluxe",
        "check_in": "2027-01-08",
        "check_out": "2027-01-10",
    }
    got = ExtractedDetails(check_in="2027-01-10", check_out="2027-01-12")
    offered = r.offered_stays(OFFER)
    new = r.apply_details(draft, got, TODAY, said=said, offered=offered)
    assert (new["check_in"], new["check_out"]) == ("2027-01-10", "2027-01-12")
    # Not offered in the last message: still ignored.
    other = ExtractedDetails(check_in="2027-01-11", check_out="2027-01-13")
    new = r.apply_details(draft, other, TODAY, said=said, offered=offered)
    assert (new["check_in"], new["check_out"]) == ("2027-01-08", "2027-01-10")
    # Nothing offered (an older message's dates don't count): ignored.
    new = r.apply_details(draft, got, TODAY, said=said, offered=set())
    assert (new["check_in"], new["check_out"]) == ("2027-01-08", "2027-01-10")


def test_br33_picking_another_room_type_keeps_the_asked_dates() -> None:
    """Nearest dates are offered for the same room type (BR-33): "the Suite then" is not an
    acceptance of them (NIM run, 15 Dec)."""
    draft = {
        "task": "book",
        "room_type": "Deluxe",
        "check_in": "2027-01-08",
        "check_out": "2027-01-10",
    }
    got = ExtractedDetails(room_type="Suite", check_in="2027-01-10", check_out="2027-01-12")
    new = r.apply_details(
        draft, got, TODAY, said="Okay, the Suite then.", offered=r.offered_stays(OFFER)
    )
    assert (new["check_in"], new["check_out"], new["room_type"]) == (
        "2027-01-08",
        "2027-01-10",
        "Suite",
    )
