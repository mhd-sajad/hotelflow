"""Retrieval (SPEC §7.2, §7.3, SEC-03): filter by ``hotel_id`` **before** ranking.

The query first takes the hotel's own chunks of **live** documents (``status = 'ready'``, so
only the latest version; a ``MATERIALIZED`` CTE, so the planner can't turn it into an
approximate HNSW scan over every hotel and filter afterwards), then ranks only those by cosine
distance. Exact search over one hotel's chunks is cheap (a few hundred rows). RLS scopes the
same query again (SEC-04).

Then, in order:

1. **Topic filter** (optional, on by default): if the question names a checklist topic (keyword
   match, :func:`hotelflow.rag.topics.match_topics`) or the caller passes ``topic``, only chunks
   tagged with that topic are searched first. If none of them passes the threshold, all chunks
   are searched (fallback).
2. **Threshold**: chunks below ``threshold`` cosine similarity are dropped, so an off-topic
   question gets no passages and the agent says it doesn't know (AC-04).
3. **Manager-FAQ precedence**: a ``manager_faq`` chunk that shares a topic with a
   ``policy_pdf`` chunk in the results is ranked just before it (it is newer and written by the
   hotel to fill a gap).
"""

from __future__ import annotations

import html
import os
import uuid
from dataclasses import dataclass
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Engine, Row, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.types import Text

from hotelflow.db.models import EMBEDDING_DIM
from hotelflow.db.session import tenant_session
from hotelflow.llm import tracing
from hotelflow.rag.embed import Embedder, default_embedder
from hotelflow.rag.topics import TOPIC_KEYS, match_topics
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
    section_number: str | None = None
    page: int = 1
    document_version: int = 1
    topic_tags: tuple[str, ...] = ()
    language: str = "en"


_SQL_TEMPLATE = """
    WITH hotel_chunks AS MATERIALIZED (
        SELECT c.id, c.document_id, d.kind, c.section_number, c.section_title, c.page,
               c.document_version, c.topic_tags, c.language, c.content, c.embedding
        FROM doc_chunks c
        JOIN documents d ON d.hotel_id = c.hotel_id AND d.id = c.document_id
        WHERE c.hotel_id = :hotel_id AND d.hotel_id = :hotel_id AND d.status = 'ready'{topic}
    )
    SELECT id, document_id, kind, section_number, section_title, page, document_version,
           topic_tags, language, content, 1 - (embedding <=> :query) AS similarity
    FROM hotel_chunks
    ORDER BY embedding <=> :query, id
    LIMIT :k
"""
_QUERY = bindparam("query", type_=Vector(EMBEDDING_DIM))
# All of the hotel's live chunks.
_SQL = text(_SQL_TEMPLATE.format(topic="")).bindparams(_QUERY)
# Only chunks tagged with one of :topics (GIN index on topic_tags).
_SQL_TOPIC = text(_SQL_TEMPLATE.format(topic=" AND c.topic_tags && :topics")).bindparams(
    _QUERY, bindparam("topics", type_=ARRAY(Text))
)


def _row(r: Row[Any]) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=r.id,
        document_id=r.document_id,
        document_kind=r.kind,
        section_title=r.section_title,
        content=r.content,
        similarity=float(r.similarity),
        section_number=r.section_number,
        page=r.page,
        document_version=r.document_version,
        topic_tags=tuple(r.topic_tags or ()),
        language=r.language,
    )


def faq_first(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Manager-FAQ precedence (SPEC §7.2): a FAQ chunk moves up to just before the first
    policy chunk it shares a topic with. Everything else keeps its similarity order."""
    out: list[RetrievedChunk] = []
    placed: set[uuid.UUID] = set()
    faqs = [c for c in chunks if c.document_kind == "manager_faq"]
    for c in chunks:
        if c.chunk_id in placed:
            continue
        if c.document_kind == "policy_pdf":
            for f in faqs:
                if f.chunk_id not in placed and set(f.topic_tags) & set(c.topic_tags):
                    out.append(f)
                    placed.add(f.chunk_id)
        out.append(c)
        placed.add(c.chunk_id)
    return out


def retrieve(
    ctx: ToolContext,
    query: str,
    *,
    k: int = DEFAULT_TOP_K,
    threshold: float | None = None,
    topic: str | None = None,
    use_topic_filter: bool = True,
    embedder: Embedder | None = None,
    engine: Engine | None = None,
) -> list[RetrievedChunk]:
    """Top-``k`` live chunks of this hotel for ``query`` (filters and order: module docstring).

    ``topic`` (a checklist key) forces the topic filter to that topic; otherwise the question's
    keywords pick it. ``use_topic_filter=False`` turns the filter off (MLflow on/off experiment).
    """
    floor = default_threshold() if threshold is None else threshold
    emb = embedder or default_embedder()
    if topic is not None and topic not in TOPIC_KEYS:
        raise ValueError(f"unknown topic {topic!r}")
    topics = ([topic] if topic else match_topics(query)) if use_topic_filter else []
    with tracing.observe(
        "rag.retrieve",
        "retriever",
        input={"query": query, "topic": topic},
        metadata={
            "top_k": k,
            "threshold": floor,
            "embedding_model": emb.name,
            "topic_filter": use_topic_filter,
        },
    ) as span:
        vector = emb.embed_query(query)
        params = {"hotel_id": ctx.hotel_id, "query": vector, "k": k}
        kept: list[RetrievedChunk] = []
        ranked: list[RetrievedChunk] = []
        fallback = False
        with tenant_session(ctx.hotel_id, engine) as s:
            if topics:
                ranked = [_row(r) for r in s.execute(_SQL_TOPIC, {**params, "topics": topics})]
                kept = [c for c in ranked if c.similarity >= floor]
                fallback = not kept
            if not topics or fallback:
                ranked = [_row(r) for r in s.execute(_SQL, params)]
                kept = [c for c in ranked if c.similarity >= floor]
        kept = faq_first(kept)
        span.update(
            output=[
                {
                    "section": c.section_title,
                    "page": c.page,
                    "kind": c.document_kind,
                    "similarity": round(c.similarity, 4),
                }
                for c in kept
            ],
            metadata={
                "topics": topics,
                "topic_fallback": fallback,
                "dropped_below_threshold": len(ranked) - len(kept),
            },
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
    return f'<document section="{title}" page="{chunk.page}" source="{kind}">\n{body}\n</document>'
