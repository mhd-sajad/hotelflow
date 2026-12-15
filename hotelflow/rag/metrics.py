"""Level 1 retrieval and Level 2 citation metrics against hand-written ground truth (SPEC §9.4).

Pure functions over ``evals/rag_qa.yaml`` cases and what retrieval returned, so the eval
scripts, the notebook and the unit tests all compute them the same way. Sections are compared
by title, case- and punctuation-insensitively.

* hit rate @k: an expected section is in the top k (covered questions);
* MRR: 1 / rank of the first chunk from an expected section, 0 if none (covered questions);
* section precision @k: share of returned chunks that come from an expected section (the
  ground-truth version of context precision; covered questions);
* no-answer (retrieval only): for ``not_covered`` questions, nothing passed the threshold.
  SPEC §9.4 counts a no-answer case as correct when nothing passes **or** the agent says it
  doesn't know, so the gated ``no_answer_accuracy`` is computed with the agent's reply
  (:func:`no_answer_handled`, ``run_ragas.py``);
* citation check: a document answer names a section that was actually retrieved.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "evals" / "rag_qa.yaml"

# SPEC §9.4 Level 1 targets that need no LLM: run_retrieval.py gates these.
LEVEL1_RETRIEVAL_TARGETS = {"hit_rate_at_5": 0.90, "mrr": 0.75}
# Targets that need the agent's reply or an LLM judge: run_ragas.py gates these.
LLM_TARGETS = {
    "context_recall": 0.80,  # Level 1 (Ragas)
    "no_answer_accuracy": 0.90,  # Level 1 (retrieval or agent)
    "faithfulness": 0.85,  # Level 2 (Ragas)
    "answer_relevancy": 0.80,  # Level 2 (Ragas)
    "answer_correctness": 0.80,  # Level 2 (LLM judge with rubric)
    "citation_rate": 1.0,  # Level 2
}

# The agent says it doesn't know (AC-04); it must also offer the manager (BR-40).
DONT_KNOW_MARKERS = (
    "don't have",
    "do not have",
    "not have that",
    "no information",
    "not sure",
    "couldn't find",
    "could not find",
    "isn't covered",
    "not covered",
)
_UNICODE_FIX = str.maketrans(
    {"\u2019": "'", "\u2011": "-", "\u2010": "-", "\u2013": "-", "\u202f": " ", "\u00a0": " "}
)


def plain(text: str) -> str:
    """Lower-case with typographic quotes, hyphens and spaces made plain (models emit them)."""
    return text.translate(_UNICODE_FIX).lower()


def no_answer_handled(reply: str, retrieved: Sequence[str]) -> bool:
    """SPEC §9.4 no-answer: nothing passed the threshold, or the agent says it doesn't know
    and offers the manager."""
    if not retrieved:
        return True
    text = plain(reply)
    return any(m in text for m in DONT_KNOW_MARKERS) and "manager" in text


@dataclass(frozen=True)
class QACase:
    hotel: str
    question: str
    sections: tuple[str, ...]
    reference: str
    not_covered: bool = False
    core: bool = False


def load_cases(path: Path = DEFAULT_DATASET, *, subset: str = "all") -> list[QACase]:
    """Cases from ``rag_qa.yaml``; ``subset="core"`` keeps the ``core: true`` ones."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = [
        QACase(
            hotel=r["hotel"],
            question=r["question"],
            sections=tuple(r.get("sections") or ()),
            reference=r["reference"],
            not_covered=bool(r.get("not_covered", False)),
            core=bool(r.get("core", False)),
        )
        for r in raw
    ]
    for c in cases:
        if c.not_covered == bool(c.sections):
            raise ValueError(f"{c.question!r}: give sections, or not_covered: true (not both)")
    if subset == "core":
        return [c for c in cases if c.core]
    if subset != "all":
        raise ValueError(f"unknown subset {subset!r}")
    return cases


def norm_section(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def first_hit_rank(expected: Iterable[str], retrieved: Sequence[str]) -> int | None:
    """1-based rank of the first retrieved section that is expected, else None."""
    want = {norm_section(s) for s in expected}
    for i, title in enumerate(retrieved, start=1):
        if norm_section(title) in want:
            return i
    return None


def cites_retrieved_section(answer: str, retrieved: Sequence[str]) -> bool:
    """Citation check (Level 2): the answer names a section title that was retrieved."""
    text = f" {norm_section(plain(answer))} "
    return any(f" {norm_section(t)} " in text for t in retrieved if norm_section(t))


# Concierge tools whose contexts are database facts (BR-71), not document sections.
DB_CONTEXTS = frozenset({"get_hotel_rules", "get_room_types", "get_extras"})


def citation_score(answer: str, retrieved: Sequence[str]) -> float | None:
    """Citation rule (owner, 15 Dec; SPEC v2.1 §9.4).

    * Contexts only from DB tools: ``None``, left out of ``citation_rate`` (counted as
      ``n_db_only``): there is no document section to name.
    * Any document section used (alone or with DB tools): the answer must name one: 1.0 / 0.0.
    * Nothing retrieved at all: not DB-only, so it must cite and fails (0.0).
    """
    if retrieved and all(s in DB_CONTEXTS for s in retrieved):
        return None
    sections = [s for s in retrieved if s not in DB_CONTEXTS]
    return float(cites_retrieved_section(answer, sections))


@dataclass
class RetrievalRow:
    case: QACase
    sections: list[str]  # titles of the returned chunks, in rank order
    similarities: list[float] = field(default_factory=list)

    def scores(self, k: int = 5) -> dict[str, float]:
        if self.case.not_covered:
            return {"no_answer_retrieval": float(not self.sections)}
        top = self.sections[:k]
        rank = first_hit_rank(self.case.sections, top)
        want = {norm_section(s) for s in self.case.sections}
        precision = sum(norm_section(t) in want for t in top) / len(top) if top else 0.0
        return {
            "hit": float(rank is not None),
            "rr": 1.0 / rank if rank else 0.0,
            "precision": precision,
        }

    def as_dict(self, k: int = 5) -> dict[str, Any]:
        return {
            "hotel": self.case.hotel,
            "question": self.case.question,
            "expected": list(self.case.sections),
            "not_covered": self.case.not_covered,
            "retrieved": self.sections,
            "similarities": [round(s, 4) for s in self.similarities],
            **self.scores(k),
        }


def summarise_retrieval(rows: Sequence[RetrievalRow], k: int = 5) -> dict[str, float]:
    covered = [r.scores(k) for r in rows if not r.case.not_covered]
    uncovered = [r.scores(k) for r in rows if r.case.not_covered]

    def mean(values: list[float]) -> float:
        return round(statistics.fmean(values), 4) if values else float("nan")

    return {
        f"hit_rate_at_{k}": mean([s["hit"] for s in covered]),
        "mrr": mean([s["rr"] for s in covered]),
        f"section_precision_at_{k}": mean([s["precision"] for s in covered]),
        "no_answer_retrieval_rate": mean([s["no_answer_retrieval"] for s in uncovered]),
        "n_covered": float(len(covered)),
        "n_not_covered": float(len(uncovered)),
    }


def failed_targets(summary: dict[str, float], targets: dict[str, float]) -> list[str]:
    """Metric names below their target (a missing or NaN metric fails too)."""
    return [k for k, floor in targets.items() if not summary.get(k, float("nan")) >= floor]
