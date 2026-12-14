"""Retrieval: hotel filter before ranking, top-k, similarity floor, version replace (SPEC §7)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, func, select

from hotelflow.db.models import DocChunk, Document
from hotelflow.db.session import tenant_session
from hotelflow.rag.chunking import Chunk
from hotelflow.rag.ingest import ingest_chunks, ingest_pdf
from hotelflow.rag.retrieve import retrieve
from tests.conftest import DEMO_PDF

FAQ = [
    Chunk("Pets", "Pets are welcome. Dogs and cats stay free.", 0),
    Chunk("Parking", "Free basement parking for cars and bikes.", 1),
    Chunk("Breakfast", "Breakfast buffet from 7 to 10 in the lobby restaurant.", 2),
    Chunk("Spa", "The spa offers massages every afternoon.", 3),
]


@pytest.fixture
def hotel(make_hotel, app_engine: Engine, hash_embedder):
    h = make_hotel()
    ingest_chunks(
        h.ctx("system"),
        filename="faq.pdf",
        kind="policy_pdf",
        chunks=FAQ,
        embedder=hash_embedder,
        engine=app_engine,
    )
    return h


def test_best_section_ranks_first_and_keeps_section_title(hotel, app_engine, hash_embedder):
    hits = retrieve(
        hotel.ctx(),
        "Is there parking for my car?",
        embedder=hash_embedder,
        engine=app_engine,
        threshold=0.0,
    )
    assert hits[0].section_title == "Parking"
    assert hits[0].document_kind == "policy_pdf"
    assert [h.similarity for h in hits] == sorted((h.similarity for h in hits), reverse=True)


def test_top_k_limits_results(hotel, app_engine, hash_embedder):
    hits = retrieve(
        hotel.ctx(),
        "parking breakfast spa pets",
        k=2,
        threshold=0.0,
        embedder=hash_embedder,
        engine=app_engine,
    )
    assert len(hits) == 2


def test_chunks_below_threshold_are_dropped(hotel, app_engine, hash_embedder):
    # No shared words with any chunk → similarity 0 → nothing passes the floor.
    assert (
        retrieve(
            hotel.ctx(),
            "quantum chromodynamics",
            threshold=0.2,
            embedder=hash_embedder,
            engine=app_engine,
        )
        == []
    )
    hits = retrieve(
        hotel.ctx(), "massages spa", threshold=0.2, embedder=hash_embedder, engine=app_engine
    )
    assert [h.section_title for h in hits] == ["Spa"]


def test_threshold_default_comes_from_env(hotel, app_engine, hash_embedder, monkeypatch):
    monkeypatch.setenv("RAG_SIM_THRESHOLD", "0.99")
    assert retrieve(hotel.ctx(), "breakfast", embedder=hash_embedder, engine=app_engine) == []


def test_new_upload_replaces_previous_version(hotel, app_engine, hash_embedder):
    result = ingest_chunks(
        hotel.ctx("system"),
        filename="faq.pdf",
        kind="policy_pdf",
        chunks=[Chunk("Pets", "No pets allowed any more.", 0)],
        embedder=hash_embedder,
        engine=app_engine,
    )
    assert result.version == 2
    with tenant_session(hotel.id, app_engine) as s:
        docs = s.execute(select(Document.version)).scalars().all()
        n_chunks = s.scalar(select(func.count()).select_from(DocChunk))
    assert docs == [2] and n_chunks == 1
    hits = retrieve(hotel.ctx(), "pets", threshold=0.0, embedder=hash_embedder, engine=app_engine)
    assert [h.content for h in hits] == ["No pets allowed any more."]


def test_other_documents_are_kept_on_replace(hotel, app_engine, hash_embedder):
    ingest_chunks(
        hotel.ctx("system"),
        filename="manager-faq",
        kind="manager_faq",
        chunks=[Chunk("Manager FAQ: Quiet hours", "Q: quiet hours? A: 10 pm to 7 am.", 0)],
        embedder=hash_embedder,
        engine=app_engine,
    )
    hits = retrieve(
        hotel.ctx(),
        "quiet hours pets",
        threshold=0.0,
        k=10,
        embedder=hash_embedder,
        engine=app_engine,
    )
    kinds = {h.document_kind for h in hits}
    assert kinds == {"policy_pdf", "manager_faq"}


def test_ingest_demo_pdf_end_to_end(make_hotel, app_engine, hash_embedder):
    h = make_hotel()
    result = ingest_pdf(
        h.ctx("system"), DEMO_PDF["sunrise"], embedder=hash_embedder, engine=app_engine
    )
    assert result.chunks == 15 and "Airport Transfer" in result.sections
    hits = retrieve(
        h.ctx(), "airport transfer pickup", embedder=hash_embedder, engine=app_engine, threshold=0.0
    )
    assert hits[0].section_title == "Airport Transfer"


def test_empty_document_is_refused(make_hotel, app_engine, hash_embedder):
    h = make_hotel()
    with pytest.raises(ValueError):
        ingest_chunks(
            h.ctx("system"),
            filename="x.pdf",
            kind="policy_pdf",
            chunks=[],
            embedder=hash_embedder,
            engine=app_engine,
        )
