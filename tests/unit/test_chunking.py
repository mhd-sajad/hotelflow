"""Heading-first chunking with page, section number and cleaning (SPEC §7.1 stages 3–6, §7.2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from hotelflow.rag.chunking import (
    TOKENS_PER_WORD,
    chunk_pages,
    chunk_sections,
    chunk_text,
    clean_pages,
    estimate_tokens,
    extract_pages,
    extract_pdf_text,
    split_page_sections,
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
        S(
            "Breakfast",
            "Breakfast is served from 7:00 am to 10:30 am. 10:30 is the last order.",
            number="1",
        ),
        S("Wi-Fi", "Free.", number="2"),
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


# --------------------------------------------------------------- Day 3: §7.1 stages 3-6, §7.2


@pytest.mark.parametrize(
    ("pdf", "expected"),
    [
        # (section number, title, page) from answer_key.md and the PDF layout.
        (
            "sunrise-inn-policies.pdf",
            {("5", "Pets", 1), ("6", "Parking", 2), ("12", "Quiet Hours", 2), ("14", "Contact", 3)},
        ),
        (
            "lakeview-retreat-policies.pdf",
            {("5", "Parking", 1), ("6", "Smoking", 2), ("13", "Contact", 2)},
        ),
    ],
)
def test_demo_chunks_carry_section_number_and_page(pdf, expected):
    chunks = chunk_pages(extract_pages(SEED / pdf))
    meta = {(c.section_number, c.section_title, c.page) for c in chunks}
    assert expected <= meta
    intro = chunks[0]
    assert intro.section_number is None and intro.page == 1


def test_demo_pdf_pages_match_page_count():
    assert len(extract_pages(SEED / "sunrise-inn-policies.pdf")) == 3


def test_clean_removes_page_numbers_and_repeated_headers_and_footers():
    pages = [
        "Grand Hotel   Policies\n1. Pets\nNo   pets.\nPage 1 of 2\nConfidential",
        "Grand Hotel Policies\n2. Parking\nFree parking.\nPage 2 of 2\nConfidential",
    ]
    assert clean_pages(pages) == ["1. Pets\nNo pets.", "2. Parking\nFree parking."]


def test_clean_keeps_everything_on_a_single_page():
    assert clean_pages(["Title\n1. Pets\nNo pets."]) == ["Title\n1. Pets\nNo pets."]


def test_section_spanning_pages_starts_where_its_heading_is():
    pages = ["Doc\n1. Pets\nNo pets.", "Service dogs welcome.\n2. Parking\nFree."]
    sections = split_page_sections(pages)
    assert [(s.number, s.title, s.page) for s in sections] == [
        ("1", "Pets", 1),
        ("2", "Parking", 2),
    ]
    assert sections[0].text == "No pets. Service dogs welcome."


def test_window_page_is_the_page_of_its_first_sentence():
    page1 = " ".join(f"Pool rule {i} is short." for i in range(40))
    page2 = " ".join(f"Towel rule {i} is short." for i in range(40))
    chunks = chunk_pages([f"Doc\n1. Pool\n{page1}", page2], chunk_tokens=100, overlap_tokens=10)
    assert chunks[0].page == 1 and chunks[-1].page == 2
    assert all(c.section_number == "1" for c in chunks)


def test_no_headings_means_one_section_per_page():
    sections = split_page_sections(["Inn rules\nBe kind to staff.", "Breakfast at eight."])
    assert [(s.title, s.page, s.text) for s in sections] == [
        ("Inn rules (page 1)", 1, "Be kind to staff."),
        ("Inn rules (page 2)", 2, "Breakfast at eight."),
    ]


def test_markdown_heading_has_no_section_number():
    assert [s.number for s in split_sections("# Spa\nOpen.\n4. Pool\nWarm.")] == [None, "4"]


def test_extract_falls_back_to_pdfplumber_when_pypdf_fails(monkeypatch):
    import hotelflow.rag.chunking as chunking

    def broken(*_a, **_k):
        raise ValueError("pypdf can't read this")

    monkeypatch.setattr(chunking, "PdfReader", broken)
    pages = chunking.extract_pages(SEED / "lakeview-retreat-policies.pdf")
    assert len(pages) == 2 and "5. Parking" in pages[0]
