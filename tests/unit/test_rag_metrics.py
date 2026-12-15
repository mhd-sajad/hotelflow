"""Level 1–2 metric functions and the RAG ground truth file (SPEC §9.4, AC-11)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from hotelflow.rag.chunking import chunk_pages, extract_pages
from hotelflow.rag.ingest import DEMO_PDFS, SEED_DIR
from hotelflow.rag.metrics import (
    LLM_TARGETS,
    QACase,
    RetrievalRow,
    cites_retrieved_section,
    failed_targets,
    first_hit_rank,
    load_cases,
    no_answer_handled,
    summarise_retrieval,
)


def case(sections: tuple[str, ...] = ("Pets",), not_covered: bool = False) -> QACase:
    return QACase("sunrise-inn", "q?", sections, "ref", not_covered=not_covered)


def test_first_hit_rank_ignores_case_and_punctuation():
    assert first_hit_rank(["Wi-Fi"], ["Parking", "wi fi", "Pets"]) == 2
    assert first_hit_rank(["Pets"], ["Parking"]) is None


def test_retrieval_scores_and_summary():
    rows = [
        RetrievalRow(case(), ["Pets", "Parking"]),  # rank 1
        RetrievalRow(case(), ["Parking", "Smoking", "Pets"]),  # rank 3
        RetrievalRow(case(), ["Parking"]),  # miss
        RetrievalRow(case((), not_covered=True), []),  # nothing passed: good
        RetrievalRow(case((), not_covered=True), ["Contact"]),
    ]
    s = summarise_retrieval(rows)
    assert s["hit_rate_at_5"] == pytest.approx(2 / 3, abs=1e-4)
    assert s["mrr"] == pytest.approx((1 + 1 / 3 + 0) / 3, abs=1e-4)
    assert s["section_precision_at_5"] == pytest.approx((1 / 2 + 1 / 3 + 0) / 3, abs=1e-4)
    assert s["no_answer_retrieval_rate"] == 0.5


def test_hit_counts_only_the_top_k():
    row = RetrievalRow(case(), ["A", "B", "C", "D", "E", "Pets"])
    assert row.scores(k=5)["hit"] == 0.0 and row.scores(k=6)["hit"] == 1.0


def test_citation_check_needs_a_retrieved_section_name():
    assert cites_retrieved_section("See our Quiet Hours section: 10 pm.", ["Quiet Hours"])
    assert cites_retrieved_section("Per **Wi‑Fi**, the network is X.", ["Wi-Fi"])
    assert not cites_retrieved_section("Quiet hours are 10 pm.", ["Pets"])
    assert not cites_retrieved_section("Pets: no.", [])


def test_no_answer_counts_empty_retrieval_or_an_honest_reply():
    assert no_answer_handled("anything", [])
    honest = "I don’t have that information. I can ask the hotel manager for you."
    assert no_answer_handled(honest, ["Contact"])
    assert not no_answer_handled("Yes, we have a gym on floor 2.", ["Contact"])
    assert not no_answer_handled("I don't have that information.", ["Contact"])  # no manager


def test_failed_targets_treats_missing_and_nan_as_failures():
    summary = {"faithfulness": 0.9, "answer_relevancy": float("nan")}
    failed = failed_targets(summary, {"faithfulness": 0.85, "answer_relevancy": 0.8, "x": 0.1})
    assert failed == ["answer_relevancy", "x"]
    assert set(LLM_TARGETS) >= {"faithfulness", "context_recall", "citation_rate"}


# ------------------------------------------------------------------ the ground truth itself


@pytest.fixture(scope="module")
def demo_sections() -> dict[str, set[str]]:
    return {
        slug: {c.section_title for c in chunk_pages(extract_pages(SEED_DIR / pdf))}
        for slug, pdf in DEMO_PDFS.items()
    }


def test_rag_qa_has_about_30_questions_per_demo_hotel():
    counts = Counter(c.hotel for c in load_cases())
    assert set(counts) == set(DEMO_PDFS) and all(28 <= n <= 40 for n in counts.values()), counts


def test_every_expected_section_exists_in_that_hotels_pdf(demo_sections):
    for c in load_cases():
        for section in c.sections:
            assert section in demo_sections[c.hotel], (c.hotel, c.question, section)


def test_lakeview_gaps_are_marked_not_covered():
    """answer_key.md: Lakeview omits pets, airport transfer and quiet hours."""
    lakeview = {c.question: c for c in load_cases() if c.hotel == "lakeview-retreat"}
    for q in ("Can I bring my cat?", "Do you have an airport shuttle?"):
        assert lakeview[q].not_covered


def test_core_subset_has_covered_and_not_covered_questions_for_both_hotels():
    core = load_cases(subset="core")
    assert {(c.hotel, c.not_covered) for c in core} == {
        (h, nc) for h in DEMO_PDFS for nc in (True, False)
    }


def test_a_case_needs_sections_or_not_covered(tmp_path: Path):
    bad = tmp_path / "qa.yaml"
    bad.write_text("- {hotel: x, question: q, reference: r}\n")
    with pytest.raises(ValueError, match="not_covered"):
        load_cases(bad)


# ---- citation rule (owner, 15 Dec; SPEC v2.1 §9.4): DB-only answers are left out --------------


def test_citation_db_only_answer_is_left_out_not_failed():
    from hotelflow.rag.metrics import citation_score

    reply = "Airport transfer: private car, ₹1,500 per stay."
    assert citation_score(reply, ["get_extras"]) is None
    assert citation_score(reply, ["get_hotel_rules", "get_room_types", "get_extras"]) is None


def test_citation_docs_only_answer_must_cite_a_section():
    from hotelflow.rag.metrics import citation_score

    assert citation_score("Quiet hours 10 pm (Section: Quiet Hours).", ["Quiet Hours"]) == 1.0
    assert citation_score("Please keep noise down after 10 pm.", ["Quiet Hours"]) == 0.0


def test_citation_mixed_docs_and_extras_must_still_cite_the_section():
    from hotelflow.rag.metrics import citation_score

    retrieved = ["get_extras", "Extra Bed"]
    assert citation_score("A cot is free (Section: Extra Bed).", retrieved) == 1.0
    assert citation_score("A cot is free on request.", retrieved) == 0.0


def test_citation_nothing_retrieved_is_not_db_only():
    from hotelflow.rag.metrics import citation_score

    assert citation_score("Pets: no.", []) == 0.0
