"""Owner's laptop QA, 16 Dec: unknown room type, phone in the read-back, the acknowledgement
after a finished booking."""

from __future__ import annotations

import pytest

from hotelflow.agents.reservation import check_room_type
from hotelflow.agents.responder import ACKNOWLEDGEMENT, GREETING, code_reply, empty_reply
from hotelflow.tools.readback import hide_phones, phone_ending

NAMES = ["Deluxe", "Suite"]


def test_unknown_room_type_is_cleared_and_named() -> None:
    out = check_room_type({"task": "book", "room_type": "Penthouse"}, NAMES)
    assert "room_type" not in out and out["unknown_room_type"] == "Penthouse"


@pytest.mark.parametrize("said", ["deluxe", "Deluxe room", "the DELUXE"])
def test_known_room_type_in_other_words_is_the_hotels_name(said: str) -> None:
    out = check_room_type({"task": "book", "room_type": said, "unknown_room_type": "x"}, NAMES)
    assert out["room_type"] == "Deluxe" and "unknown_room_type" not in out


def test_unknown_new_room_type_for_a_change() -> None:
    out = check_room_type({"task": "change", "new_room_type": "Villa"}, NAMES)
    assert "new_room_type" not in out and out["unknown_room_type"] == "Villa"


@pytest.mark.parametrize(
    ("phone", "shown"),
    [("98765 43210", "phone ending 3210"), ("+919876543210", "phone ending 3210"), ("", "phone")],
)
def test_phone_shows_last_four_digits(phone: str, shown: str) -> None:
    assert phone_ending(phone) == shown


def test_smalltalk_after_a_reply_is_an_acknowledgement_not_the_greeting() -> None:
    first = {"messages": [{"role": "user", "content": "hi"}]}
    later = {
        "messages": [
            {"role": "user", "content": "book"},
            {"role": "assistant", "content": "Your booking is confirmed."},
            {"role": "user", "content": "yes"},
        ]
    }
    assert empty_reply(first) == GREETING  # type: ignore[arg-type]
    assert empty_reply(later) == ACKNOWLEDGEMENT  # type: ignore[arg-type]
    assert code_reply([{"status": "smalltalk"}], ACKNOWLEDGEMENT) == ACKNOWLEDGEMENT


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("book a Deluxe for Asha Rao, phone 98765 43210", "for Asha Rao, phone ending 3210"),
        ("my number is +91 98765-43210, thanks", "my phone ending 3210, thanks"),
        ("Asha, 9876543210", "Asha, phone ending 3210"),
        (
            "from 2027-01-08 for 2 nights, ref HF-123456",
            "from 2027-01-08 for 2 nights, ref HF-123456",
        ),
    ],
)
def test_phones_in_repeated_goals_show_last_four_digits(text: str, shown: str) -> None:
    assert hide_phones(text).endswith(shown)


def test_skipped_task_reply_never_shows_the_full_phone() -> None:
    from hotelflow.agents.coordinator import skipped_reply

    task = {
        "agent": "reservation",
        "goal": "Book a Deluxe this weekend for Asha Rao, phone 98765 43210",
        "condition": "a city tour is offered",
    }
    for answer in ("no", "unknown"):
        text = skipped_reply(task, answer)
        assert "98765" not in text and "phone ending 3210" in text
