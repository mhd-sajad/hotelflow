"""Heading-first chunking that keeps section_title (SPEC §7)."""

from __future__ import annotations

from pathlib import Path

import pytest

from hotelflow.rag.chunking import (
    TOKENS_PER_WORD,
    chunk_sections,
    chunk_text,
    estimate_tokens,
    extract_pdf_text,
    split_sections,
)
from hotelflow.rag.chunking import Section as S

SEED = Path(__file__).resolve().parents[2] / "hotelflow" / "db" / "seed"

# Section headings per demo PDF, from answer_key.md.
SUNRISE = [
    "Check-in and Checkout",
    "ID Required at Check-in",
    "Cancellation Policy",
    "Early Check-in and Late Checkout",
    "Pets",
    "Parking",
    "Smoking",
    "Breakfast",
    "Wi-Fi",
    "Extra Bed",
    "Airport Transfer",
    "Quiet Hours",
    "Visitors",
    "Contact",
]
LAKEVIEW = [
    "Check-in and Checkout",
    "ID Required at Check-in",
    "Cancellation Policy",
    "Early Check-in and Late Checkout",
    "Parking",
    "Smoking",
    "Breakfast",
    "Wi-Fi",
    "Extra Bed",
    "Swimming Pool",
    "Lake Activities",
    "Spa",
    "Contact",
]


@pytest.mark.parametrize(
    ("pdf", "title", "headings"),
    [
        ("sunrise-inn-policies.pdf", "Sunrise Inn: Guest Policies and FAQ", SUNRISE),
        ("lakeview-retreat-policies.pdf", "Lakeview Retreat: Guest Policies and FAQ", LAKEVIEW),
    ],
)
def test_demo_pdfs_split_into_their_numbered_sections(pdf: str, title: str, headings: list[str]):
    chunks = chunk_text(extract_pdf_text(SEED / pdf))
    titles = list(dict.fromkeys(c.section_title for c in chunks))
    assert titles == [title, *headings]  # the intro keeps the document title
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.content.strip() for c in chunks)


def test_lakeview_has_no_text_on_the_deliberately_missing_topics():
    text = extract_pdf_text(SEED / "lakeview-retreat-policies.pdf").lower()
    for word in ("pet", "animal", "airport", "shuttle", "quiet", "noise"):
        assert word not in text


def test_chunk_never_mixes_two_sections():
    text = "Hotel FAQ\n1. Pets\nNo pets allowed.\n2. Parking\nFree parking in the basement."
    chunks = chunk_text(text)
    assert [(c.section_title, c.content) for c in chunks] == [
        ("Pets", "No pets allowed."),
        ("Parking", "Free parking in the basement."),
    ]


def test_wrapped_lines_are_joined_and_times_are_not_headings():
    text = (
        "Doc\n1. Breakfast\nBreakfast is served from\n7:00 am to 10:30 am.\n"
        "10:30 is the last order.\n2) Wi-Fi\nFree."
    )
    sections = split_sections(text)
    assert sections == [
        S("Breakfast", "Breakfast is served from 7:00 am to 10:30 am. 10:30 is the last order."),
        S("Wi-Fi", "Free."),
    ]


def test_markdown_headings_and_sentences_ending_in_a_full_stop():
    text = (
        "# House rules\nBe kind.\n3. This line is a sentence, not a heading.\n## Spa\nOpen daily."
    )
    assert [s.title for s in split_sections(text)] == ["House rules", "Spa"]


def test_text_before_first_heading_gets_document_title():
    sections = split_sections("Welcome to the inn.\nMore intro.", document_title="Inn FAQ")
    assert sections == [S("Inn FAQ", "Welcome to the inn. More intro.")]


def test_long_section_is_windowed_with_overlap_and_keeps_title():
    sentences = [f"Sentence number {i} talks about the pool rules here." for i in range(120)]
    chunks = chunk_sections(
        [S("Swimming Pool", " ".join(sentences))], chunk_tokens=100, overlap_tokens=20
    )
    assert len(chunks) > 1
    assert {c.section_title for c in chunks} == {"Swimming Pool"}
    for c in chunks:
        assert estimate_tokens(c.content) <= 100
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        # The next window starts with the last sentence(s) of the previous one.
        first_sentence = nxt.content.split(". ")[0]
        assert first_sentence in prev.content
    # Every sentence survives.
    joined = " ".join(c.content for c in chunks)
    assert all(s in joined for s in sentences)


def test_one_huge_sentence_is_split_by_words():
    words = " ".join(f"w{i}" for i in range(1000))
    chunks = chunk_sections([S("T", words)], chunk_tokens=100, overlap_tokens=10)
    assert all(estimate_tokens(c.content) <= 100 for c in chunks)
    assert " ".join(c.content for c in chunks).split()[-1] == "w999"


def test_token_estimate_is_word_based():
    assert estimate_tokens("one two three") == 5  # ceil(3 * 1.35)
    assert TOKENS_PER_WORD * 300 < 512  # a 400-token chunk stays inside e5's 512-token window


def test_overlap_must_be_smaller_than_chunk():
    with pytest.raises(ValueError):
        chunk_sections([S("T", "x")], chunk_tokens=50, overlap_tokens=50)
