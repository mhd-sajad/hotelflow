"""SEC-08: phone numbers are masked in traces and tool logs; dates and times are not."""

from __future__ import annotations

import json
import uuid

import pytest

from hotelflow.guards.pii import mask_phone_numbers
from hotelflow.llm import tracing


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("call me on 9876543210", "call me on ***3210"),
        ("+91 98765 43210 please", "***3210 please"),
        ("my number is 098765-43210.", "my number is ***3210."),
        ("+91-98765-43210", "***3210"),
        ("98765.43210", "***3210"),  # formats normalize_phone accepts (security review, Day 4)
        ("call (98765) 43210 now", "call ***3210 now"),
        ("+91 (987) 654 3210", "***3210"),
    ],
)
def test_phone_numbers_keep_last_four_digits(text, expected):
    assert mask_phone_numbers(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "check in 2027-01-04, out 2027-01-06",
        "breakfast 7:00 to 10:30",
        "2 night(s) × ₹450.00 = ₹1,800.00 (total ₹8,800.00)",
        "HF-123456",
        "room 101",
        "cde06d13-8608-4954-a8a9-cefdc78a70eb",
        "c7696984-9632-45b8-89ea-e16e17d858d4",
        "4f1e0123-4567-8901-2345-678901234567",
    ],
)
def test_dates_times_and_references_are_left_alone(text):
    assert mask_phone_numbers(text) == text


def test_nested_structures_are_masked():
    data = {"messages": [{"role": "user", "content": "9876543210"}], "n": 3}
    assert mask_phone_numbers(data) == {
        "messages": [{"role": "user", "content": "***3210"}],
        "n": 3,
    }


def test_traces_never_carry_a_full_phone_number(spans):
    with tracing.trace_turn("t", tracing.TraceScope(uuid.uuid4()), input={"q": "ring 9876543210"}):
        with tracing.observe("obs", "span", input=[{"content": "9876543210"}]) as obs:
            obs.update(output="booked for +91 98765 43210")
    tracing.flush()
    dumped = json.dumps([dict(s.attributes) for s in spans.get_finished_spans()])
    assert "9876543210" not in dumped and "98765 43210" not in dumped
    assert "***3210" in dumped
