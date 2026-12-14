"""Ingestion: PDF or manager FAQ → chunks → embeddings → ``doc_chunks`` (SPEC §7.1, BR-62).

A new upload of the same document (same ``kind`` and ``filename``) replaces the previous
version's chunks in one transaction, so retrieval never sees a half-written document.

``uv run python -m hotelflow.rag.ingest --demo`` ingests both demo PDFs from
``hotelflow/db/seed/`` (run after ``python -m hotelflow.db.seed``).
"""

from __future__ import annotations

import argparse
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sqlalchemy import Engine, delete, func, select, text

from hotelflow.db.models import DocChunk, Document
from hotelflow.db.session import tenant_session
from hotelflow.llm import tracing
from hotelflow.rag.chunking import Chunk, chunk_text, extract_pdf_text
from hotelflow.rag.embed import Embedder, default_embedder, passage_text
from hotelflow.tools.context import ToolContext

DocumentKind = Literal["policy_pdf", "manager_faq"]
SEED_DIR = Path(__file__).resolve().parents[1] / "db" / "seed"
DEMO_PDFS = {
    "sunrise-inn": "sunrise-inn-policies.pdf",
    "lakeview-retreat": "lakeview-retreat-policies.pdf",
}


@dataclass(frozen=True)
class IngestResult:
    document_id: uuid.UUID
    version: int
    chunks: int
    sections: list[str]


def ingest_chunks(
    ctx: ToolContext,
    *,
    filename: str,
    kind: DocumentKind,
    chunks: list[Chunk],
    embedder: Embedder,
    engine: Engine | None = None,
) -> IngestResult:
    if ctx.role not in ("manager", "system"):
        raise PermissionError(f"role {ctx.role!r} may not ingest documents (SEC-05)")
    if not chunks:
        raise ValueError(f"{filename}: no text found to ingest")
    with tracing.observe(
        "rag.ingest",
        "span",
        input={"filename": filename, "kind": kind, "chunks": len(chunks)},
        metadata={"embedding_model": embedder.name},
    ) as span:
        # Embed outside the transaction: it is the slow part.
        vectors = embedder.embed_passages(
            [passage_text(c.section_title, c.content) for c in chunks]
        )
        with tenant_session(ctx.hotel_id, engine) as s:
            # Serialise uploads of the same document so versions don't clash.
            s.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"doc:{ctx.hotel_id}:{kind}:{filename}"},
            )
            same = (
                Document.hotel_id == ctx.hotel_id,
                Document.kind == kind,
                Document.filename == filename,
            )
            previous = s.scalar(select(func.max(Document.version)).where(*same)) or 0
            # Old versions go; their chunks go with them (ON DELETE CASCADE).
            s.execute(delete(Document).where(*same))
            doc = Document(
                hotel_id=ctx.hotel_id,
                filename=filename,
                kind=kind,
                version=previous + 1,
                status="ready",
            )
            s.add(doc)
            s.flush()
            s.add_all(
                DocChunk(
                    hotel_id=ctx.hotel_id,
                    document_id=doc.id,
                    section_title=c.section_title,
                    content=c.content,
                    embedding=v,
                    chunk_index=c.chunk_index,
                )
                for c, v in zip(chunks, vectors, strict=True)
            )
        sections = list(dict.fromkeys(c.section_title for c in chunks))
        span.update(output={"document_id": str(doc.id), "version": doc.version})
    return IngestResult(doc.id, doc.version, len(chunks), sections)


def ingest_pdf(
    ctx: ToolContext,
    source: Path | bytes,
    *,
    filename: str | None = None,
    embedder: Embedder | None = None,
    engine: Engine | None = None,
) -> IngestResult:
    name = filename or (source.name if isinstance(source, Path) else "upload.pdf")
    chunks = chunk_text(extract_pdf_text(source))
    return ingest_chunks(
        ctx,
        filename=name,
        kind="policy_pdf",
        chunks=chunks,
        embedder=embedder or default_embedder(),
        engine=engine,
    )


def ingest_demo_pdfs(embedder: Embedder | None = None, engine: Engine | None = None) -> None:
    from hotelflow.db.seed import demo_hotel_id

    emb = embedder or default_embedder()
    for slug, filename in DEMO_PDFS.items():
        ctx = ToolContext(hotel_id=demo_hotel_id(slug), role="system")
        with tracing.trace_turn("ingest.demo_pdf", tracing.TraceScope(ctx.hotel_id)):
            result = ingest_pdf(ctx, SEED_DIR / filename, embedder=emb, engine=engine)
        print(f"{slug}: {filename} v{result.version}, {result.chunks} chunks")
    tracing.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest policy PDFs (SPEC §7)")
    parser.add_argument("--demo", action="store_true", help="ingest both demo hotel PDFs")
    if not parser.parse_args().demo:
        parser.error("only --demo is supported from the command line (uploads use the API)")
    ingest_demo_pdfs()
