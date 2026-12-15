"""BR-42/BR-43, AC-07: the summary's outcome and actions come from the tool-call log by code;
the model writes only what the guest wanted and the open items."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from hotelflow.agents import summary as sm


def call(tool: str, ok: bool = True, **result: Any) -> sm.LoggedCall:
    return sm.LoggedCall(tool=tool, ok=ok, args={}, result=result)


BOOKED = call(
    "create_booking",
    reference="HF-123456",
    room_type="Deluxe",
    check_in_date="2027-01-08",
    check_out_date="2027-01-10",
    nights=2,
    price_total="7000.00",
    status="confirmed",
)


@pytest.mark.parametrize(
    ("calls", "outcome"),
    [
        ([], "info"),
        ([call("check_availability"), call("get_price_quote")], "info"),
        ([BOOKED], "booked"),
        ([call("change_booking", reference="HF-1")], "changed"),
        ([call("extend_booking", reference="HF-1")], "changed"),
        ([call("cancel_booking", reference="HF-1")], "cancelled"),
        ([call("create_booking", ok=False)], "info"),  # a failed write did nothing
        ([BOOKED, call("cancel_booking", reference="HF-2")], "booked"),
        ([BOOKED, call("create_alert", alert_id="a")], "handed_off"),
    ],
)
def test_br43_outcome_comes_from_the_tool_log(calls: list[sm.LoggedCall], outcome: str) -> None:
    assert sm.outcome_from_log(calls) == outcome
    assert outcome in sm.OUTCOMES


def test_br43_actions_are_written_by_code_from_the_results() -> None:
    actions = sm.actions_from_log(
        [
            call("check_availability"),
            BOOKED,
            call("cancel_booking", ok=False, code="not_verified"),
            call("create_alert", alert_id="a"),
        ],
        alerts=["asked_for_human"],
    )
    assert actions == [
        "Booked HF-123456: Deluxe, 2027-01-08 to 2027-01-10 (2 nights), total ₹7,000.00",
        "Handed off to the manager (asked_for_human)",
    ]


def test_br42_summary_text_has_the_four_parts() -> None:
    text = sm.compose(
        wanted="A Deluxe room this weekend.",
        outcome="booked",
        actions=["Booked HF-123456: Deluxe"],
        open_items=["none"],
    )
    assert text.splitlines() == [
        "Guest wanted: A Deluxe room this weekend.",
        "Outcome: booked",
        "Actions: Booked HF-123456: Deluxe",
        "Open items: none",
    ]
    assert "Actions: none" in sm.compose("x", "info", [], [])


def test_sec02_summary_schema_has_only_the_models_two_fields() -> None:
    assert set(sm.SummaryText.model_json_schema()["properties"]) == {"wanted", "open_items"}
    with pytest.raises(ValidationError):
        sm.SummaryText.model_validate({"wanted": "x", "open_items": "y", "outcome": "booked"})


def test_br43_model_text_may_not_claim_an_action_the_log_lacks() -> None:
    assert sm.text_ok(sm.SummaryText(wanted="Asked about breakfast.", open_items="none"), [])
    claim = sm.SummaryText(wanted="A Deluxe room, which has been booked.", open_items="none")
    assert not sm.text_ok(claim, [])
    assert sm.text_ok(claim, [BOOKED])
    # A reference or amount the log does not have is a made-up fact.
    made_up = sm.SummaryText(wanted="Wanted HF-999999 changed.", open_items="Pay ₹500.00")
    assert not sm.text_ok(made_up, [BOOKED])


def test_sec08_phones_are_masked_in_the_model_text() -> None:
    out = sm.clean(sm.SummaryText(wanted="Call me on 98765 43210", open_items="none"))
    assert "98765 43210" not in out.wanted and "3210" in out.wanted
