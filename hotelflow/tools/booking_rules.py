"""Pure booking rules: date maths, pricing, cutoffs, phone and reference format.

No database here, so every rule is unit-tested directly (tests/unit/test_booking_rules.py).
Rule IDs refer to SPEC §3.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from zoneinfo import ZoneInfo

ACTIVE_STATUSES = ("confirmed", "checked_in")  # BR-11, BR-12
MONEY = Decimal("0.01")


class BookingRuleError(ValueError):
    """A broken booking rule. Converted to a typed ``BookingError`` before it reaches the LLM."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class HotelRules:
    """The hotel settings the booking rules need (BR-02, BR-04, BR-15, BR-32)."""

    timezone: str
    checkin_time: time
    checkout_time: time
    max_advance_days: int
    cancel_cutoff_h: int

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def hotel_today(now: datetime, rules: HotelRules) -> date:
    """Today's date in the hotel's time zone (BR-04, BR-51)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(rules.tz).date()


def nights(check_in: date, check_out: date) -> int:
    """Number of nights; at least 1 (BR-13)."""
    n = (check_out - check_in).days
    if n < 1:
        raise BookingRuleError("min_stay", "The stay must be at least 1 night.")
    return n


def stay_range(check_in: date, check_out: date, rules: HotelRules) -> tuple[datetime, datetime]:
    """BR-10: ``[arrival at check-in time, departure at checkout time)`` as UTC instants."""
    nights(check_in, check_out)
    tz = rules.tz
    start = datetime.combine(check_in, rules.checkin_time, tzinfo=tz).astimezone(UTC)
    end = datetime.combine(check_out, rules.checkout_time, tzinfo=tz).astimezone(UTC)
    return start, end


def local_dates(start_at: datetime, end_at: datetime, rules: HotelRules) -> tuple[date, date]:
    """Inverse of :func:`stay_range`: arrival and departure dates in hotel time."""
    tz = rules.tz
    return start_at.astimezone(tz).date(), end_at.astimezone(tz).date()


def price_total(nightly_price: Decimal, n_nights: int) -> Decimal:
    """BR-13: nights x nightly price, INR, two decimals, never floats."""
    if not isinstance(nightly_price, Decimal):
        raise TypeError("nightly_price must be a Decimal (CLAUDE.md §5.8)")
    if n_nights < 1:
        raise BookingRuleError("min_stay", "The stay must be at least 1 night.")
    return (nightly_price * n_nights).quantize(MONEY, rounding=ROUND_HALF_UP)


ExtraUnit = Literal["per_stay", "per_night", "per_guest_per_night"]
EXTRA_UNITS: tuple[ExtraUnit, ...] = ("per_stay", "per_night", "per_guest_per_night")


def extra_units(unit: ExtraUnit, count: int, n_nights: int) -> int:
    """BR-70: how many units of an extra are billed.

    ``count`` is how many of the item (``per_stay``, ``per_night``) or how many guests
    (``per_guest_per_night``) it is for. ``per_stay`` is charged once per item for the whole
    stay; the other two are charged for every night.
    """
    if count < 1:
        raise BookingRuleError("invalid_request", "An extra needs a quantity of at least 1.")
    if n_nights < 1:
        raise BookingRuleError("min_stay", "The stay must be at least 1 night.")
    if unit == "per_stay":
        return count
    if unit in ("per_night", "per_guest_per_night"):
        return count * n_nights
    raise ValueError(f"unknown extra unit {unit!r}")


def extra_total(unit_price: Decimal, units: int) -> Decimal:
    """BR-73: unit price x billed units, INR, two decimals, never floats."""
    if not isinstance(unit_price, Decimal):
        raise TypeError("unit_price must be a Decimal (CLAUDE.md §5.8)")
    return (unit_price * units).quantize(MONEY, rounding=ROUND_HALF_UP)


def validate_stay_dates(check_in: date, check_out: date, today: date, rules: HotelRules) -> int:
    """Check a requested stay against BR-13 and BR-15. Returns the number of nights."""
    if check_in < today:
        raise BookingRuleError("past_date", "The check-in date is in the past.")
    n = nights(check_in, check_out)
    if (check_in - today).days > rules.max_advance_days:
        raise BookingRuleError(
            "too_far_ahead",
            f"Bookings can be made up to {rules.max_advance_days} days ahead.",
        )
    return n


def fits_party(capacity_adults: int, capacity_children: int, adults: int, children: int) -> bool:
    """BR-14: does one room of this type hold the party?"""
    return adults <= capacity_adults and children <= capacity_children


def cancel_deadline(start_at: datetime, rules: HotelRules) -> datetime:
    """BR-32: last moment the agent may cancel (cutoff hours before check-in)."""
    return start_at - timedelta(hours=rules.cancel_cutoff_h)


def can_cancel(now: datetime, start_at: datetime, rules: HotelRules) -> bool:
    """BR-32: cancel allowed *up to* the cutoff, inclusive."""
    return now <= cancel_deadline(start_at, rules)


_PHONE_STRIP = re.compile(r"[\s\-().]")


def normalize_phone(raw: str) -> str:
    """Normalise a phone number to ``+<digits>`` so BR-21 compares like with like.

    Bare 10-digit numbers (and ``0`` + 10 digits) are taken as Indian (+91), the demo market.
    """
    s = _PHONE_STRIP.sub("", raw.strip())
    if s.startswith("00"):
        s = "+" + s[2:]
    if not re.fullmatch(r"\+?\d+", s):
        raise BookingRuleError("invalid_phone", "That phone number doesn't look valid.")
    digits = s.lstrip("+")
    if not s.startswith("+"):
        if len(digits) == 10:
            digits = "91" + digits
        elif len(digits) == 11 and digits.startswith("0"):
            digits = "91" + digits[1:]
    if not 8 <= len(digits) <= 15:
        raise BookingRuleError("invalid_phone", "That phone number doesn't look valid.")
    return "+" + digits


def mask_phone(phone: str) -> str:
    """SEC-08: show only the last 4 digits (for logs, audit rows and manager lists)."""
    digits = re.sub(r"\D", "", phone)
    return "•" * max(len(digits) - 4, 0) + digits[-4:]


REFERENCE_RE = re.compile(r"^HF-\d+$")


def new_reference() -> str:
    """BR-18: ``HF-<number>``. Random 6 digits; uniqueness per hotel is enforced by the DB."""
    return f"HF-{secrets.randbelow(900_000) + 100_000}"


def normalize_reference(raw: str) -> str:
    s = re.sub(r"\s+", "", raw.strip().upper())
    if re.fullmatch(r"HF\d+", s):
        s = "HF-" + s[2:]
    return s
