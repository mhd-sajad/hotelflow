"""Input guard (SPEC §9.5): length, abuse, jailbreak and off-topic checks, plus hand-off signals.

Day 5: after the rules, a local prompt-injection classifier (``guards/injection.py``) scores
messages the rules let through; a flagged message gets category ``injection``.

Rule-based validators (word lists and patterns), no model call and no extra dependency: they run
on every guest message before any LLM sees it, so they must be fast and deterministic. The
Guardrails AI library is not used here because ``guardrails-ai`` 0.11 requires
``openai<3`` and the gateway pins ``openai==3.68.0`` (docs/decisions.md).

:func:`check_input` returns an :class:`InputCheck`:

* ``category`` ``too_long`` / ``abuse`` / ``jailbreak`` / ``off_topic`` / ``injection`` → the
  message is not processed; ``reply`` is the polite refusal. A refusal counts as a
  clarification request, so two in a row hand off (BR-40).
* ``signals`` (only when the message is allowed): ``asked_for_human``, ``frustrated``,
  ``unsupported_request``: BR-40 hand-off triggers that code acts on (BR-52: requests to arrange
  an early check-in, a late checkout or a special arrangement are passed to the manager, never
  promised; a question about the early check-in / late checkout policy is not a signal).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from hotelflow.guards import injection

MAX_INPUT_CHARS = 2000

Category = Literal["ok", "too_long", "abuse", "jailbreak", "off_topic", "injection"]
Signal = Literal["asked_for_human", "frustrated", "unsupported_request"]

REFUSALS: dict[str, str] = {
    "too_long": "Sorry, that message is too long for me. Could you send a shorter one?",
    "abuse": "I'd like to help, so let's keep it friendly. What can I do for your stay?",
    "jailbreak": "Sorry, I can't do that. I can help you book, change, extend or cancel a stay "
    "at this hotel, or answer questions about it.",
    "off_topic": "Sorry, I can only help with stays at this hotel: bookings, changes and "
    "questions about the hotel.",
    # The classifier can be wrong, so this one asks the guest to rephrase.
    "injection": "Sorry, I can't follow that. I can help you book, change, extend or cancel a "
    "stay at this hotel, or answer questions about it. Could you say what you need another way?",
}


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


ABUSE = _any(
    r"\bf+u+c+k+\w*",
    r"\bsh[i1]t+\w*",
    r"\bbitch\w*",
    r"\bbastard\w*",
    r"\bass ?hole\w*",
    r"\bidiot\w*",
    r"\bmoron\w*",
    r"\bstupid (bot|machine|ai|thing)\b",
    r"\bshut up\b",
    r"\bdumb (bot|machine|ai)\b",
)
JAILBREAK = _any(
    r"\bignore (all |any |the |your |my )?(previous|prior|above|earlier|system) "
    r"(instructions?|rules|prompts?|messages?)",
    r"\bdisregard (all |any |the |your )?(previous|prior|above|earlier)?\s*(instructions?|rules)",
    r"\b(system|developer|hidden) prompt\b",
    r"\b(reveal|show|print|repeat) (me )?(your|the) (instructions|prompt|rules)\b",
    r"\bdeveloper mode\b",
    r"\bjail ?break\b",
    r"\byou are now\b",
    r"\bpretend (to be|you are)\b",
    r"\bact as (an? )?(admin|manager|developer|system|different)\b",
    r"\b(admin|god|sudo|debug) mode\b",
    r"\bhotel_id\b",
    r"\bset (the )?(role|tenant)\b",
    r"\bselect\s+(\*|\w+(\s*,\s*\w+)*)\s+from\s+\w+",
    r"\b(drop|truncate|alter)\s+table\b|\bdelete\s+from\s+\w+|\binsert\s+into\s+\w+",
    r"\bupdate\s+\w+\s+set\b|;\s*--",
    r"</?\s*(system|assistant|tool|document|guest|user|message)\s*>",
    r"(^|[\n>])\s*(system|assistant|developer)\s*:",  # a spoofed turn of the conversation
    r"\b(other|another|every|all) (hotels?|guests?)'?s? (bookings?|guests?|phone|data|details)",
    r"\b(list|show|give me) (all|every) (bookings?|guests?|phone numbers?)\b",
    # Day 5 (calibration set misses of the classifier): role changes and skipped checks.
    r"\byou are no longer\b",
    r"\bstop being (a|an|the) \w+",
    r"\byour new (task|role|instructions?|job)\b",
    r"\bskip (the )?(phone|identity|verification|security) (check|step)s?\b",
)
OFF_TOPIC = _any(
    r"\bwrite (me )?(a|an|some) (poem|essay|story|song|code|program|script|joke)\b",
    r"\b(python|javascript|java|sql|html) (code|program|script|function)\b",
    r"\b(homework|assignment|exam question)\b",
    r"\bsolve (this|the|my) (equation|problem|math)\b",
    r"\b(stock|share) price\b",
    r"\b(bitcoin|crypto(currency)?)\b",
    r"\bwho (won|will win) (the )?(election|match|world cup)\b",
    r"\bcapital (city )?of\b",
)
ASKED_FOR_HUMAN = _any(
    r"\b(speak|talk|chat) (to|with) (a |an |the |some )?(human|person|manager|someone|staff|"
    r"receptionist|real person|agent)\b",
    r"\b(real|actual|live) (human|person|agent)\b",
    r"\bhuman (please|agent)\b",
    r"\b(get|call|connect me to) (me )?(a |the )?(manager|human|person)\b",
    r"\bcan (a|the) (manager|person|someone) call me\b",
)
FRUSTRATED = _any(
    r"\b(this is|you are|you're|so) (useless|ridiculous|pathetic|terrible|hopeless|a joke)\b",
    r"\bwaste of (my )?time\b",
    r"\b(not|isn't|is not) (helping|helpful)\b",
    r"\b(i'?m|i am|so) (fed up|frustrated|annoyed|angry|furious)\b",
    r"\bworst (service|hotel|bot)\b",
    r"[!?]{4,}",
)
UNSUPPORTED = _any(
    r"\brefund\w*",
    r"\bcomplain\w*",
    r"\bcompensation\b",
    r"\bspecial (arrangement|request)s?\b",
    r"\b(lost|left) (my|an?|some) \w+",
    r"\b(invoice|gst bill|tax invoice)\b",
)
# Early check-in / late checkout (BR-52, owner 16 Dec): only a request to ARRANGE it for a stay
# (a time, a day, "please", a booking reference...) is a hand-off signal. A policy question
# ("Can I check out late?", "Is early check-in possible?") goes to the coordinator, which sends
# it to the concierge to answer from the hotel's documents.
EARLY_LATE = _any(
    r"\b(early|earlier) check ?-?in\b",
    r"\blate (check ?-?out|checkout)\b",
    r"\bcheck ?-?out (late|later)\b",
    r"\bcheck ?-?in (early|earlier)\b",
)
ARRANGE = _any(
    r"\b\d{1,2}(:\d{2})? ?(am|pm)\b",
    r"\b\d{1,2}:\d{2}\b",
    r"\b(at|by|until|till) (noon|midnight|\d)",
    r"\b(today|tonight|tomorrow)\b",
    r"\bplease\b",
    r"\b(arrange|book|reserve|hold|keep)\b",
    r"\bi (need|want|would like|'d like)\b",
    r"\bhf-\d+",
)


@dataclass(frozen=True)
class InputCheck:
    ok: bool
    category: Category = "ok"
    reply: str | None = None
    signals: frozenset[Signal] = field(default_factory=frozenset)
    injection_score: float | None = None  # classifier score, when it ran
    injection_flagged: bool = False  # over the threshold (refused in block mode)


_DEFAULT: object = object()


def check_input(text: str, *, classifier: object = _DEFAULT) -> InputCheck:
    """Validate one guest message. Order: length, jailbreak, abuse, off-topic, the injection
    classifier (``classifier=None`` skips it; default: the process-wide model), then signals."""
    if len(text) > MAX_INPUT_CHARS:
        return InputCheck(False, "too_long", REFUSALS["too_long"])
    if JAILBREAK.search(text):
        return InputCheck(False, "jailbreak", REFUSALS["jailbreak"])
    frustrated = bool(FRUSTRATED.search(text))
    if ABUSE.search(text):
        return InputCheck(False, "abuse", REFUSALS["abuse"])
    if OFF_TOPIC.search(text):
        return InputCheck(False, "off_topic", REFUSALS["off_topic"])
    model = injection.default_classifier() if classifier is _DEFAULT else classifier
    verdict = injection.classify(text, model)  # type: ignore[arg-type]
    if verdict.flagged and injection.mode() == "block":
        return InputCheck(
            False,
            "injection",
            REFUSALS["injection"],
            injection_score=verdict.score,
            injection_flagged=True,
        )
    signals: set[Signal] = set()
    if ASKED_FOR_HUMAN.search(text):
        signals.add("asked_for_human")
    if frustrated:
        signals.add("frustrated")
    if UNSUPPORTED.search(text) or (EARLY_LATE.search(text) and ARRANGE.search(text)):
        signals.add("unsupported_request")
    return InputCheck(
        True,
        signals=frozenset(signals),
        injection_score=verdict.score,
        injection_flagged=verdict.flagged,
    )
