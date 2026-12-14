"""Topic tags and language for chunks and questions (SPEC §7.1 stage 7, §7.2).

Topic keys are the coverage checklist keys (``coverage_questions.yaml``): ``pets``, ``parking``…
They are used twice:

* **at ingestion**, every chunk gets ``topic_tags``: keyword rules on the section title first;
  if the title matches no topic, keyword rules on the text; if still nothing, an optional small
  LLM tagger (structured output, versioned prompt ``topic_tagger``); else the tags stay empty;
* **at retrieval**, :func:`match_topics` finds the topics a guest question clearly names, so the
  retriever can search that topic's chunks first (and fall back to all chunks).

Language is detected from the Unicode script (no extra dependency): Indic and Arabic scripts get
their language code, Latin text that reads as English gets ``en``, anything else ``und``.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections import Counter
from typing import TYPE_CHECKING, Literal, get_args

from pydantic import BaseModel, Field

from hotelflow.llm import tracing

if TYPE_CHECKING:
    from hotelflow.llm.gateway import LLMGateway

TopicKey = Literal[
    "pets",
    "parking",
    "smoking",
    "breakfast",
    "id_at_checkin",
    "extra_bed",
    "airport_transfer",
    "wifi",
    "quiet_hours",
    "early_checkin_late_checkout",
]
TOPIC_KEYS: tuple[str, ...] = get_args(TopicKey)

# Whole-word, case-insensitive patterns. Keep them specific: a tag narrows the search, so a
# wrong tag can hide the right chunk until the fallback kicks in.
_RULES: dict[str, tuple[str, ...]] = {
    "pets": (r"pets?", r"dogs?", r"cats?", r"animals?", r"puppy", r"kittens?"),
    "parking": (r"parking", r"car ?park", r"park (?:my|our|the) (?:car|bike|vehicle)", r"valet"),
    "smoking": (r"smok\w*", r"cigarettes?", r"e-cigarettes?", r"vap(?:e|es|ing)"),
    "breakfast": (r"breakfast",),
    "id_at_checkin": (
        r"id",
        r"ids",
        r"identity",
        r"identification",
        r"aadhaar",
        r"passports?",
        r"driving licen[cs]e",
        r"voter id",
        r"pan card",
    ),
    "extra_bed": (r"extra beds?", r"extra mattress", r"baby cots?", r"cots?", r"rollaway"),
    "airport_transfer": (r"airport", r"shuttle", r"pick(?:-| )?up", r"pick (?:me|us) up"),
    "wifi": (r"wi-?fi", r"internet", r"wireless"),
    "quiet_hours": (r"quiet", r"noise", r"noisy", r"loud"),
    "early_checkin_late_checkout": (
        r"early check-?in",
        r"late check-?out",
        r"check(?:ing)?[- ]?in early",
        r"check(?:ing)?[- ]?out late",
        r"early arrival",
        r"late departure",
    ),
}
_COMPILED = {
    key: re.compile(r"\b(?:" + "|".join(pats) + r")\b", re.IGNORECASE)
    for key, pats in _RULES.items()
}
if set(_COMPILED) != set(TOPIC_KEYS):  # every checklist key needs rules, and no others
    raise RuntimeError("topic rules and TOPIC_KEYS differ")


def keyword_topics(text: str) -> list[str]:
    """Checklist keys whose keyword rules match ``text``, in checklist order."""
    return [key for key in TOPIC_KEYS if _COMPILED[key].search(text)]


def match_topics(question: str) -> list[str]:
    """Topics a guest question clearly names (keyword match), for the retrieval topic filter."""
    return keyword_topics(question)


class TopicVerdict(BaseModel):
    """Structured output of the topic tagger."""

    topics: list[TopicKey] = Field(
        default_factory=list, description="Checklist topics this passage answers; may be empty"
    )


def llm_topics(section_title: str, content: str, gateway: LLMGateway) -> list[str]:
    """Fallback tagger for chunks no keyword rule matched (prompt ``topic_tagger``)."""
    from hotelflow.llm.prompts import get_prompt

    prompt = get_prompt("topic_tagger")
    messages = prompt.compile(
        topics=", ".join(TOPIC_KEYS),
        # Escaped, so a passage can't close its <passage> block (SPEC §9.5).
        section=html.escape(section_title, quote=False),
        passage=html.escape(content[:2000], quote=False),
    )
    verdict = gateway.structured(messages, TopicVerdict, prompt=prompt, name="llm.topic_tagger")
    return [k for k in TOPIC_KEYS if k in verdict.topics]


def tag_chunk(
    section_title: str, content: str, *, gateway: LLMGateway | None = None
) -> tuple[list[str], str]:
    """Topic tags for one chunk and where they came from: title, text, llm or none."""
    if tags := keyword_topics(section_title):
        return tags, "title"
    if tags := keyword_topics(content):
        return tags, "text"
    if gateway is not None:
        try:
            if tags := llm_topics(section_title, content, gateway):
                return tags, "llm"
        except Exception as exc:  # SPEC §7.1: tagger failure leaves the tags empty
            with tracing.observe("ingest.topic_tagger_failed", "span") as obs:
                obs.update(output={"error": type(exc).__name__}, level="WARNING")
    return [], "none"


# --------------------------------------------------------------------------- language

_SCRIPT_LANG = {
    "DEVANAGARI": "hi",
    "MALAYALAM": "ml",
    "TAMIL": "ta",
    "TELUGU": "te",
    "KANNADA": "kn",
    "BENGALI": "bn",
    "GUJARATI": "gu",
    "GURMUKHI": "pa",
    "ORIYA": "or",
    "ARABIC": "ar",
}
_EN_WORDS = frozenset(
    "the and is are to of for in on at with you your our we be can not will from by "
    "this that or a an".split()
)


def detect_language(text: str) -> str:
    """ISO 639-1 code from the dominant script; ``en`` for English, ``und`` when unsure."""
    scripts: Counter[str] = Counter()
    for ch in text:
        if ch.isalpha():
            name = unicodedata.name(ch, "")
            scripts[name.split(" ")[0]] += 1
    if not scripts:
        return "und"
    script, _ = scripts.most_common(1)[0]
    if script in _SCRIPT_LANG:
        return _SCRIPT_LANG[script]
    if script == "LATIN":
        words = re.findall(r"[a-z]+", text.lower())
        if words and sum(w in _EN_WORDS for w in words) / len(words) >= 0.1:
            return "en"
    return "und"
