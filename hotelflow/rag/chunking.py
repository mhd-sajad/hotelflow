"""PDF → pages → clean → sections → chunks (SPEC §7.1 stages 3–6, §7.2 metadata).

* **Extract** (stage 3): :func:`extract_pages` returns one text per page (pypdf; pdfplumber as a
  fallback when it is installed), so every chunk knows its page.
* **Clean** (stage 4): :func:`clean_pages` normalises whitespace and removes page-number lines
  and header/footer lines repeated on every page.
* **Section** (stage 5): :func:`split_page_sections` starts a section at every heading
  (``5. Parking``, ``Section 4: Spa``, markdown ``#``) and keeps its number and first page. A
  document without headings becomes one section per page.
* **Chunk** (stage 6): a long section is split into windows of about ``chunk_tokens`` tokens with
  ``overlap_tokens`` overlap, on sentence boundaries where it can. A chunk never mixes two
  sections; its page is the page its first sentence is on.

Tokens are estimated from words (``TOKENS_PER_WORD``), so chunking stays a pure function with no
model download; e5-small truncates at 512 tokens, and 400 estimated tokens stay below that.
"""

from __future__ import annotations

import io
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

TOKENS_PER_WORD = 1.35  # multilingual subword tokens per English word, measured on the demo PDFs
DEFAULT_CHUNK_TOKENS = 400
DEFAULT_OVERLAP_TOKENS = 60

# "5. Pets", "12. Quiet Hours", "3) Cancellation", "Section 4: Spa" (short, no full stop at end)
_NUMBERED = re.compile(r"^(?:section\s+)?(\d{1,2})\s*[.):]\s+(\S.{0,78})$", re.IGNORECASE)
_MARKDOWN = re.compile(r"^#{1,6}\s+(\S.{0,78})$")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# "3", "- 3 -", "Page 3", "Page 3 of 10", "3/10"
_PAGE_NUMBER = re.compile(
    r"^[-\u2013\s]*(?:page\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?[-\u2013\s]*$", re.I
)


@dataclass(frozen=True)
class Section:
    title: str
    text: str
    number: str | None = None  # "5" for "5. Pets"; None for markdown or untitled sections
    page: int = 1  # page the section starts on
    # (page, text) pieces of `text`, so a chunk can tell which page it starts on.
    parts: tuple[tuple[int, str], ...] = field(default=(), compare=False, repr=False)


@dataclass(frozen=True)
class Chunk:
    section_title: str
    content: str
    chunk_index: int
    section_number: str | None = None
    page: int = 1
    # Known tags (the manager FAQ knows its topic); empty = the enrich stage decides (§7.1).
    topic_tags: tuple[str, ...] = ()


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text.split()) * TOKENS_PER_WORD)


def extract_pages(source: Path | bytes) -> list[str]:
    """Text of every page, line breaks kept (pypdf; pdfplumber fallback if installed)."""
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    try:
        reader = PdfReader(io.BytesIO(data))
        return [(page.extract_text() or "") for page in reader.pages]
    except Exception:
        try:
            import pdfplumber  # type: ignore[import-not-found]  # optional (SPEC §7.1 fallback)
        except ImportError:
            raise
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return [(page.extract_text() or "") for page in pdf.pages]


def extract_pdf_text(source: Path | bytes) -> str:
    """Plain text of every page, page breaks kept as newlines (pypdf, SPEC §7)."""
    return "\n".join(extract_pages(source))


def _line_key(line: str) -> str:
    """Lines that differ only in digits ("Page 2", "Page 3") count as the same header/footer."""
    return re.sub(r"\d+", "#", line.strip().lower())


def clean_pages(pages: list[str]) -> list[str]:
    """Stage 4: normalise whitespace; drop page numbers and lines repeated on every page."""
    split = [[re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in p.splitlines()] for p in pages]
    repeated: set[str] = set()
    if len(split) >= 2:
        counts = Counter(k for lines in split for k in {_line_key(ln) for ln in lines if ln})
        repeated = {k for k, n in counts.items() if n == len(split)}
    return [
        "\n".join(
            ln
            for ln in lines
            if ln and not _PAGE_NUMBER.match(ln) and _line_key(ln) not in repeated
        )
        for lines in split
    ]


def _heading(line: str) -> tuple[str | None, str] | None:
    """``(section_number, title)`` when the line is a heading, else None."""
    line = line.strip()
    if m := _MARKDOWN.match(line):
        return None, m.group(1).strip()
    m = _NUMBERED.match(line)
    if m and not m.group(2).rstrip().endswith((".", ",", ";")) and len(m.group(2).split()) <= 8:
        title = m.group(2).strip()
        if title[:1].isupper():
            return m.group(1), title
    return None


def _join_lines(lines: list[str]) -> str:
    """Re-join lines wrapped by the PDF layout; keep blank-line paragraph breaks."""
    text = " ".join(line.strip() for line in lines if line.strip())
    return re.sub(r"\s+", " ", text).strip()


def split_sections(text: str, *, document_title: str = "") -> list[Section]:
    """Split one text (treated as a single page) at headings."""
    return split_page_sections([text], document_title=document_title)


def split_page_sections(pages: list[str], *, document_title: str = "") -> list[Section]:
    """Stage 5: split at headings across pages. Text before the first heading belongs to the
    document title. No heading anywhere ⇒ one section per page (SPEC §7.1)."""
    lines = [(n, line) for n, page in enumerate(pages, start=1) for line in page.splitlines()]
    title = document_title
    if not title:
        # First non-empty line is the document title when it is not itself a heading.
        for i, (_, line) in enumerate(lines):
            if line.strip():
                if _heading(line) is None:
                    title = line.strip()
                    lines = lines[i + 1 :]
                break

    if not any(_heading(line) for _, line in lines):
        by_page: dict[int, list[str]] = {}
        for n, line in lines:
            by_page.setdefault(n, []).append(line)
        multi = len(pages) > 1
        return [
            Section(
                f"{title or 'Page'} (page {n})" if multi else (title or "Introduction"),
                _join_lines(buf),
                page=n,
                parts=((n, _join_lines(buf)),),
            )
            for n, buf in sorted(by_page.items())
            if _join_lines(buf)
        ]

    sections: list[Section] = []
    number: str | None = None
    start_page = lines[0][0] if lines else 1
    buf: list[tuple[int, str]] = []

    def flush() -> None:
        parts: list[tuple[int, str]] = []
        for page in dict.fromkeys(n for n, _ in buf):
            if joined := _join_lines([ln for n, ln in buf if n == page]):
                parts.append((page, joined))
        if parts:
            sections.append(
                Section(
                    title or "Introduction",
                    " ".join(p for _, p in parts),
                    number=number,
                    page=start_page,
                    parts=tuple(parts),
                )
            )

    for n, line in lines:
        heading = _heading(line)
        if heading is not None:
            flush()
            (number, title), start_page, buf = heading, n, []
        else:
            buf.append((n, line))
    flush()
    return sections


def _units(section: Section, chunk_tokens: int) -> list[tuple[int, str]]:
    """Sentences (an over-long one split by words), each with the page it is on."""
    parts = section.parts or ((section.page, section.text),)
    max_words = max(1, int(chunk_tokens / TOKENS_PER_WORD))
    units: list[tuple[int, str]] = []
    for page, text in parts:
        for s in (s for s in _SENTENCE_END.split(text) if s.strip()):
            words = s.split()
            if len(words) <= max_words:
                units.append((page, s))
            else:
                units += [
                    (page, " ".join(words[i : i + max_words]))
                    for i in range(0, len(words), max_words)
                ]
    return units


def _windows(section: Section, chunk_tokens: int, overlap_tokens: int) -> list[tuple[int, str]]:
    """``(page, text)`` windows of one section."""
    first_page = (section.parts or ((section.page, section.text),))[0][0]
    if estimate_tokens(section.text) <= chunk_tokens:
        return [(first_page, section.text)]
    units = _units(section, chunk_tokens)
    windows: list[tuple[int, str]] = []
    start = 0
    while start < len(units):
        end, size = start, 0
        while end < len(units) and (
            size + estimate_tokens(units[end][1]) <= chunk_tokens or end == start
        ):
            size += estimate_tokens(units[end][1])
            end += 1
        windows.append((units[start][0], " ".join(u for _, u in units[start:end])))
        if end >= len(units):
            break
        # Step back over whole sentences worth about `overlap_tokens`, but always move forward.
        back, overlap = end, 0
        while back - 1 > start and overlap + estimate_tokens(units[back - 1][1]) <= overlap_tokens:
            back -= 1
            overlap += estimate_tokens(units[back][1])
        start = back
    return windows


def chunk_sections(
    sections: list[Section],
    *,
    chunk_tokens: int = DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[Chunk]:
    """Stage 6. Every chunk keeps its section's title and number and its own start page."""
    if overlap_tokens >= chunk_tokens:
        raise ValueError("overlap must be smaller than the chunk size")
    chunks: list[Chunk] = []
    for section in sections:
        for page, window in _windows(section, chunk_tokens, overlap_tokens):
            chunks.append(
                Chunk(
                    section.title,
                    window,
                    len(chunks),
                    section_number=section.number,
                    page=page,
                )
            )
    return chunks


def chunk_text(
    text: str,
    *,
    document_title: str = "",
    chunk_tokens: int = DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[Chunk]:
    return chunk_sections(
        split_sections(text, document_title=document_title),
        chunk_tokens=chunk_tokens,
        overlap_tokens=overlap_tokens,
    )


def chunk_pages(
    pages: list[str],
    *,
    document_title: str = "",
    chunk_tokens: int = DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[Chunk]:
    """Stages 4–6 on extracted pages: clean, section, chunk."""
    return chunk_sections(
        split_page_sections(clean_pages(pages), document_title=document_title),
        chunk_tokens=chunk_tokens,
        overlap_tokens=overlap_tokens,
    )
