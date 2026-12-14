"""AC-17 and the SPEC §7.1 ingestion pipeline: stages, ``documents.status``, content-hash
dedupe, the one-transaction version switch, and "a failed upload keeps the previous version live".

The embedder is the hash stand-in (no model download); the coverage stage uses the keyword judge
of the AC-12 tests (no LLM). Each test builds its own hotel.
"""

from __future__ import annotations

import io
import threading
from typing import Any

import pytest
from pypdf import PdfWriter
from sqlalchemy import Engine, select

from hotelflow.db.models import DocChunk, Document
from hotelflow.db.session import tenant_session
from hotelflow.rag import ingest
from hotelflow.rag.ingest import (
    MSG_NOT_PDF,
    MSG_SCANNED,
    MSG_TOO_LARGE,
    MSG_TOO_MANY_PAGES,
    MSG_UNREADABLE,
    ingest_pdf,
    process_pdf,
    register_upload,
)
from hotelflow.rag.retrieve import retrieve
from tests.conftest import DEMO_PDF
from tests.integration.test_ac12_coverage import KeywordJudge

SUNRISE = DEMO_PDF["sunrise"].read_bytes()
LAKEVIEW = DEMO_PDF["lakeview"].read_bytes()


def _docs(hotel_id: Any, engine: Engine) -> list[tuple[str, int, str]]:
    with tenant_session(hotel_id, engine) as s:
        rows = s.execute(
            select(Document.filename, Document.version, Document.status).order_by(
                Document.filename, Document.version
            )
        ).all()
    return [tuple(r) for r in rows]  # type: ignore[misc]


def _blank_pdf(pages: int) -> bytes:
    """A valid PDF with no text at all, like a scanned document without OCR."""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _search(hotel, query: str, engine: Engine, embedder) -> list[str]:
    hits = retrieve(hotel.ctx(), query, threshold=0.0, k=3, embedder=embedder, engine=engine)
    return [h.content for h in hits]


@pytest.fixture
def hotel(make_hotel):
    return make_hotel()


# ------------------------------------------------------------------ statuses and stages


def test_status_goes_uploaded_then_ready_with_hash_and_page_count(hotel, app_engine, hash_embedder):
    ctx = hotel.ctx("manager")
    doc_id, version = register_upload(
        ctx, filename="policies.pdf", kind="policy_pdf", engine=app_engine
    )
    assert version == 1
    assert _docs(hotel.id, app_engine) == [("policies.pdf", 1, "uploaded")]
    # An uploaded (not yet processed) document is never searchable.
    assert _search(hotel, "pets", app_engine, hash_embedder) == []

    result = process_pdf(ctx, doc_id, SUNRISE, embedder=hash_embedder, engine=app_engine)
    assert result.status == "ready" and result.chunks == 15
    with tenant_session(hotel.id, app_engine) as s:
        doc = s.get(Document, doc_id)
    assert doc is not None and doc.status == "ready" and doc.page_count == 3
    assert doc.content_hash == ingest.content_hash(SUNRISE) and doc.error is None


def test_every_stage_is_a_span(hotel, app_engine, hash_embedder, spans):
    from hotelflow.llm import tracing

    ctx = hotel.ctx("system")
    with tracing.trace_turn("ingest.upload_job", tracing.TraceScope(ctx.hotel_id)):
        ingest_pdf(ctx, DEMO_PDF["sunrise"], embedder=hash_embedder, engine=app_engine)
    tracing.flush()
    names = [s.name for s in spans.get_finished_spans()]
    for stage in (
        "upload",
        "validate",
        "extract",
        "clean",
        "section",
        "chunk",
        "enrich",
        "embed",
        "store_switch",
    ):
        assert f"ingest.{stage}" in names, stage
    assert "rag.ingest" in names


def test_chunks_store_the_section_7_2_metadata(hotel, app_engine, hash_embedder):
    ingest_pdf(hotel.ctx("system"), DEMO_PDF["sunrise"], embedder=hash_embedder, engine=app_engine)
    with tenant_session(hotel.id, app_engine) as s:
        rows = {c.section_title: c for c in s.scalars(select(DocChunk))}
    pets, parking, quiet = rows["Pets"], rows["Parking"], rows["Quiet Hours"]
    assert (pets.section_number, pets.page, pets.topic_tags) == ("5", 1, ["pets"])
    assert (parking.section_number, parking.page, parking.topic_tags) == ("6", 2, ["parking"])
    assert (quiet.section_number, quiet.page, quiet.topic_tags) == ("12", 2, ["quiet_hours"])
    assert {c.language for c in rows.values()} == {"en"}
    assert {c.document_version for c in rows.values()} == {1}
    # No keyword rule and no LLM tagger given: tags stay empty (SPEC §7.1 stage 7).
    assert rows["Cancellation Policy"].topic_tags == []


# ------------------------------------------------------------------ AC-17: dedupe


def test_ac17_same_pdf_twice_is_skipped(hotel, app_engine, hash_embedder):
    ctx = hotel.ctx("manager")
    first = ingest_pdf(
        ctx, SUNRISE, filename="policies.pdf", embedder=hash_embedder, engine=app_engine
    )
    second = ingest_pdf(
        ctx, SUNRISE, filename="policies.pdf", embedder=hash_embedder, engine=app_engine
    )
    assert first.status == "ready"
    assert second.status == "skipped" and second.document_id == first.document_id
    assert second.version == 1 and second.chunks == 0
    assert _docs(hotel.id, app_engine) == [("policies.pdf", 1, "ready")]


def test_ac17_same_bytes_under_another_name_is_skipped_too(hotel, app_engine, hash_embedder):
    ctx = hotel.ctx("manager")
    ingest_pdf(ctx, SUNRISE, filename="a.pdf", embedder=hash_embedder, engine=app_engine)
    again = ingest_pdf(ctx, SUNRISE, filename="b.pdf", embedder=hash_embedder, engine=app_engine)
    assert again.status == "skipped"
    assert _docs(hotel.id, app_engine) == [("a.pdf", 1, "ready")]


def test_ac17_concurrent_uploads_of_the_same_file_make_one_live_document(
    hotel, app_engine, hash_embedder
):
    ctx = hotel.ctx("manager")
    ids = [
        register_upload(ctx, filename="policies.pdf", kind="policy_pdf", engine=app_engine)[0]
        for _ in range(4)
    ]
    results: list[Any] = []
    barrier = threading.Barrier(len(ids))

    def run(doc_id: Any) -> None:
        barrier.wait()
        results.append(process_pdf(ctx, doc_id, SUNRISE, embedder=hash_embedder, engine=app_engine))

    threads = [threading.Thread(target=run, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    statuses = sorted(r.status for r in results)
    assert statuses.count("ready") == 1 and statuses.count("failed") == 0, statuses
    live = [d for d in _docs(hotel.id, app_engine) if d[2] == "ready"]
    assert len(live) == 1


# ------------------------------------------------------------------ versions and the switch


def test_new_version_goes_live_and_old_is_superseded(hotel, app_engine, hash_embedder):
    ctx = hotel.ctx("manager")
    v1 = ingest_pdf(
        ctx, SUNRISE, filename="policies.pdf", embedder=hash_embedder, engine=app_engine
    )
    v2 = ingest_pdf(
        ctx, LAKEVIEW, filename="policies.pdf", embedder=hash_embedder, engine=app_engine
    )
    assert (v1.version, v2.version, v2.status) == (1, 2, "ready")
    assert _docs(hotel.id, app_engine) == [
        ("policies.pdf", 1, "superseded"),
        ("policies.pdf", 2, "ready"),
    ]
    # Superseded chunks are kept but never retrieved: only v2 (Lakeview) answers.
    assert any(
        "Lakeview" in c or "boathouse" in c
        for c in _search(hotel, "kayak boathouse lake", app_engine, hash_embedder)
    )
    assert not any(
        "Morning Table" in c
        for c in _search(hotel, "breakfast Morning Table", app_engine, hash_embedder)
    )
    with tenant_session(hotel.id, app_engine) as s:
        versions = set(s.scalars(select(DocChunk.document_version)))
    assert versions == {1, 2}


def test_reuploading_an_old_version_makes_it_live_again(hotel, app_engine, hash_embedder):
    ctx = hotel.ctx("manager")
    for data in (SUNRISE, LAKEVIEW, SUNRISE):
        last = ingest_pdf(ctx, data, filename="p.pdf", embedder=hash_embedder, engine=app_engine)
    assert last.status == "ready" and last.version == 3


def test_an_older_upload_that_finishes_late_never_replaces_a_newer_one(
    hotel, app_engine, hash_embedder
):
    ctx = hotel.ctx("manager")
    old_id, _ = register_upload(ctx, filename="p.pdf", kind="policy_pdf", engine=app_engine)
    new_id, _ = register_upload(ctx, filename="p.pdf", kind="policy_pdf", engine=app_engine)
    assert (
        process_pdf(ctx, new_id, LAKEVIEW, embedder=hash_embedder, engine=app_engine).status
        == "ready"
    )
    late = process_pdf(ctx, old_id, SUNRISE, embedder=hash_embedder, engine=app_engine)
    assert late.status == "superseded"
    assert _docs(hotel.id, app_engine) == [("p.pdf", 1, "superseded"), ("p.pdf", 2, "ready")]


# ------------------------------------------------------------------ AC-17: failures


class BrokenEmbedder:
    name = "broken"
    dim = 384

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("model crashed")

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("model crashed")


@pytest.mark.parametrize(
    ("data", "message", "stage"),
    [
        (b"hello, not a pdf", MSG_NOT_PDF, "validate"),
        (b"%PDF-1.7\n" + b"0" * (10 * 1024 * 1024), MSG_TOO_LARGE, "validate"),
        (_blank_pdf(51), MSG_TOO_MANY_PAGES, "validate"),
        (b"%PDF-1.7\nthis is broken", MSG_UNREADABLE, "validate"),
        (_blank_pdf(2), MSG_SCANNED, "extract"),
    ],
    ids=["not_pdf", "too_large", "too_many_pages", "corrupt", "scanned"],
)
def test_ac17_invalid_upload_fails_clearly_and_keeps_previous_version_live(
    data, message, stage, hotel, app_engine, hash_embedder
):
    ctx = hotel.ctx("manager")
    ingest_pdf(ctx, SUNRISE, filename="p.pdf", embedder=hash_embedder, engine=app_engine)
    bad = ingest_pdf(ctx, data, filename="p.pdf", embedder=hash_embedder, engine=app_engine)
    assert (bad.status, bad.error, bad.failed_stage) == ("failed", message, stage)
    assert _docs(hotel.id, app_engine) == [("p.pdf", 1, "ready"), ("p.pdf", 2, "failed")]
    with tenant_session(hotel.id, app_engine) as s:
        failed = s.get(Document, bad.document_id)
        n_failed_chunks = len(
            s.scalars(select(DocChunk).where(DocChunk.document_id == bad.document_id)).all()
        )
    assert failed is not None and failed.error == message and n_failed_chunks == 0
    assert any(
        "Morning Table" in c
        for c in _search(hotel, "breakfast Morning Table", app_engine, hash_embedder)
    )


def test_ac17_embedding_failure_keeps_previous_version_live(hotel, app_engine, hash_embedder):
    ctx = hotel.ctx("manager")
    ingest_pdf(ctx, SUNRISE, filename="p.pdf", embedder=hash_embedder, engine=app_engine)
    bad = ingest_pdf(ctx, LAKEVIEW, filename="p.pdf", embedder=BrokenEmbedder(), engine=app_engine)
    assert bad.status == "failed" and bad.failed_stage == "embed"
    assert _docs(hotel.id, app_engine) == [("p.pdf", 1, "ready"), ("p.pdf", 2, "failed")]
    assert any(
        "Morning Table" in c
        for c in _search(hotel, "breakfast Morning Table", app_engine, hash_embedder)
    )


def test_ac17_failure_after_chunks_are_stored_never_goes_live(hotel, app_engine, hash_embedder):
    """Crash between inserting the new chunks and the switch: they are removed, v1 stays."""
    ctx = hotel.ctx("manager")
    ingest_pdf(ctx, SUNRISE, filename="p.pdf", embedder=hash_embedder, engine=app_engine)
    doc_id, _ = register_upload(ctx, filename="p.pdf", kind="policy_pdf", engine=app_engine)

    def crash() -> None:
        # The new chunks exist now, but their document is still `processing`: not searchable.
        assert not any(
            "boathouse" in c for c in _search(hotel, "kayak boathouse", app_engine, hash_embedder)
        )
        raise RuntimeError("power cut")

    bad = process_pdf(
        ctx, doc_id, LAKEVIEW, embedder=hash_embedder, engine=app_engine, before_switch=crash
    )
    assert bad.status == "failed" and bad.failed_stage == "store_switch"
    assert _docs(hotel.id, app_engine) == [("p.pdf", 1, "ready"), ("p.pdf", 2, "failed")]
    with tenant_session(hotel.id, app_engine) as s:
        assert s.scalars(select(DocChunk).where(DocChunk.document_id == doc_id)).first() is None


def test_a_failed_file_can_be_uploaded_again(hotel, app_engine, hash_embedder):
    """A failed row doesn't hold the content hash, so a retry of the same file is processed."""
    ctx = hotel.ctx("manager")
    assert ingest_pdf(ctx, SUNRISE, embedder=BrokenEmbedder(), engine=app_engine).status == "failed"
    retry = ingest_pdf(ctx, SUNRISE, embedder=hash_embedder, engine=app_engine)
    assert retry.status == "ready" and retry.version == 2


def test_process_refuses_a_document_that_is_not_waiting(hotel, app_engine, hash_embedder):
    ctx = hotel.ctx("manager")
    done = ingest_pdf(ctx, SUNRISE, embedder=hash_embedder, engine=app_engine)
    with pytest.raises(ValueError, match="not waiting"):
        process_pdf(ctx, done.document_id, SUNRISE, embedder=hash_embedder, engine=app_engine)


# ------------------------------------------------------------------ stage 10: coverage


def test_coverage_runs_after_a_successful_upload(hotel, app_engine, hash_embedder, monkeypatch):
    monkeypatch.setenv("RAG_SIM_THRESHOLD", "0.0")
    result = ingest_pdf(
        hotel.ctx("manager"),
        LAKEVIEW,
        embedder=hash_embedder,
        engine=app_engine,
        coverage_gateway=KeywordJudge(),  # type: ignore[arg-type]
    )
    missing = sorted(r.key for r in result.coverage if r.status == "missing")
    assert missing == ["airport_transfer", "pets", "quiet_hours"]


def test_coverage_failure_leaves_the_document_ready(hotel, app_engine, hash_embedder, monkeypatch):
    monkeypatch.setenv("RAG_SIM_THRESHOLD", "0.0")  # passages reach the (broken) judge

    class Exploding:
        provider, model = "fake", "boom"

        def structured(self, *a: Any, **k: Any) -> Any:
            raise RuntimeError("judge down")

    result = ingest_pdf(
        hotel.ctx("manager"),
        SUNRISE,
        embedder=hash_embedder,
        engine=app_engine,
        coverage_gateway=Exploding(),  # type: ignore[arg-type]
    )
    assert result.status == "ready" and result.coverage == []
    assert _docs(hotel.id, app_engine)[0][2] == "ready"


def test_guest_role_cannot_register_an_upload(hotel, app_engine):
    with pytest.raises(PermissionError):
        register_upload(hotel.ctx("guest"), filename="x.pdf", kind="policy_pdf", engine=app_engine)


def test_db_refuses_two_live_documents_with_the_same_hash(hotel, app_engine):
    """SPEC §6: (hotel_id, content_hash) is unique among live rows, even outside the pipeline."""
    from sqlalchemy.exc import IntegrityError

    digest = "a" * 64
    with tenant_session(hotel.id, app_engine) as s:
        s.add(
            Document(
                hotel_id=hotel.id,
                filename="a.pdf",
                kind="policy_pdf",
                status="superseded",
                content_hash=digest,
            )
        )
        s.add(
            Document(
                hotel_id=hotel.id,
                filename="b.pdf",
                kind="policy_pdf",
                status="ready",
                content_hash=digest,
            )
        )
    with pytest.raises(IntegrityError), tenant_session(hotel.id, app_engine) as s:
        s.add(
            Document(
                hotel_id=hotel.id,
                filename="c.pdf",
                kind="policy_pdf",
                status="ready",
                content_hash=digest,
            )
        )
