"""PDF text → sections → chunks (SPEC §7).

Heading first: the text is split into sections at headings, so a chunk never mixes two
topics and always knows its ``section_title``. A long section is then split into windows of
about ``chunk_tokens`` tokens with ``overlap_tokens`` overlap, on sentence boundaries where it
can.

Tokens are estimated from words (``TOKENS_PER_WORD``), so chunking stays a pure function with no
model download; e5-small truncates at 512 tokens, and 400 estimated tokens stay below that.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

TOKENS_PER_WORD = 1.35  # multilingual subword tokens per English word, measured on the demo PDFs
DEFAULT_CHUNK_TOKENS = 400
DEFAULT_OVERLAP_TOKENS = 60

# "5. Pets", "12. Quiet Hours", "3) Cancellation", "Section 4: Spa" (short, no full stop at end)
_NUMBERED = re.compile(r"^(?:section\s+)?(\d{1,2})\s*[.):]\s+(\S.{0,78})$", re.IGNORECASE)
_MARKDOWN = re.compile(r"^#{1,6}\s+(\S.{0,78})$")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Section:
    title: str
    text: str


@dataclass(frozen=True)
class Chunk:
    section_title: str
    content: str
    chunk_index: int


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text.split()) * TOKENS_PER_WORD)


def extract_pdf_text(source: Path | bytes) -> str:
    """Plain text of every page, page breaks kept as newlines (pypdf, SPEC §7)."""
    reader = PdfReader(io.BytesIO(source) if isinstance(source, bytes) else str(source))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _heading(line: str) -> str | None:
    line = line.strip()
    if m := _MARKDOWN.match(line):
        return m.group(1).strip()
    m = _NUMBERED.match(line)
    if m and not m.group(2).rstrip().endswith((".", ",", ";")) and len(m.group(2).split()) <= 8:
        title = m.group(2).strip()
        if title[:1].isupper():
            return title
    return None


def _join_lines(lines: list[str]) -> str:
    """Re-join lines wrapped by the PDF layout; keep blank-line paragraph breaks."""
    text = " ".join(line.strip() for line in lines if line.strip())
    return re.sub(r"\s+", " ", text).strip()


def split_sections(text: str, *, document_title: str = "") -> list[Section]:
    """Split at headings. Text before the first heading belongs to the document title."""
    lines = text.splitlines()
    sections: list[Section] = []
    title = document_title
    buf: list[str] = []
    if not title:
        # First non-empty line is the document title when it is not itself a heading.
        for i, line in enumerate(lines):
            if line.strip():
                if _heading(line) is None:
                    title = line.strip()
                    lines = lines[i + 1 :]
                break
    for line in lines:
        heading = _heading(line)
        if heading is not None:
            if _join_lines(buf):
                sections.append(Section(title or "Introduction", _join_lines(buf)))
            title, buf = heading, []
        else:
            buf.append(line)
    if _join_lines(buf):
        sections.append(Section(title or "Introduction", _join_lines(buf)))
    return sections


def _windows(text: str, chunk_tokens: int, overlap_tokens: int) -> list[str]:
    if estimate_tokens(text) <= chunk_tokens:
        return [text]
    sentences = [s for s in _SENTENCE_END.split(text) if s.strip()]
    # A single over-long sentence is split by words.
    units: list[str] = []
    max_words = max(1, int(chunk_tokens / TOKENS_PER_WORD))
    for s in sentences:
        words = s.split()
        if len(words) <= max_words:
            units.append(s)
        else:
            units += [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]

    windows: list[str] = []
    start = 0
    while start < len(units):
        end, size = start, 0
        while end < len(units) and (
            size + estimate_tokens(units[end]) <= chunk_tokens or end == start
        ):
            size += estimate_tokens(units[end])
            end += 1
        windows.append(" ".join(units[start:end]))
        if end >= len(units):
            break
        # Step back over whole sentences worth about `overlap_tokens`, but always move forward.
        back, overlap = end, 0
        while back - 1 > start and overlap + estimate_tokens(units[back - 1]) <= overlap_tokens:
            back -= 1
            overlap += estimate_tokens(units[back])
        start = back
    return windows


def chunk_sections(
    sections: list[Section],
    *,
    chunk_tokens: int = DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[Chunk]:
    if overlap_tokens >= chunk_tokens:
        raise ValueError("overlap must be smaller than the chunk size")
    chunks: list[Chunk] = []
    for section in sections:
        for window in _windows(section.text, chunk_tokens, overlap_tokens):
            chunks.append(Chunk(section.title, window, len(chunks)))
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
