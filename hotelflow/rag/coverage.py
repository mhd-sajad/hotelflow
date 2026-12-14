"""Document coverage check and manager FAQ (BR-61, BR-62, SPEC §7.4, AC-12).

After every policy upload, each checklist question in ``coverage_questions.yaml`` goes through
retrieval; an LLM judge (structured output, versioned prompt ``coverage_judge``) marks it
``covered`` or ``missing``. No passage above the similarity floor ⇒ ``missing`` without an LLM
call. Results are upserted into ``coverage_checks`` (one row per hotel and question).

The manager answers missing items; :func:`save_manager_answers` stores them, rebuilds the
generated manager FAQ document (``kind = manager_faq``) from every saved answer, ingests it like
any other document and re-runs the check, which turns answered items ``covered``.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert

from hotelflow.db.models import CoverageCheck
from hotelflow.db.session import tenant_session
from hotelflow.llm import tracing
from hotelflow.llm.gateway import LLMGateway
from hotelflow.llm.prompts import get_prompt
from hotelflow.rag.chunking import Chunk
from hotelflow.rag.embed import Embedder
from hotelflow.rag.ingest import IngestResult, ingest_chunks
from hotelflow.rag.retrieve import DEFAULT_TOP_K, RetrievedChunk, document_block, retrieve
from hotelflow.tools.context import ToolContext

QUESTIONS_FILE = Path(__file__).with_name("coverage_questions.yaml")
MANAGER_FAQ_FILENAME = "manager-faq"
MANAGER_FAQ_SECTION_PREFIX = "Manager FAQ: "
MAX_ANSWER_CHARS = 1000
WRITER_ROLES = ("manager", "system")  # guests never change coverage or the FAQ (SEC-05)


def _require_writer(ctx: ToolContext) -> None:
    if ctx.role not in WRITER_ROLES:
        raise PermissionError(f"role {ctx.role!r} may not change the coverage check")


@dataclass(frozen=True)
class CoverageQuestion:
    key: str
    title: str
    question: str


@lru_cache(maxsize=1)
def checklist() -> tuple[CoverageQuestion, ...]:
    data = yaml.safe_load(QUESTIONS_FILE.read_text(encoding="utf-8"))
    return tuple(CoverageQuestion(d["key"], d["title"], d["question"]) for d in data)


class JudgeVerdict(BaseModel):
    """Structured output of the coverage judge."""

    status: Literal["covered", "missing"]
    section_title: str | None = Field(
        default=None, description="Title of the passage that answers the question, if covered"
    )
    reason: str = Field(description="One short sentence explaining the decision")


@dataclass(frozen=True)
class CoverageResult:
    key: str
    question: str
    status: Literal["covered", "missing", "answered"]
    section_title: str | None
    reason: str


def format_passages(chunks: list[RetrievedChunk]) -> str:
    """Retrieved text as delimited data (SPEC §9.5: documents never give instructions)."""
    return "\n".join(document_block(c) for c in chunks)


def judge(
    question: CoverageQuestion,
    chunks: list[RetrievedChunk],
    gateway: LLMGateway,
) -> JudgeVerdict:
    if not chunks:
        return JudgeVerdict(status="missing", reason="No passage passed the similarity floor.")
    prompt = get_prompt("coverage_judge")
    messages = prompt.compile(question=question.question, passages=format_passages(chunks))
    with tracing.observe(
        f"coverage.judge.{question.key}", "evaluator", input={"question": question.question}
    ) as obs:
        verdict = gateway.structured(
            messages, JudgeVerdict, prompt=prompt, name="llm.coverage_judge"
        )
        obs.update(output=verdict.model_dump())
    titles = {c.section_title for c in chunks}
    if verdict.status == "covered" and verdict.section_title not in titles:
        # The judge must point at a real retrieved section; fall back to the best match.
        verdict = verdict.model_copy(update={"section_title": chunks[0].section_title})
    return verdict


def run_coverage_check(
    ctx: ToolContext,
    *,
    gateway: LLMGateway,
    embedder: Embedder | None = None,
    engine: Engine | None = None,
    top_k: int = DEFAULT_TOP_K,
) -> list[CoverageResult]:
    """Judge every checklist question for this hotel and upsert ``coverage_checks``."""
    _require_writer(ctx)
    results: list[CoverageResult] = []
    with tracing.observe("coverage.check", "chain", metadata={"questions": len(checklist())}):
        for q in checklist():
            # The checklist key is the topic: search that topic's chunks first (SPEC §7.2).
            chunks = retrieve(
                ctx, q.question, k=top_k, topic=q.key, embedder=embedder, engine=engine
            )
            verdict = judge(q, chunks, gateway)
            results.append(
                CoverageResult(
                    q.key, q.question, verdict.status, verdict.section_title, verdict.reason
                )
            )

        with tenant_session(ctx.hotel_id, engine) as s:
            answered = {
                row.question_key: row.manager_answer
                for row in s.scalars(
                    select(CoverageCheck).where(CoverageCheck.hotel_id == ctx.hotel_id)
                )
                if row.manager_answer
            }
            final: list[CoverageResult] = []
            for r in results:
                status = r.status
                # Answered by the manager but not (yet) found in the FAQ: keep it "answered",
                # so it doesn't show as missing again.
                if status == "missing" and r.key in answered:
                    status = "answered"
                final.append(CoverageResult(r.key, r.question, status, r.section_title, r.reason))
                stmt = insert(CoverageCheck).values(
                    hotel_id=ctx.hotel_id, question_key=r.key, question=r.question, status=status
                )
                s.execute(
                    stmt.on_conflict_do_update(
                        constraint="coverage_checks_hotel_key",
                        set_={
                            "question": stmt.excluded.question,
                            "status": stmt.excluded.status,
                            "checked_at": stmt.excluded.checked_at,
                        },
                    )
                )
    return final


def missing_items(ctx: ToolContext, engine: Engine | None = None) -> list[str]:
    with tenant_session(ctx.hotel_id, engine) as s:
        return list(
            s.scalars(
                select(CoverageCheck.question_key)
                .where(CoverageCheck.hotel_id == ctx.hotel_id, CoverageCheck.status == "missing")
                .order_by(CoverageCheck.question_key)
            )
        )


def build_manager_faq(answers: dict[str, str]) -> list[Chunk]:
    """One section per answered checklist question, in checklist order."""
    by_key = {q.key: q for q in checklist()}
    chunks: list[Chunk] = []
    for key in by_key:
        if answer := answers.get(key, "").strip():
            q = by_key[key]
            chunks.append(
                Chunk(
                    section_title=f"{MANAGER_FAQ_SECTION_PREFIX}{q.title}",
                    content=f"Q: {q.question}\nA: {answer}",
                    chunk_index=len(chunks),
                    topic_tags=(key,),  # the FAQ knows its topic (SPEC §7.2 precedence)
                )
            )
    return chunks


def save_manager_answers(
    ctx: ToolContext,
    answers: dict[str, str],
    *,
    gateway: LLMGateway,
    embedder: Embedder,
    engine: Engine | None = None,
) -> tuple[IngestResult | None, list[CoverageResult]]:
    """BR-62: store answers → rebuild + re-ingest the manager FAQ → re-run the check."""
    _require_writer(ctx)
    known = {q.key: q for q in checklist()}
    unknown = sorted(set(answers) - set(known))
    if unknown:
        raise ValueError(f"unknown checklist keys: {', '.join(unknown)}")
    cleaned = {k: v.strip()[:MAX_ANSWER_CHARS] for k, v in answers.items() if v and v.strip()}

    with tracing.observe("coverage.save_answers", "span", input={"keys": sorted(cleaned)}):
        with tenant_session(ctx.hotel_id, engine) as s:
            for key, answer in cleaned.items():
                stmt = insert(CoverageCheck).values(
                    hotel_id=ctx.hotel_id,
                    question_key=key,
                    question=known[key].question,
                    status="answered",
                    manager_answer=answer,
                )
                s.execute(
                    stmt.on_conflict_do_update(
                        constraint="coverage_checks_hotel_key",
                        set_={"status": "answered", "manager_answer": answer},
                    )
                )
            all_answers = {
                row.question_key: row.manager_answer
                for row in s.scalars(
                    select(CoverageCheck).where(CoverageCheck.hotel_id == ctx.hotel_id)
                )
                if row.manager_answer
            }

        faq = build_manager_faq(all_answers)
        ingested = (
            ingest_chunks(
                ctx,
                filename=MANAGER_FAQ_FILENAME,
                kind="manager_faq",
                chunks=faq,
                embedder=embedder,
                engine=engine,
            )
            if faq
            else None
        )
        results = run_coverage_check(ctx, gateway=gateway, embedder=embedder, engine=engine)
    return ingested, results
