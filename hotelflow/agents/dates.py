"""Relative dates → exact dates, against the hotel's local date (BR-51). Pure code, no LLM.

``extract_details`` asks the model to copy the guest's date words (``check_in_text``,
``check_out_text``) as well as its own ISO reading. Code then resolves the words here; when they
match a known pattern, the code result wins over the model's arithmetic, so "this weekend" means
the same dates every time. Whatever the source, the exact dates are always read back before
anything is written.

Conventions (docs/decisions.md):

* "this weekend" = Friday to Sunday of the current week (2 nights). On a Saturday it is today to
  Sunday; on a Sunday, today to Monday. "next weekend" = the weekend after that.
* "<weekday>" / "this <weekday>" = the next such day from today (today if it is that day);
  "next <weekday>" = that day in the following week (at least 7 days ahead).
* "for N nights" / "N nights" gives the stay length; "a week" = 7 nights.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_NUMBERS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
_NUM = r"(\d{1,2}|" + "|".join(_NUMBERS) + r")"


def _num(text: str) -> int:
    return int(text) if text.isdigit() else _NUMBERS[text]


def weekend(today: date, *, next_: bool = False) -> tuple[date, date]:
    """(check-in, check-out) for "this weekend" / "next weekend"."""
    wd = today.weekday()  # Monday 0 … Sunday 6
    if wd == 5:  # Saturday
        start, end = today, today + timedelta(days=1)
    elif wd == 6:  # Sunday
        start, end = today, today + timedelta(days=1)
    else:
        start = today + timedelta(days=4 - wd)  # Friday of this week (today if Friday)
        end = start + timedelta(days=2)
    if next_:
        friday = today + timedelta(days=(4 - wd) % 7 or 7)
        if wd < 4:
            friday += timedelta(days=7)
        start, end = friday, friday + timedelta(days=2)
    return start, end


def resolve_day(text: str | None, today: date) -> date | None:
    """One date from guest words, or None if the words are not a pattern we know."""
    if not text:
        return None
    t = " ".join(text.lower().replace(",", " ").split())
    t = re.sub(r"^(on|from|arriving|arrive|check ?in|until|till|to|leaving)\s+", "", t)
    if t in ("today", "tonight", "this evening"):
        return today
    if t == "tomorrow":
        return today + timedelta(days=1)
    if t in ("day after tomorrow", "the day after tomorrow"):
        return today + timedelta(days=2)
    m = re.fullmatch(r"in " + _NUM + r" (day|days|week|weeks)", t)
    if m:
        n = _num(m.group(1))
        return today + timedelta(days=n * (7 if m.group(2).startswith("week") else 1))
    m = re.fullmatch(r"(this |next |coming |this coming )?(" + "|".join(WEEKDAYS) + ")", t)
    if m:
        target = WEEKDAYS.index(m.group(2))
        ahead = (target - today.weekday()) % 7
        if (m.group(1) or "").strip() == "next":
            ahead = ahead if ahead >= 7 else ahead + 7
            if ahead > 13:
                ahead -= 7
        return today + timedelta(days=ahead)
    return None


def resolve_nights(text: str | None) -> int | None:
    if not text:
        return None
    t = text.lower()
    m = re.search(_NUM + r" (?:more |extra |additional )?nights?\b", t)
    if m:
        return _num(m.group(1))
    if re.search(r"\b(a|one) week\b", t):
        return 7
    return None


def resolve_stay(
    check_in_text: str | None,
    check_out_text: str | None,
    nights_text: str | None,
    today: date,
) -> tuple[date | None, date | None]:
    """Exact (check-in, check-out) from the guest's words, as far as code can tell."""
    for words in (check_in_text, nights_text):
        if words and "weekend" in words.lower():
            start, end = weekend(today, next_="next" in words.lower())
            n = resolve_nights(nights_text)
            return start, (start + timedelta(days=n) if n else end)
    first = resolve_day(check_in_text, today)
    last = resolve_day(check_out_text, today)
    n = resolve_nights(nights_text) or resolve_nights(check_out_text)
    if first and not last and n:
        last = first + timedelta(days=n)
    return first, last
