"""Citations by code (owner QA, 16 Dec; SPEC §9.4 citation rule, AC-04)."""

from __future__ import annotations

from hotelflow.agents.citations import (
    source_line,
    split_sources,
    strip_citations,
    used_sections,
    with_sources,
)
from hotelflow.rag.metrics import citation_score

CHECKIN = {
    "section_title": "Check-in and Check-out",
    "content": "Check-in is from 2:00 pm and check-out is by 11:00 am. Late check-out until "
    "1:00 pm costs ₹500 when available.",
}
PARKING = {
    "section_title": "Parking",
    "content": "Free covered parking for guests; valet parking from 8:00 am to 11:00 pm.",
}
PETS = {"section_title": "Pets", "content": "Pets are not allowed, except service animals."}
RULES = {"section_title": "get_hotel_rules", "content": "check-in 14:00, checkout 11:00"}


def test_answer_from_a_passage_gets_its_section_by_code() -> None:
    reply = "Late check-out until 1:00 pm is possible for ₹500, when a room is available."
    out = with_sources(reply, [PARKING, CHECKIN])
    assert out.endswith("\n\nSource: Check-in and Check-out")
    assert citation_score(out, ["Parking", "Check-in and Check-out"]) == 1.0


def test_the_models_inline_citation_is_replaced_by_the_source_line() -> None:
    reply = "Pets are not allowed, but service animals are welcome. (Section: Pets)"
    out = with_sources(reply, [PETS, PARKING])
    assert "(Section" not in out and out.endswith("Source: Pets")


def test_two_passages_used_two_sources() -> None:
    reply = "Check-out is by 11:00 am and valet parking runs from 8:00 am to 11:00 pm."
    assert set(used_sections(reply, [CHECKIN, PARKING])) == {"Check-in and Check-out", "Parking"}
    assert source_line(["A", "B"]) == "Sources: A; B"


def test_database_only_answer_has_no_source() -> None:
    reply = "Check-in is from 14:00 and checkout by 11:00."
    assert with_sources(reply, [RULES]) == reply


def test_no_answer_reply_has_no_source() -> None:
    reply = "Sorry, I don't have that information. I can pass your question to the manager."
    assert with_sources(reply, [PARKING]) == reply


def test_answer_with_no_shared_words_names_the_best_ranked_passage() -> None:
    assert used_sections("Yes, that is fine.", [PETS, PARKING]) == ["Pets"]


def test_responder_can_take_source_lines_out_and_back() -> None:
    body, titles = split_sources("Pets are not allowed.\n\nSources: Pets; Parking")
    assert body == "Pets are not allowed." and titles == ["Pets", "Parking"]
    assert strip_citations("A (Source: X) b.\nSource: Y") == "A b."
