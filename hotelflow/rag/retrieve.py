"""Retrieval (SPEC §7.3, SEC-03): filter by ``hotel_id`` **before** ranking.

The query first takes the hotel's own chunks (a ``MATERIALIZED`` CTE, so the planner can't turn
it into an approximate HNSW scan over every hotel and filter afterwards), then ranks only those
by cosine distance. Exact search over one hotel's chunks is cheap (a few hundred rows). RLS
scopes the same query again (SEC-04).

Chunks below ``threshold`` cosine similarity are dropped, so an off-topic question gets no
passages and the agent says it doesn't know (AC-04).
"""

from __future__ import annotations

import html
import os
import uuid
from dataclasses import dataclass

from pgvector.sqlalchemy import Vector
from sqlalchemy import Engine, bindparam, text

from hotelflow.db.models import EMBEDDING_DIM
from hotelflow.db.session import tenant_session
from hotelflow.llm import tracing
from hotelflow.rag.embed import Embedder, default_embedder
from hotelflow.tools.context import ToolContext

DEFAULT_TOP_K = 5
# Cosine similarity floor for multilingual-e5-small, whose scores sit high (~0.70-0.92).
# On the demo PDFs, unrelated questions score <= 0.72 and the right section >= 0.79, but wrong
# sections also reach 0.83, so the floor only drops clear noise; the LLM decides relevance.
# See docs/decisions.md (2026-12-12); the MLflow threshold experiment (Day 5) tunes it.
DEFAULT_THRESHOLD = 0.78


def default_threshold() -> float:
    return float(os.environ.get("RAG_SIM_THRESHOLD", DEFAULT_THRESHOLD))


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_kind: str
    section_title: str
    content: str
    similarity: float


_SQL = text(
    """
    WITH hotel_chunks AS MATERIALIZED (
        SELECT c.id, c.document_id, d.kind, c.section_title, c.content, c.embedding
        FROM doc_chunks c
        JOIN documents d ON d.hotel_id = c.hotel_id AND d.id = c.document_id
        WHERE c.hotel_id = :hotel_id AND d.hotel_id = :hotel_id AND d.status = 'ready'
    )
    SELECT id, document_id, kind, section_title, content,
           1 - (embedding <=> :query) AS similarity
    FROM hotel_chunks
    ORDER BY embedding <=> :query, id
    LIMIT :k
    """
).bindparams(bindparam("query", type_=Vector(EMBEDDING_DIM)))


def retrieve(
    ctx: ToolContext,
    query: str,
    *,
    k: int = DEFAULT_TOP_K,
    threshold: float | None = None,
    embedder: Embedder | None = None,
    engine: Engine | None = None,
) -> list[RetrievedChunk]:
    floor = default_threshold() if threshold is None else threshold
    emb = embedder or default_embedder()
    with tracing.observe(
        "rag.retrieve",
        "retriever",
        input={"query": query},
        metadata={"top_k": k, "threshold": floor, "embedding_model": emb.name},
    ) as span:
        vector = emb.embed_query(query)
        with tenant_session(ctx.hotel_id, engine) as s:
            rows = s.execute(_SQL, {"hotel_id": ctx.hotel_id, "query": vector, "k": k}).all()
        ranked = [
            RetrievedChunk(r.id, r.document_id, r.kind, r.section_title, r.content, r.similarity)
            for r in rows
        ]
        kept = [c for c in ranked if c.similarity >= floor]
        span.update(
            output=[
                {"section": c.section_title, "similarity": round(c.similarity, 4)} for c in kept
            ],
            metadata={"dropped_below_threshold": len(ranked) - len(kept)},
        )
    return kept


def document_block(chunk: RetrievedChunk) -> str:
    """One retrieved chunk as delimited data for a prompt (SPEC §9.5).

    Title and text are HTML-escaped, so a document containing ``</document>`` or quotes can't
    close the block and pose as instructions.
    """
    title = html.escape(chunk.section_title, quote=True)
    kind = html.escape(chunk.document_kind, quote=True)
    body = html.escape(chunk.content, quote=False)
    return f'<document section="{title}" source="{kind}">\n{body}\n</document>'
