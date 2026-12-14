"""BR-51: relative dates resolve against the hotel's local date, by code (agents/dates.py)."""

from __future__ import annotations

from datetime import date

import pytest

from hotelflow.agents import dates

MON = date(2027, 1, 4)  # tests/conftest.py TODAY, a Monday


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2027, 1, 4), (date(2027, 1, 8), date(2027, 1, 10))),  # Monday → Fri–Sun
        (date(2027, 1, 7), (date(2027, 1, 8), date(2027, 1, 10))),  # Thursday
        (date(2027, 1, 8), (date(2027, 1, 8), date(2027, 1, 10))),  # Friday → today–Sun
        (date(2027, 1, 9), (date(2027, 1, 9), date(2027, 1, 10))),  # Saturday → today–Sun
        (date(2027, 1, 10), (date(2027, 1, 10), date(2027, 1, 11))),  # Sunday → today–Mon
    ],
)
def test_br51_this_weekend(today: date, expected: tuple[date, date]) -> None:
    assert dates.weekend(today) == expected
    assert dates.resolve_stay("this weekend", None, None, today) == expected


@pytest.mark.parametrize("today", [date(2027, 1, d) for d in range(4, 11)])
def test_br51_next_weekend_is_a_friday_after_this_weekend(today: date) -> None:
    start, end = dates.weekend(today, next_=True)
    assert start.weekday() == 4 and (end - start).days == 2
    assert start > dates.weekend(today)[0]
    assert (start - today).days <= 13


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("today", MON),
        ("tonight", MON),
        ("tomorrow", date(2027, 1, 5)),
        ("the day after tomorrow", date(2027, 1, 6)),
        ("friday", date(2027, 1, 8)),
        ("this Friday", date(2027, 1, 8)),
        ("on friday", date(2027, 1, 8)),
        ("next friday", date(2027, 1, 15)),
        ("monday", MON),
        ("next monday", date(2027, 1, 11)),
        ("in 3 days", date(2027, 1, 7)),
        ("in two weeks", date(2027, 1, 18)),
        ("12 January", None),  # explicit dates: the model's ISO reading is used
        (None, None),
    ],
)
def test_br51_resolve_day(words: str | None, expected: date | None) -> None:
    assert dates.resolve_day(words, MON) == expected


def test_br51_nights_set_the_checkout() -> None:
    assert dates.resolve_stay("tomorrow", None, "for 3 nights", MON) == (
        date(2027, 1, 5),
        date(2027, 1, 8),
    )
    assert dates.resolve_stay("friday", None, "a week", MON) == (
        date(2027, 1, 8),
        date(2027, 1, 15),
    )
    assert dates.resolve_stay("this weekend", None, "just one night", MON) == (
        date(2027, 1, 8),
        date(2027, 1, 9),
    )
    assert dates.resolve_nights("two nights") == 2 and dates.resolve_nights("hello") is None
