"""Retrieval: hotel filter before ranking, top-k, similarity floor, versions, topic filter and
manager-FAQ precedence (SPEC §7.2, §7.3)."""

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
    assert result.version == 2 and result.status == "ready"
    with tenant_session(hotel.id, app_engine) as s:
        docs = s.execute(select(Document.version, Document.status).order_by("version")).all()
        n_chunks = s.scalar(
            select(func.count()).select_from(DocChunk).where(DocChunk.document_version == 2)
        )
    # SPEC §7.1: v1 stays as superseded (no longer deleted); only v2 is live.
    assert [tuple(d) for d in docs] == [(1, "superseded"), (2, "ready")] and n_chunks == 1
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


# --------------------------------------------------------------- Day 3: SPEC §7.2 filters


def _sections(hits) -> list[str]:
    return [h.section_title for h in hits]


def test_chunks_carry_topic_tags_page_and_version(hotel, app_engine, hash_embedder):
    hits = retrieve(
        hotel.ctx(), "parking", threshold=0.0, embedder=hash_embedder, engine=app_engine
    )
    parking = next(h for h in hits if h.section_title == "Parking")
    assert parking.topic_tags == ("parking",) and parking.page == 1
    assert parking.document_version == 1 and parking.language == "en"


def test_topic_filter_searches_the_question_topic_first(hotel, app_engine, hash_embedder):
    # "spa" and "massages" pull the Spa chunk up, but the question names a dog: topic `pets`.
    q = "massages at the spa for my dog?"
    off = retrieve(
        hotel.ctx(),
        q,
        threshold=0.0,
        use_topic_filter=False,
        embedder=hash_embedder,
        engine=app_engine,
    )
    on = retrieve(hotel.ctx(), q, threshold=0.0, embedder=hash_embedder, engine=app_engine)
    assert _sections(off)[0] == "Spa"
    assert _sections(on) == ["Pets"]


def test_topic_filter_falls_back_to_all_chunks_when_nothing_passes(
    hotel, app_engine, hash_embedder
):
    # The Pets chunk scores ~0.19 here, below the 0.3 floor: search all chunks instead.
    hits = retrieve(
        hotel.ctx(),
        "massages at the spa for my dog?",
        threshold=0.3,
        embedder=hash_embedder,
        engine=app_engine,
    )
    assert _sections(hits) == ["Spa"]


def test_topic_filter_falls_back_when_no_chunk_has_the_topic(hotel, app_engine, hash_embedder):
    hits = retrieve(
        hotel.ctx(),
        "is there wifi at the spa",
        threshold=0.1,
        embedder=hash_embedder,
        engine=app_engine,
    )
    # No chunk is tagged `wifi`: the topic search finds nothing, so all chunks are ranked.
    assert _sections(hits)[0] == "Spa"


def test_explicit_topic_wins_over_keywords(hotel, app_engine, hash_embedder):
    hits = retrieve(
        hotel.ctx(), "spa massages", topic="breakfast", threshold=0.0,
        embedder=hash_embedder, engine=app_engine,
    )  # fmt: skip
    assert _sections(hits) == ["Breakfast"]
    with pytest.raises(ValueError, match="unknown topic"):
        retrieve(hotel.ctx(), "x", topic="hotel_id", embedder=hash_embedder, engine=app_engine)


def test_manager_faq_ranks_before_policy_chunk_on_the_same_topic(hotel, app_engine, hash_embedder):
    ingest_chunks(
        hotel.ctx("system"),
        filename="manager-faq",
        kind="manager_faq",
        chunks=[
            Chunk("Manager FAQ: Pets", "Q: Pets? A: Only small pets now.", 0, topic_tags=("pets",))
        ],
        embedder=hash_embedder,
        engine=app_engine,
    )
    q = "Are dogs and cats welcome to stay free?"  # worded like the policy chunk
    by_similarity = sorted(
        retrieve(hotel.ctx(), q, threshold=0.0, embedder=hash_embedder, engine=app_engine),
        key=lambda h: -h.similarity,
    )
    hits = retrieve(hotel.ctx(), q, threshold=0.0, embedder=hash_embedder, engine=app_engine)
    assert _sections(by_similarity)[:2] == ["Pets", "Manager FAQ: Pets"]
    assert _sections(hits)[:2] == ["Manager FAQ: Pets", "Pets"]
    assert hits[0].document_kind == "manager_faq"


def test_faq_on_another_topic_keeps_its_place():
    import uuid

    from hotelflow.rag.retrieve import RetrievedChunk, faq_first

    def c(kind: str, title: str, tags: tuple[str, ...], sim: float) -> RetrievedChunk:
        return RetrievedChunk(uuid.uuid4(), uuid.uuid4(), kind, title, "x", sim, topic_tags=tags)

    chunks = [
        c("policy_pdf", "Parking", ("parking",), 0.9),
        c("policy_pdf", "Pets", ("pets",), 0.8),
        c("manager_faq", "FAQ Quiet", ("quiet_hours",), 0.7),
        c("manager_faq", "FAQ Pets", ("pets",), 0.6),
    ]
    assert [x.section_title for x in faq_first(chunks)] == [
        "Parking",
        "FAQ Pets",
        "Pets",
        "FAQ Quiet",
    ]


def test_document_block_names_section_page_and_source():
    import uuid

    from hotelflow.rag.retrieve import RetrievedChunk, document_block

    chunk = RetrievedChunk(
        uuid.uuid4(), uuid.uuid4(), "policy_pdf", "Pets", "No pets.", 0.9, page=2
    )
    assert document_block(chunk).startswith(
        '<document section="Pets" page="2" source="policy_pdf">'
    )
