"""Output guard (SPEC §9.5, CLAUDE.md §5.4): PII check and claim check on every reply.

* **PII:** a reply may contain only the guest's own phone numbers and email addresses (the ones
  in the conversation's draft or booking). Any other phone or email could be another guest's
  details, so the reply is rejected.
* **Claim check:** a reply must not say a booking was booked/confirmed, changed, extended or
  cancelled unless the conversation's tool log has that write succeeding (``create_booking``,
  ``change_booking``, ``extend_booking``, ``cancel_booking``). Questions and offers ("Shall I
  cancel it?") are not claims.

The caller regenerates once when it can (an LLM-phrased text falls back to the code-built text),
otherwise it sends :data:`SAFE_REPLY`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from hotelflow.tools.booking_rules import BookingRuleError, normalize_phone

SAFE_REPLY = (
    "Sorry, I can't complete that right now. I've passed your request to the hotel manager, "
    "who will contact you shortly."
)

# (claim pattern, write tools any one of which makes it true)
CLAIMS: list[tuple[re.Pattern[str], frozenset[str]]] = [
    (
        re.compile(
            r"\b(is|are|has been|have been|was|now|been|successfully)\s+(confirmed|booked|"
            r"reserved)\b|\bi(?:'ve| have)\s+(booked|reserved|confirmed)\b"
            r"|(?:^|[.!?]\s+)(?:all\s+)?(?:booked|reserved|confirmed)\s*!",  # "Booked!"
            re.IGNORECASE,
        ),
        frozenset({"create_booking", "change_booking", "extend_booking"}),
    ),
    (
        re.compile(
            r"\b(is|are|has been|have been|was|now|been|successfully)\s+(cancell?ed)\b"
            r"|\bi(?:'ve| have)\s+cancell?ed\b",
            re.IGNORECASE,
        ),
        frozenset({"cancel_booking"}),
    ),
    (
        re.compile(
            r"\b(is|are|has been|have been|was|now|been|successfully)\s+(changed|updated|"
            r"modified|moved)\b|\bi(?:'ve| have)\s+(changed|updated|modified|moved)\b",
            re.IGNORECASE,
        ),
        frozenset({"change_booking"}),
    ),
    (
        re.compile(
            r"\b(is|are|has been|have been|was|now|been|successfully)\s+extended\b"
            r"|\bi(?:'ve| have)\s+extended\b",
            re.IGNORECASE,
        ),
        frozenset({"extend_booking"}),
    ),
]

_PHONE = re.compile(r"(?<![\w-])\+?\d(?:[ -]?\d){7,14}(?![\w-])")
_EMAIL = re.compile(r"[^@\s<>()]+@[^@\s<>()]+\.[a-z]{2,}", re.IGNORECASE)
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class OutputCheck:
    ok: bool
    problems: tuple[str, ...] = field(default_factory=tuple)


def succeeded_writes(tool_log: Iterable[Mapping[str, Any]]) -> set[str]:
    return {e["tool"] for e in tool_log if e.get("ok") and e.get("tool")}


def _norm_phone(text: str) -> str | None:
    try:
        return normalize_phone(text)
    except BookingRuleError:
        return None


def check_output(
    reply: str,
    tool_log: Iterable[Mapping[str, Any]],
    *,
    own_phones: Iterable[str] = (),
    own_emails: Iterable[str] = (),
) -> OutputCheck:
    problems: list[str] = []
    allowed_phones = {p for p in (_norm_phone(x) for x in own_phones if x) if p}
    for match in _PHONE.finditer(reply):
        text = match.group()
        if _ISO_DATE.search(text):
            continue
        phone = _norm_phone(text)
        if phone and phone not in allowed_phones:
            problems.append("pii_phone")
            break
    allowed_emails = {e.lower() for e in own_emails if e}
    if any(m.group().lower() not in allowed_emails for m in _EMAIL.finditer(reply)):
        problems.append("pii_email")
    done = succeeded_writes(tool_log)
    for pattern, tools in CLAIMS:
        if pattern.search(reply) and not (done & tools):
            problems.append(f"unbacked_claim:{pattern.search(reply).group().strip()}")  # type: ignore[union-attr]
    return OutputCheck(not problems, tuple(problems))
