"""Ingestion pipeline: upload → … → coverage check, in the 10 stages of SPEC §7.1 (AC-17).

Every stage is a Langfuse span (``ingest.<stage>``) under one ``rag.ingest`` span, and the
document row's ``status`` follows the work:

    uploaded ──▶ processing ──▶ ready ──▶ superseded (when a newer version goes live)
                     └────────▶ failed  (with ``error``; the previous version stays live)

1. **upload**: :func:`register_upload` adds the ``documents`` row (``uploaded``) as version n+1
   of the document named by ``(kind, filename)``. The API calls this, then runs the rest as a
   background job (Day 5); :func:`ingest_pdf` does both in one call.
2. **validate**: PDF type, ≤ 10 MB, ≤ 50 pages; ``content_hash`` = sha256 of the bytes. If the
   same hash is already live (``ready``) or being processed, the upload is **skipped**: its row
   is removed and the result points at the live document.
3. **extract**: text per page (pypdf, pdfplumber fallback). No text ⇒ "scanned PDF" failure.
4. **clean**, 5. **section**, 6. **chunk**: :mod:`hotelflow.rag.chunking`.
7. **enrich**: per chunk ``section_number``, ``page``, ``document_version``, ``language``,
   ``topic_tags`` (:mod:`hotelflow.rag.topics`; keyword rules, optional LLM tagger).
8. **embed**: e5 ``passage:`` vectors, in batch, outside any transaction.
9. **store and switch**: insert the chunks under the new (still ``processing``) document, then
   in **one transaction** mark it ``ready`` and the previous live version ``superseded``, so a
   guest never sees a half-loaded document. Any failure before this leaves the old version live.
10. **coverage**: when a gateway is given, the BR-61 checklist runs against the new version.
    A failure is logged; the document stays ``ready``.

The manager FAQ (BR-62) enters at stage 2 with ready-made chunks (:func:`ingest_chunks`): its
hash is taken over the chunk texts and stages 3–6 are skipped.

``uv run python -m hotelflow.rag.ingest --demo`` ingests both demo PDFs from
``hotelflow/db/seed/`` (run after ``python -m hotelflow.db.seed``).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pypdf import PdfReader
from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.exc import IntegrityError

from hotelflow.db.models import DocChunk, Document
from hotelflow.db.session import tenant_session
from hotelflow.llm import tracing
from hotelflow.rag import chunking
from hotelflow.rag.chunking import Chunk
from hotelflow.rag.embed import Embedder, default_embedder, passage_text
from hotelflow.rag.topics import detect_language, tag_chunk
from hotelflow.tools.context import ToolContext

if TYPE_CHECKING:
    from hotelflow.llm.gateway import LLMGateway
    from hotelflow.rag.coverage import CoverageResult

DocumentKind = Literal["policy_pdf", "manager_faq"]
SEED_DIR = Path(__file__).resolve().parents[1] / "db" / "seed"
DEMO_PDFS = {
    "sunrise-inn": "sunrise-inn-policies.pdf",
    "lakeview-retreat": "lakeview-retreat-policies.pdf",
}

MAX_PDF_BYTES = 10 * 1024 * 1024  # SPEC §7.1 stage 2
MAX_PDF_PAGES = 50
MIN_TEXT_CHARS_PER_PAGE = 20  # fewer letters than this on average ⇒ scanned (image-only) PDF
WRITER_ROLES = ("manager", "system")  # guests never upload (SEC-05)

MSG_NOT_PDF = "This file is not a PDF. Please upload the policy document as a PDF."
MSG_TOO_LARGE = "The PDF is larger than 10 MB. Please upload a smaller file."
MSG_TOO_MANY_PAGES = "The PDF has more than 50 pages. Please upload a shorter document."
MSG_UNREADABLE = "The PDF could not be opened. It may be damaged or password-protected."
MSG_SCANNED = "Scanned PDF: text can't be read; OCR is Coming soon. Please upload a text PDF."
MSG_NO_TEXT = "No text found to ingest."
MSG_INTERNAL = "Something went wrong while processing the document ({stage}). Please try again."

Stage = Literal[
    "upload",
    "validate",
    "extract",
    "clean",
    "section",
    "chunk",
    "enrich",
    "embed",
    "store_switch",
    "coverage",
]


class IngestError(Exception):
    """A stage failed with a message the manager can read (stored in ``documents.error``)."""

    def __init__(self, stage: Stage, message: str) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message


@dataclass(frozen=True)
class IngestResult:
    document_id: uuid.UUID
    version: int
    chunks: int
    sections: list[str]
    # skipped = same file already live; superseded = a newer upload went live first
    status: Literal["ready", "skipped", "failed", "superseded"] = "ready"
    error: str | None = None
    failed_stage: Stage | None = None
    content_hash: str | None = None
    coverage: list[CoverageResult] = field(default_factory=list)


def _require_writer(ctx: ToolContext) -> None:
    if ctx.role not in WRITER_ROLES:
        raise PermissionError(f"role {ctx.role!r} may not ingest documents (SEC-05)")


@contextmanager
def _stage(name: Stage, **input: Any) -> Iterator[Any]:
    """One Langfuse span per pipeline stage (SPEC §7.1)."""
    with tracing.observe(f"ingest.{name}", "span", input=input or None) as span:
        yield span


def _lock(s: Any, ctx: ToolContext, kind: str, filename: str) -> None:
    """Serialise version numbering and switching of one document (kind + filename)."""
    s.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"doc:{ctx.hotel_id}:{kind}:{filename}"},
    )


# --------------------------------------------------------------------------- stage 1


def register_upload(
    ctx: ToolContext, *, filename: str, kind: DocumentKind, engine: Engine | None = None
) -> tuple[uuid.UUID, int]:
    """Stage 1: a new ``uploaded`` row, version = latest version of this document + 1."""
    _require_writer(ctx)
    with _stage("upload", filename=filename, kind=kind) as span:
        with tenant_session(ctx.hotel_id, engine) as s:
            _lock(s, ctx, kind, filename)
            latest = s.scalar(
                select(func.max(Document.version)).where(
                    Document.hotel_id == ctx.hotel_id,
                    Document.kind == kind,
                    Document.filename == filename,
                )
            )
            doc = Document(
                hotel_id=ctx.hotel_id,
                filename=filename,
                kind=kind,
                version=(latest or 0) + 1,
                status="uploaded",
            )
            s.add(doc)
            s.flush()
        span.update(output={"document_id": str(doc.id), "version": doc.version})
    return doc.id, doc.version


# --------------------------------------------------------------------------- stage 2


def validate_pdf(data: bytes) -> int:
    """Stage 2 checks on the bytes. Returns the page count or raises :class:`IngestError`."""
    if not data.lstrip()[:5] == b"%PDF-":
        raise IngestError("validate", MSG_NOT_PDF)
    if len(data) > MAX_PDF_BYTES:
        raise IngestError("validate", MSG_TOO_LARGE)
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise IngestError("validate", MSG_UNREADABLE)
        pages = len(reader.pages)
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError("validate", MSG_UNREADABLE) from exc
    if pages > MAX_PDF_PAGES:
        raise IngestError("validate", MSG_TOO_MANY_PAGES)
    if pages == 0:
        raise IngestError("validate", MSG_UNREADABLE)
    return pages


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def chunks_hash(chunks: list[Chunk]) -> str:
    """Hash of ready-made chunks (manager FAQ): same answers ⇒ same hash ⇒ skipped."""
    h = hashlib.sha256()
    for c in chunks:
        h.update(f"{c.section_title}\x1f{c.content}\x1e".encode())
    return h.hexdigest()


def _live_with_hash(ctx: ToolContext, digest: str, engine: Engine | None) -> Document | None:
    with tenant_session(ctx.hotel_id, engine) as s:
        return s.scalars(
            select(Document).where(
                Document.hotel_id == ctx.hotel_id,
                Document.content_hash == digest,
                Document.status.in_(("processing", "ready")),
            )
        ).first()


def _claim_hash(
    ctx: ToolContext, doc_id: uuid.UUID, digest: str, page_count: int | None, engine: Engine | None
) -> Document | None:
    """Set the hash and ``processing``. Returns the live duplicate instead if there is one.

    The partial unique index ``documents_hotel_hash_live`` makes this race-free: of two
    concurrent uploads of the same file only one can hold the hash while processing/ready.
    """
    if (dup := _live_with_hash(ctx, digest, engine)) is not None:
        return dup
    try:
        with tenant_session(ctx.hotel_id, engine) as s:
            s.execute(
                update(Document)
                .where(Document.hotel_id == ctx.hotel_id, Document.id == doc_id)
                .values(status="processing", content_hash=digest, page_count=page_count)
            )
    except IntegrityError:
        if (dup := _live_with_hash(ctx, digest, engine)) is not None:
            return dup
        raise
    return None


def _drop_upload(ctx: ToolContext, doc_id: uuid.UUID, engine: Engine | None) -> None:
    with tenant_session(ctx.hotel_id, engine) as s:
        s.execute(delete(Document).where(Document.hotel_id == ctx.hotel_id, Document.id == doc_id))


def _skipped(dup: Document) -> IngestResult:
    return IngestResult(
        document_id=dup.id,
        version=dup.version,
        chunks=0,
        sections=[],
        status="skipped",
        content_hash=dup.content_hash,
    )


# --------------------------------------------------------------------------- stages 3-6


def extract_and_chunk(
    data: bytes,
    *,
    chunk_tokens: int = chunking.DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = chunking.DEFAULT_OVERLAP_TOKENS,
) -> list[Chunk]:
    """Stages 3–6, each its own span."""
    with _stage("extract") as span:
        try:
            pages = chunking.extract_pages(data)
        except Exception as exc:
            raise IngestError("extract", MSG_UNREADABLE) from exc
        letters = sum(ch.isalpha() for p in pages for ch in p)
        span.update(output={"pages": len(pages), "letters": letters})
        if letters < MIN_TEXT_CHARS_PER_PAGE * max(1, len(pages)):
            raise IngestError("extract", MSG_SCANNED)
    with _stage("clean") as span:
        cleaned = chunking.clean_pages(pages)
        span.update(
            output={"chars_before": sum(map(len, pages)), "chars_after": sum(map(len, cleaned))}
        )
    with _stage("section") as span:
        sections = chunking.split_page_sections(cleaned)
        span.update(output=[f"{s.number or '-'} {s.title} (p{s.page})" for s in sections])
    with _stage("chunk", chunk_tokens=chunk_tokens, overlap_tokens=overlap_tokens) as span:
        chunks = chunking.chunk_sections(
            sections, chunk_tokens=chunk_tokens, overlap_tokens=overlap_tokens
        )
        span.update(output={"chunks": len(chunks)})
    if not chunks:
        raise IngestError("chunk", MSG_NO_TEXT)
    return chunks


# --------------------------------------------------------------------------- stages 7-9


@dataclass(frozen=True)
class EnrichedChunk:
    chunk: Chunk
    topic_tags: list[str]
    tag_source: str
    language: str


def enrich(chunks: list[Chunk], *, tagger: LLMGateway | None = None) -> list[EnrichedChunk]:
    """Stage 7: topic tags (given tags win, e.g. the manager FAQ) and language per chunk."""
    with _stage("enrich", chunks=len(chunks), llm_tagger=tagger is not None) as span:
        out: list[EnrichedChunk] = []
        for c in chunks:
            if c.topic_tags:
                tags, source = list(c.topic_tags), "given"
            else:
                tags, source = tag_chunk(c.section_title, c.content, gateway=tagger)
            out.append(EnrichedChunk(c, tags, source, detect_language(c.content)))
        span.update(
            output=[
                {"section": e.chunk.section_title, "tags": e.topic_tags, "source": e.tag_source}
                for e in out
            ]
        )
    return out


def _embed(chunks: list[EnrichedChunk], embedder: Embedder) -> list[list[float]]:
    with _stage("embed", chunks=len(chunks), model=embedder.name):
        try:
            return embedder.embed_passages(
                [passage_text(e.chunk.section_title, e.chunk.content) for e in chunks]
            )
        except Exception as exc:
            raise IngestError("embed", MSG_INTERNAL.format(stage="embed")) from exc


def _store_and_switch(
    ctx: ToolContext,
    *,
    doc_id: uuid.UUID,
    version: int,
    kind: str,
    filename: str,
    chunks: list[EnrichedChunk],
    vectors: list[list[float]],
    engine: Engine | None,
    before_switch: Callable[[], None] | None = None,
) -> Literal["ready", "superseded"]:
    """Stage 9. Chunks first (invisible: the document is still ``processing``), then one
    transaction that makes the new version live and the old one ``superseded``."""
    with _stage("store_switch", document_id=str(doc_id), version=version) as span:
        with tenant_session(ctx.hotel_id, engine) as s:
            s.add_all(
                DocChunk(
                    hotel_id=ctx.hotel_id,
                    document_id=doc_id,
                    document_version=version,
                    section_number=e.chunk.section_number,
                    section_title=e.chunk.section_title,
                    page=e.chunk.page,
                    topic_tags=e.topic_tags,
                    language=e.language,
                    content=e.chunk.content,
                    embedding=v,
                    chunk_index=e.chunk.chunk_index,
                )
                for e, v in zip(chunks, vectors, strict=True)
            )
        if before_switch is not None:
            before_switch()  # test hook: fail between insert and switch
        with tenant_session(ctx.hotel_id, engine) as s:
            _lock(s, ctx, kind, filename)
            same = (
                Document.hotel_id == ctx.hotel_id,
                Document.kind == kind,
                Document.filename == filename,
            )
            live = s.scalars(select(Document).where(*same, Document.status == "ready")).first()
            if live is not None and live.version > version:
                # A newer upload finished first: this one never goes live.
                final: Literal["ready", "superseded"] = "superseded"
            else:
                final = "ready"
                s.execute(
                    update(Document)
                    .where(*same, Document.status == "ready", Document.id != doc_id)
                    .values(status="superseded")
                )
            s.execute(
                update(Document)
                .where(Document.hotel_id == ctx.hotel_id, Document.id == doc_id)
                .values(status=final, error=None)
            )
        span.update(
            output={
                "status": final,
                "superseded_version": live.version if live and final == "ready" else None,
            }
        )
    return final


def _fail(
    ctx: ToolContext, doc_id: uuid.UUID, stage: Stage, message: str, engine: Engine | None
) -> None:
    """``failed`` with the message; its partial chunks go. Other versions are untouched."""
    with tenant_session(ctx.hotel_id, engine) as s:
        s.execute(
            delete(DocChunk).where(
                DocChunk.hotel_id == ctx.hotel_id, DocChunk.document_id == doc_id
            )
        )
        s.execute(
            update(Document)
            .where(Document.hotel_id == ctx.hotel_id, Document.id == doc_id)
            .values(status="failed", error=message)
        )


# --------------------------------------------------------------------------- the pipeline


def _run(
    ctx: ToolContext,
    *,
    doc_id: uuid.UUID,
    version: int,
    kind: DocumentKind,
    filename: str,
    digest: str,
    page_count: int | None,
    make_chunks: Callable[[], list[Chunk]],
    embedder: Embedder,
    engine: Engine | None,
    tagger: LLMGateway | None,
    coverage_gateway: LLMGateway | None,
    before_switch: Callable[[], None] | None = None,
) -> IngestResult:
    """Stages 2 (hash claim) to 10, with the failure rule of SPEC §7.1."""
    stage: Stage = "validate"
    try:
        with tracing.observe(
            "ingest.validate.content_hash", "span", input={"content_hash": digest}
        ) as span:
            dup = _claim_hash(ctx, doc_id, digest, page_count, engine)
            span.update(output={"duplicate_of": str(dup.id) if dup else None})
        if dup is not None:
            _drop_upload(ctx, doc_id, engine)
            return _skipped(dup)
        stage = "chunk"
        chunks = make_chunks()
        stage = "enrich"
        enriched = enrich(chunks, tagger=tagger)
        stage = "embed"
        vectors = _embed(enriched, embedder)
        stage = "store_switch"
        final = _store_and_switch(
            ctx,
            doc_id=doc_id,
            version=version,
            kind=kind,
            filename=filename,
            chunks=enriched,
            vectors=vectors,
            engine=engine,
            before_switch=before_switch,
        )
    except IngestError as exc:
        _fail(ctx, doc_id, exc.stage, exc.message, engine)
        return _failed(doc_id, version, exc.stage, exc.message, digest)
    except Exception as exc:
        message = MSG_INTERNAL.format(stage=stage)
        with tracing.observe(f"ingest.{stage}.error", "span") as span:
            span.update(output={"error": type(exc).__name__}, level="ERROR")
        _fail(ctx, doc_id, stage, message, engine)
        return _failed(doc_id, version, stage, message, digest)

    result = IngestResult(
        document_id=doc_id,
        version=version,
        chunks=len(chunks),
        sections=list(dict.fromkeys(c.section_title for c in chunks)),
        status=final,
        content_hash=digest,
    )
    if coverage_gateway is not None and final == "ready":
        result = replace(result, coverage=_coverage(ctx, coverage_gateway, embedder, engine))
    return result


def _failed(
    doc_id: uuid.UUID, version: int, stage: Stage, message: str, digest: str | None
) -> IngestResult:
    return IngestResult(
        document_id=doc_id,
        version=version,
        chunks=0,
        sections=[],
        status="failed",
        error=message,
        failed_stage=stage,
        content_hash=digest,
    )


def _coverage(
    ctx: ToolContext, gateway: LLMGateway, embedder: Embedder, engine: Engine | None
) -> list[CoverageResult]:
    """Stage 10. A failure is logged on the span; the document stays ``ready``."""
    from hotelflow.rag.coverage import run_coverage_check  # coverage imports this module

    with _stage("coverage") as span:
        try:
            results = run_coverage_check(ctx, gateway=gateway, embedder=embedder, engine=engine)
        except Exception as exc:
            span.update(output={"error": type(exc).__name__}, level="WARNING")
            return []
        span.update(output={"missing": [r.key for r in results if r.status == "missing"]})
        return results


def process_pdf(
    ctx: ToolContext,
    doc_id: uuid.UUID,
    data: bytes,
    *,
    embedder: Embedder | None = None,
    engine: Engine | None = None,
    tagger: LLMGateway | None = None,
    coverage_gateway: LLMGateway | None = None,
    before_switch: Callable[[], None] | None = None,
) -> IngestResult:
    """Stages 2–10 for an uploaded PDF (the background job)."""
    _require_writer(ctx)
    with tenant_session(ctx.hotel_id, engine) as s:
        doc = s.get(Document, doc_id)
        if doc is None or doc.status != "uploaded":
            raise ValueError(f"document {doc_id} is not waiting to be processed")
        version, kind, filename = doc.version, doc.kind, doc.filename

    with tracing.observe(
        "rag.ingest",
        "span",
        input={"filename": filename, "kind": kind, "version": version, "bytes": len(data)},
        metadata={"embedding_model": (embedder or default_embedder()).name},
    ) as root:
        digest = content_hash(data)
        try:
            with _stage("validate", bytes=len(data)) as span:
                page_count = validate_pdf(data)
                span.update(output={"pages": page_count})
        except IngestError as exc:
            _fail(ctx, doc_id, exc.stage, exc.message, engine)
            result = _failed(doc_id, version, exc.stage, exc.message, None)
        else:
            result = _run(
                ctx,
                doc_id=doc_id,
                version=version,
                kind=kind,  # type: ignore[arg-type]
                filename=filename,
                digest=digest,
                page_count=page_count,
                make_chunks=lambda: extract_and_chunk(data),
                embedder=embedder or default_embedder(),
                engine=engine,
                tagger=tagger,
                coverage_gateway=coverage_gateway,
                before_switch=before_switch,
            )
        root.update(output=_summary(result))
        if result.status == "failed":
            root.update(level="WARNING", status_message=result.error)
    return result


def _summary(r: IngestResult) -> dict[str, Any]:
    return {
        "status": r.status,
        "document_id": str(r.document_id),
        "version": r.version,
        "chunks": r.chunks,
        "error": r.error,
    }


def ingest_pdf(
    ctx: ToolContext,
    source: Path | bytes,
    *,
    filename: str | None = None,
    embedder: Embedder | None = None,
    engine: Engine | None = None,
    tagger: LLMGateway | None = None,
    coverage_gateway: LLMGateway | None = None,
) -> IngestResult:
    """Stages 1–10 in one call (CLI, notebooks, tests)."""
    name = filename or (source.name if isinstance(source, Path) else "upload.pdf")
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    doc_id, _ = register_upload(ctx, filename=name, kind="policy_pdf", engine=engine)
    return process_pdf(
        ctx,
        doc_id,
        data,
        embedder=embedder,
        engine=engine,
        tagger=tagger,
        coverage_gateway=coverage_gateway,
    )


def ingest_chunks(
    ctx: ToolContext,
    *,
    filename: str,
    kind: DocumentKind,
    chunks: list[Chunk],
    embedder: Embedder,
    engine: Engine | None = None,
    tagger: LLMGateway | None = None,
) -> IngestResult:
    """Ready-made chunks (the manager FAQ, tests): stages 1, 2 (hash), 7–9."""
    _require_writer(ctx)
    if not chunks:
        raise ValueError(f"{filename}: no text found to ingest")
    doc_id, version = register_upload(ctx, filename=filename, kind=kind, engine=engine)
    with tracing.observe(
        "rag.ingest",
        "span",
        input={"filename": filename, "kind": kind, "version": version, "chunks": len(chunks)},
        metadata={"embedding_model": embedder.name},
    ) as root:
        result = _run(
            ctx,
            doc_id=doc_id,
            version=version,
            kind=kind,
            filename=filename,
            digest=chunks_hash(chunks),
            page_count=None,
            make_chunks=lambda: chunks,
            embedder=embedder,
            engine=engine,
            tagger=tagger,
            coverage_gateway=None,
        )
        root.update(output=_summary(result))
    return result


def ingest_demo_pdfs(embedder: Embedder | None = None, engine: Engine | None = None) -> None:
    from hotelflow.db.seed import demo_hotel_id, seed_demo_hotels

    if not seed_demo_hotels():  # demo hotels removed on purpose (demo_data remove-demo-hotels)
        print("SEED_DEMO_HOTELS=false: demo PDFs not ingested")
        return
    emb = embedder or default_embedder()
    for slug, filename in DEMO_PDFS.items():
        ctx = ToolContext(hotel_id=demo_hotel_id(slug), role="system")
        with tracing.trace_turn("ingest.demo_pdf", tracing.TraceScope(ctx.hotel_id)):
            result = ingest_pdf(ctx, SEED_DIR / filename, embedder=emb, engine=engine)
        detail = result.error or f"{result.chunks} chunks"
        print(f"{slug}: {filename} v{result.version} {result.status}, {detail}")
    tracing.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest policy PDFs (SPEC §7)")
    parser.add_argument("--demo", action="store_true", help="ingest both demo hotel PDFs")
    if not parser.parse_args().demo:
        parser.error("only --demo is supported from the command line (uploads use the API)")
    ingest_demo_pdfs()
