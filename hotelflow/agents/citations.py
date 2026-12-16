"""Citations by code (owner QA, 16 Dec; SPEC §5.5, §9.4 citation rule, AC-04).

On a newly created hotel only 1 of 7 document answers named its section when the model was
asked to cite. Now code adds the source line, so a citation no longer depends on the model:

* The model's own inline citations ("(Section: Parking)") are removed, so every answer has the
  same form.
* If the answer used document passages, code adds ``Source: <section title>`` (or
  ``Sources: A; B``, at most :data:`MAX_SOURCES`) at the end. "Used" = the passages whose words
  the answer repeats (content words, numbers and times); a section the model named itself
  counts too. If an answer repeats none of them, the best-ranked passage is named, because the
  answer was written from what was retrieved.
* No source line when nothing came from a document (only ``get_hotel_rules`` /
  ``get_room_types`` / ``get_extras``: database facts, BR-71), or when the answer says the
  documents don't cover the question and offers the manager (the no-answer reply).

Called by ``agents/concierge.py`` on the concierge's final answer; ``agents/responder.py``
keeps the source lines when it combines several task results into one reply.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from hotelflow.rag.metrics import DB_CONTEXTS, DONT_KNOW_MARKERS, norm_section, plain

MAX_SOURCES = 2
MIN_OVERLAP = 2  # content words an answer must share with a passage to count it as used
SOURCE_LINE = re.compile(r"^\s*Sources?:\s*(.+?)\s*$", re.MULTILINE)
_INLINE = re.compile(r"\s*[\(\[]\s*(?:Section|Sections|Source|Sources)\s*:[^\)\]]*[\)\]]", re.I)
_WORD = re.compile(r"[a-z]+|\d+(?::\d+)?")
_STOP = frozenset(
    """a about above after again all also am an and any are as at be been before being below
    between both but by can could did do does doing for from further had has have having here
    how i if in into is it its just may me more most my no nor not of off on once only or other
    our out over own per please same she should so some such than that the their them then
    there these they this those through to too under until up very was we were what when where
    which while who whom why will with would you your yours guest guests hotel""".split()
)


def _words(text: str) -> set[str]:
    return {
        w for w in _WORD.findall(plain(text)) if w not in _STOP and (len(w) > 2 or w[0].isdigit())
    }


def is_no_answer(reply: str) -> bool:
    """The no-answer reply (SPEC §9.4): says it doesn't know and offers the manager."""
    text = plain(reply)
    return any(m in text for m in DONT_KNOW_MARKERS) and "manager" in text


def strip_citations(reply: str) -> str:
    """The answer without inline section citations or source lines."""
    text = SOURCE_LINE.sub("", _INLINE.sub("", reply))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def used_sections(reply: str, retrieved: Sequence[dict[str, Any]]) -> list[str]:
    """Section titles of the document passages the answer used, best first."""
    docs = [
        c for c in retrieved if c.get("section_title") and c["section_title"] not in DB_CONTEXTS
    ]
    if not docs or is_no_answer(reply):
        return []
    said = f" {norm_section(plain(reply))} "
    named = [c["section_title"] for c in docs if f" {norm_section(c['section_title'])} " in said]
    words = _words(strip_citations(reply))
    scores: dict[str, int] = {}
    order: list[str] = []
    for c in docs:  # retrieval order (best-ranked first)
        title = c["section_title"]
        if title not in scores:
            order.append(title)
        score = len(words & _words(str(c.get("content", ""))))
        scores[title] = max(scores.get(title, 0), score)
    best = max(scores.values())
    ranked = sorted(order, key=lambda t: -scores[t])  # stable: ties keep retrieval order
    used = [t for t in ranked if scores[t] >= max(MIN_OVERLAP, (best + 1) // 2)]
    chosen: list[str] = []
    for title in [*named, *used] or [order[0]]:
        if title not in chosen:
            chosen.append(title)
    return chosen[:MAX_SOURCES]


def source_line(titles: Sequence[str]) -> str:
    if not titles:
        return ""
    return ("Source: " if len(titles) == 1 else "Sources: ") + "; ".join(titles)


def with_sources(reply: str, retrieved: Sequence[dict[str, Any]]) -> str:
    """The answer with code-made citations: inline ones removed, one source line added."""
    titles = used_sections(reply, retrieved)
    body = strip_citations(reply) if titles or _INLINE.search(reply) else reply.strip()
    line = source_line(titles)
    return f"{body}\n\n{line}" if line else body


def split_sources(reply: str) -> tuple[str, list[str]]:
    """``(reply without its source lines, the titles they named)`` (for the responder)."""
    titles: list[str] = []
    for m in SOURCE_LINE.finditer(reply):
        titles += [t.strip() for t in m.group(1).split(";") if t.strip()]
    return SOURCE_LINE.sub("", reply).strip(), titles
