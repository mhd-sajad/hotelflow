"""AC-12 (backend): the PDF with known gaps flags exactly those items; after the manager answers,
the answers are ingested as the manager FAQ and the check clears them (BR-61, BR-62).

Two layers:

* Default job (no network): a keyword judge stands in for the LLM and the hash embedder for e5.
  It proves the pipeline: retrieval → judge → ``coverage_checks`` → FAQ → re-ingest → re-check.
* ``-m llm`` (the ``evals`` CI job, ``GROQ_API_KEY``): the real judge prompt on the real model
  with real e5 embeddings must flag exactly the answer-key gaps (gate: 100%), and the concierge
  must answer from the manager FAQ afterwards.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from sqlalchemy import Engine, select

from hotelflow.db.models import CoverageCheck, Document
from hotelflow.db.session import tenant_session
from hotelflow.rag.coverage import (
    JudgeVerdict,
    checklist,
    missing_items,
    run_coverage_check,
    save_manager_answers,
)
from hotelflow.rag.ingest import ingest_pdf
from tests.conftest import DEMO_PDF

# answer_key.md: expected judge result.
EXPECTED_MISSING = {
    "sunrise": [],
    "lakeview": ["airport_transfer", "pets", "quiet_hours"],
}
MANAGER_ANSWERS = {
    "pets": "Pets are not allowed at Lakeview Retreat. Certified service dogs are welcome.",
    "airport_transfer": "We arrange a taxi from Kochi airport on request, paid at the resort.",
    "quiet_hours": "Quiet hours are from 10:00 pm to 7:00 am.",
}

# Words that prove a passage is on the topic (stand-in for the LLM judge in the default job).
TOPIC_WORDS = {
    "pets": ["pet"],
    "parking": ["parking", "car park"],
    "smoking": ["smoking"],
    "breakfast": ["breakfast"],
    "id_at_checkin": ["photo id", "aadhaar"],
    "extra_bed": ["extra bed"],
    "airport_transfer": ["airport"],
    "wifi": ["wi-fi"],
    "quiet_hours": ["quiet hours"],
    "early_checkin_late_checkout": ["early check-in"],
}
_QUESTION_TO_KEY = {q.question: q.key for q in checklist()}


class KeywordJudge:
    """Marks a question covered when a retrieved passage contains its topic words."""

    provider, model = "fake", "keyword-judge"

    def __init__(self) -> None:
        self.calls = 0

    def structured(self, messages: list[dict[str, Any]], schema: Any, **_: Any) -> JudgeVerdict:
        self.calls += 1
        user = messages[-1]["content"]
        question = re.search(r"Question: (.+)", user).group(1).strip()  # type: ignore[union-attr]
        for section, body in re.findall(
            r'<document section="([^"]*)"[^>]*>\n(.*?)\n</document>', user, re.S
        ):
            if any(w in body.lower() for w in TOPIC_WORDS[_QUESTION_TO_KEY[question]]):
                return JudgeVerdict(status="covered", section_title=section, reason="keyword")
        return JudgeVerdict(status="missing", reason="no keyword")


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAG_SIM_THRESHOLD", "0.0")  # hash-embedder scores are low


def _rows(hotel_id: Any, engine: Engine) -> dict[str, CoverageCheck]:
    with tenant_session(hotel_id, engine) as s:
        return {r.question_key: r for r in s.scalars(select(CoverageCheck))}


@pytest.mark.parametrize("pdf", ["sunrise", "lakeview"])
def test_ac12_flags_exactly_the_known_gaps(pdf, offline, make_hotel, app_engine, hash_embedder):
    h = make_hotel()
    ctx = h.ctx("system")
    ingest_pdf(ctx, DEMO_PDF[pdf], embedder=hash_embedder, engine=app_engine)
    results = run_coverage_check(
        ctx,
        gateway=KeywordJudge(),
        embedder=hash_embedder,  # type: ignore[arg-type]
        engine=app_engine,
    )
    assert sorted(r.key for r in results if r.status == "missing") == EXPECTED_MISSING[pdf]
    assert missing_items(ctx, app_engine) == EXPECTED_MISSING[pdf]
    rows = _rows(h.id, app_engine)
    assert set(rows) == {q.key for q in checklist()}
    covered = [r for r in results if r.status == "covered"]
    assert all(r.section_title for r in covered)


def test_ac12_manager_answers_become_faq_and_clear_the_gaps(
    offline, make_hotel, app_engine, hash_embedder
):
    h = make_hotel()
    ctx = h.ctx("manager")
    ingest_pdf(ctx, DEMO_PDF["lakeview"], embedder=hash_embedder, engine=app_engine)
    run_coverage_check(ctx, gateway=KeywordJudge(), embedder=hash_embedder, engine=app_engine)  # type: ignore[arg-type]

    faq, results = save_manager_answers(
        ctx,
        MANAGER_ANSWERS,
        gateway=KeywordJudge(),
        embedder=hash_embedder,
        engine=app_engine,  # type: ignore[arg-type]
    )
    assert faq is not None and faq.chunks == 3 and faq.version == 1
    assert faq.sections == [
        "Manager FAQ: Pets",
        "Manager FAQ: Airport transfer",
        "Manager FAQ: Quiet hours",
    ]
    assert [r.key for r in results if r.status != "covered"] == []
    assert missing_items(ctx, app_engine) == []
    rows = _rows(h.id, app_engine)
    assert rows["pets"].manager_answer == MANAGER_ANSWERS["pets"]
    assert rows["pets"].status == "covered"

    # Answering again rebuilds the FAQ (new version) from every saved answer.
    faq2, _ = save_manager_answers(
        ctx,
        {"pets": "Small pets allowed for a fee."},
        gateway=KeywordJudge(),  # type: ignore[arg-type]
        embedder=hash_embedder,
        engine=app_engine,
    )
    assert faq2 is not None and faq2.version == 2 and faq2.chunks == 3
    with tenant_session(h.id, app_engine) as s:
        docs = s.execute(select(Document.kind, Document.version, Document.status)).all()
    # SPEC §7.1: the old FAQ version is kept as superseded, never deleted.
    assert sorted(docs) == [
        ("manager_faq", 1, "superseded"),
        ("manager_faq", 2, "ready"),
        ("policy_pdf", 1, "ready"),
    ]


def test_ac12_answered_but_not_found_stays_answered(offline, make_hotel, app_engine, hash_embedder):
    """If the judge can't find a manager answer yet, it is 'answered', never 'missing' again."""

    class AlwaysMissing(KeywordJudge):
        def structured(self, *a: Any, **k: Any) -> JudgeVerdict:
            return JudgeVerdict(status="missing", reason="r")

    h = make_hotel()
    ctx = h.ctx("manager")
    ingest_pdf(ctx, DEMO_PDF["lakeview"], embedder=hash_embedder, engine=app_engine)
    _, results = save_manager_answers(
        ctx,
        {"pets": "No pets."},
        gateway=AlwaysMissing(),
        embedder=hash_embedder,  # type: ignore[arg-type]
        engine=app_engine,
    )
    status = {r.key: r.status for r in results}
    assert status["pets"] == "answered" and status["quiet_hours"] == "missing"


def test_ac12_unknown_keys_are_refused(make_hotel, app_engine, hash_embedder):
    h = make_hotel()
    with pytest.raises(ValueError, match="unknown"):
        save_manager_answers(
            h.ctx("manager"),
            {"hotel_id": "x"},
            gateway=KeywordJudge(),  # type: ignore[arg-type]
            embedder=hash_embedder,
            engine=app_engine,
        )


def test_no_passage_means_missing_without_an_llm_call(make_hotel, app_engine, hash_embedder):
    h = make_hotel()  # no documents at all
    judge = KeywordJudge()
    results = run_coverage_check(
        h.ctx("system"),
        gateway=judge,
        embedder=hash_embedder,  # type: ignore[arg-type]
        engine=app_engine,
    )
    assert {r.status for r in results} == {"missing"} and judge.calls == 0


# ------------------------------------------------------------------ real LLM (-m llm)


@pytest.mark.llm
@pytest.mark.parametrize("pdf", ["sunrise", "lakeview"])
def test_ac12_real_judge_matches_answer_key(pdf, make_hotel, app_engine, e5_embedder):
    from hotelflow.llm.gateway import LLMGateway

    h = make_hotel()
    ctx = h.ctx("system")
    ingest_pdf(ctx, DEMO_PDF[pdf], embedder=e5_embedder, engine=app_engine)
    results = run_coverage_check(ctx, gateway=LLMGateway(), embedder=e5_embedder, engine=app_engine)
    detail = {r.key: (r.status, r.section_title, r.reason) for r in results}
    assert sorted(k for k, v in detail.items() if v[0] == "missing") == EXPECTED_MISSING[pdf], (
        detail
    )


@pytest.mark.llm
def test_ac12_real_after_manager_answers_guest_agent_uses_faq(
    make_hotel, app_engine, e5_embedder, conversation
):
    from hotelflow.agents.concierge import ConciergeDeps, answer_question
    from hotelflow.llm.gateway import LLMGateway

    gateway = LLMGateway()
    h = make_hotel()
    ctx = h.ctx("manager")
    ingest_pdf(ctx, DEMO_PDF["lakeview"], embedder=e5_embedder, engine=app_engine)
    run_coverage_check(ctx, gateway=gateway, embedder=e5_embedder, engine=app_engine)
    _, results = save_manager_answers(
        ctx, MANAGER_ANSWERS, gateway=gateway, embedder=e5_embedder, engine=app_engine
    )
    assert [r.key for r in results if r.status == "missing"] == []

    guest = h.ctx("guest", conversation_id=conversation(h))
    answer = answer_question(
        "Can I bring my cat?",
        ConciergeDeps(ctx=guest, gateway=gateway, embedder=e5_embedder, engine=app_engine),
    )
    assert any(c["section_title"] == "Manager FAQ: Pets" for c in answer.contexts), answer
    assert "service dog" in answer.reply.lower() or "not allowed" in answer.reply.lower(), answer
