"""Read-back and result wording built from tool results only (BR-20, BR-51, BR-72..BR-74).

These texts are the **facts** the guest must see before and after a write. They are built by
code from the quote or booking summary, never by the model, so every date, extra, price and
total is exactly what the database said:

* a read-back shows exact dates with weekdays (BR-51: relative dates are always read back),
  the party, each extra with its count and price, and the total (BR-73);
* a change or extension read-back shows the new total next to the old one and names every
  extra that was dropped because the hotel no longer offers it (``dropped_extras``, BR-72/74);
* a result text repeats the stored booking (reference, dates, extras, total) after the write.

The reservation workflow may ask the LLM to phrase them more naturally, but the phrased text is
only used when it still contains every fact token from :func:`fact_tokens` (agents/reservation).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from hotelflow.tools.contracts import (
    BookingSummary,
    CancelQuote,
    ChangeQuote,
    DroppedExtra,
    ExtraLine,
    PriceQuote,
)

CONFIRM_QUESTION = "Shall I go ahead? Please reply yes or no, or tell me what to change."


def money(amount: Decimal) -> str:
    """INR with two decimals and thousands separators, from a Decimal (never a float)."""
    return f"₹{amount:,.2f}"


def day(d: date) -> str:
    """``Fri 8 Jan 2027``: an exact date with its weekday (BR-51)."""
    return f"{d:%a} {d.day} {d:%b %Y}"


def stay(check_in: date, check_out: date, nights: int) -> str:
    return f"{day(check_in)} to {day(check_out)} ({nights} night{'s' if nights != 1 else ''})"


def party(adults: int, children: int) -> str:
    text = f"{adults} adult{'s' if adults != 1 else ''}"
    if children:
        text += f", {children} child{'ren' if children != 1 else ''}"
    return text


def extra_line(line: ExtraLine) -> str:
    """One extra with how it is counted and its price (BR-73)."""
    if line.unit == "per_stay":
        how = f"{line.count} × {money(line.unit_price)}"
    elif line.unit == "per_night":
        how = f"{line.count} × {line.nights} night(s) × {money(line.unit_price)}"
    else:
        guests = f"{line.count} guest{'s' if line.count != 1 else ''}"
        how = f"{guests} × {line.nights} night(s) × {money(line.unit_price)}"
    return f"{line.name}: {how} = {money(line.total_price)}"


def _extras(lines: Sequence[ExtraLine]) -> list[str]:
    return [f"- {extra_line(line)}" for line in lines]


def _dropped(dropped: Sequence[DroppedExtra]) -> list[str]:
    if not dropped:
        return []
    names = ", ".join(d.name for d in dropped)
    verb = "is" if len(dropped) == 1 else "are"
    return [
        f"- Note: {names} {verb} no longer offered by the hotel, so it is not in the new total."
    ]


def _times(checkin: time | None, checkout: time | None) -> list[str]:
    if checkin is None or checkout is None:
        return []
    return [f"- Check-in from {checkin:%H:%M}, checkout by {checkout:%H:%M}"]


# --------------------------------------------------------------------------- read-backs


def phone_ending(phone: str) -> str:
    """The guest's phone in chat: last 4 digits only (owner QA, 16 Dec; SEC-08 style)."""
    digits = re.sub(r"\D", "", phone)
    return f"phone ending {digits[-4:]}" if digits else "phone"


# A phone number in text, with the word before it ("phone 98765 43210", "my number is ...").
_PHONE_IN_TEXT = re.compile(
    r"(?:\b(?:phone|mobile|number|tel)(?: number)?(?: is)?:?\s*)?"
    r"(?<![\w-])\+?\(?\d(?:[ .\-()]{0,2}\d){9,}\)?(?![\w-])",
    re.IGNORECASE,
)


def hide_phones(text: str) -> str:
    """Every phone number in a code-built chat text as "phone ending 3210" (owner QA, 16 Dec).

    For texts that repeat the guest's own words back (a skipped or deferred task's goal)."""

    def repl(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group())
        return phone_ending(digits) if len(digits) >= 10 else m.group()

    return _PHONE_IN_TEXT.sub(repl, text)


def booking_read_back(
    quote: PriceQuote,
    *,
    guest_name: str,
    phone: str,
    email: str | None = None,
    checkin_time: time | None = None,
    checkout_time: time | None = None,
) -> str:
    lines = [
        "Please check these booking details:",
        f"- {quote.room_type} room, "
        f"{stay(quote.check_in_date, quote.check_out_date, quote.nights)}",
        *_times(checkin_time, checkout_time),
        f"- {party(quote.adults, quote.children)}",
        f"- Guest: {guest_name}, {phone_ending(phone)}" + (f", email {email}" if email else ""),
        f"- Room: {quote.nights} night(s) × {money(quote.nightly_price)} = "
        f"{money(quote.room_total)}",
        *_extras(quote.extras),
        f"- Total: {money(quote.price_total)}, paid at the hotel",
        CONFIRM_QUESTION,
    ]
    return "\n".join(lines)


def change_read_back(quote: ChangeQuote) -> str:
    """BR-30 / BR-72 read-back: new stay, re-priced extras, new vs old total, dropped extras."""
    room = "same room" if quote.same_room else f"room {quote.room_number}"
    lines = [
        f"Please check this change to booking {quote.reference}:",
        f"- New stay: {quote.room_type} ({room}), "
        f"{stay(quote.check_in_date, quote.check_out_date, quote.nights)}",
        f"- Room: {money(quote.room_total)}",
        *_extras(quote.extras),
        *_dropped(quote.dropped_extras),
        f"- New total: {money(quote.price_total)} (was {money(quote.previous_price_total)})",
        CONFIRM_QUESTION,
    ]
    return "\n".join(lines)


def extend_read_back(quote: ChangeQuote) -> str:
    """BR-31: the extension is a new booking linked to the current one."""
    room = "the same room" if quote.same_room else f"room {quote.room_number}"
    lines = [
        f"Please check this extension of booking {quote.reference}:",
        f"- Extra nights: {quote.room_type} in {room}, "
        f"{stay(quote.check_in_date, quote.check_out_date, quote.nights)}",
        f"- Room: {money(quote.room_total)}",
        *_extras(quote.extras),
        *_dropped(quote.dropped_extras),
        f"- Total for the extension: {money(quote.price_total)} "
        f"(booking {quote.reference} stays as it is, {money(quote.previous_price_total)})",
        CONFIRM_QUESTION,
    ]
    return "\n".join(lines)


def cancel_read_back(quote: CancelQuote, tz: str) -> str:
    deadline = quote.cancel_deadline.astimezone(ZoneInfo(tz))
    lines = [
        f"Please confirm you want to cancel booking {quote.reference}:",
        f"- Stay: {day(quote.check_in_date)} to {day(quote.check_out_date)}",
        f"- Free cancellation until {day(deadline.date())} {deadline:%H:%M} (hotel time)",
        "Shall I cancel it? Please reply yes or no.",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- results


def _booking_lines(b: BookingSummary) -> list[str]:
    return [
        f"- {b.room_type} room {b.room_number}, "
        f"{stay(b.check_in_date, b.check_out_date, b.nights)}",
        f"- {party(b.adults, b.children)}",
        *_extras(b.extras),
        f"- Total: {money(b.price_total)}, paid at the hotel",
    ]


def created_text(b: BookingSummary) -> str:
    return "\n".join([f"Your booking is confirmed. Reference: {b.reference}.", *_booking_lines(b)])


def changed_text(b: BookingSummary, previous_total: Decimal | None = None) -> str:
    lines = [f"Booking {b.reference} has been changed.", *_booking_lines(b)]
    if previous_total is not None:
        lines[-1] += f" (was {money(previous_total)})"
    return "\n".join(lines)


def extended_text(b: BookingSummary) -> str:
    return "\n".join(
        [
            f"Your stay has been extended. New booking {b.reference}"
            f" follows booking {b.extends_reference}.",
            *_booking_lines(b),
        ]
    )


def cancelled_text(b: BookingSummary) -> str:
    return (
        f"Booking {b.reference} ({day(b.check_in_date)} to {day(b.check_out_date)}) "
        "has been cancelled."
    )


def lookup_text(b: BookingSummary, tz: str) -> str:
    deadline: datetime = b.cancel_deadline.astimezone(ZoneInfo(tz))
    return "\n".join(
        [
            f"Here is booking {b.reference} (status: {b.status}):",
            *_booking_lines(b),
            f"- Free cancellation until {day(deadline.date())} {deadline:%H:%M} (hotel time)",
        ]
    )


# --------------------------------------------------------------------------- fact check

_TOKENS = re.compile(r"₹[\d,]+\.\d{2}|HF-\d+|\b\d{1,2} [A-Z][a-z]{2} \d{4}\b")


def fact_tokens(text: str) -> set[str]:
    """Amounts, references and exact dates in a code-built text. A phrased version of the text
    must contain all of them, or the workflow keeps the code-built text."""
    return set(_TOKENS.findall(text))
