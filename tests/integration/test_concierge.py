"""Concierge agent graph (SPEC §5.5, AC-04) with a scripted LLM: tool loop, grounding data,
tool log, tracing, call budget. The answer quality itself is scored by the evals (Ragas)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select

from hotelflow.agents.concierge import (
    FALLBACK_REPLY,
    MAX_TOOL_ROUNDS,
    ConciergeDeps,
    answer_question,
)
from hotelflow.db.models import ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.llm.gateway import CallBudget, LLMGateway
from hotelflow.rag.ingest import ingest_pdf
from hotelflow.tools.rag import NO_RESULTS
from tests.conftest import DEMO_PDF
from tests.fakes import ScriptedLLM, completion, tool_call


@pytest.fixture
def sunrise(make_hotel, app_engine, hash_embedder, monkeypatch):
    monkeypatch.setenv("RAG_SIM_THRESHOLD", "0.0")
    h = make_hotel(checkin=datetime(2000, 1, 1, 14, 0).time(), cutoff_h=48)
    ingest_pdf(h.ctx("system"), DEMO_PDF["sunrise"], embedder=hash_embedder, engine=app_engine)
    return h


def _deps(
    h, app_engine, hash_embedder, script, conversation_id=None, budget=None
) -> tuple[ConciergeDeps, ScriptedLLM]:
    client = ScriptedLLM(script)
    deps = ConciergeDeps(
        ctx=h.ctx("guest", conversation_id=conversation_id),
        gateway=LLMGateway(provider="groq", model="fake", client=client),
        embedder=hash_embedder,
        engine=app_engine,
        now=datetime(2027, 1, 4, 4, 30, tzinfo=UTC),
        budget=budget or CallBudget(limit=10),
    )
    return deps, client


def test_searches_docs_then_answers_with_section(sunrise, app_engine, hash_embedder, conversation):
    conv = conversation(sunrise)
    deps, client = _deps(
        sunrise,
        app_engine,
        hash_embedder,
        [
            completion(None, [tool_call("search_hotel_docs", {"query": "pets dog allowed"})]),
            completion("No pets, but service dogs are welcome. (Section: Pets)"),
        ],
        conversation_id=conv,
    )
    answer = answer_question("Can I bring my dog?", deps)

    # Citation by code (owner QA, 16 Dec): the inline one is replaced by a source line.
    assert answer.reply == "No pets, but service dogs are welcome.\n\nSource: Pets"
    assert answer.tools_called == ["search_hotel_docs"]
    assert answer.contexts[0]["section_title"] == "Pets"
    assert answer.llm_calls == 2 and not answer.handoff
    assert answer.prompt_version == "git-3"  # concierge v3: no e-mail sign-offs (16 Dec)

    # System prompt: hotel name + hotel-local now (BR-51); tools offered; docs delimited.
    first = client.calls[0]
    system = first["messages"][0]["content"]
    assert f"Test {sunrise.slug}" in system and "Monday 04 January 2027, 10:00" in system
    assert {t["function"]["name"] for t in first["tools"]} == {
        "search_hotel_docs",
        "get_hotel_rules",
        "get_room_types",
        "get_extras",
    }
    tool_msg = client.calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and '<document section="Pets"' in tool_msg["content"]

    # Tool log row for the conversation (BR-43), tenant-scoped.
    with tenant_session(sunrise.id, app_engine) as s:
        rows = s.scalars(select(ToolCall).where(ToolCall.conversation_id == conv)).all()
    assert [(r.tool, r.ok) for r in rows] == [("search_hotel_docs", True)]
    assert rows[0].result_json["sections"][0] == "Pets"


def test_times_and_cutoff_come_from_the_database(sunrise, app_engine, hash_embedder):
    deps, client = _deps(
        sunrise,
        app_engine,
        hash_embedder,
        [completion(None, [tool_call("get_hotel_rules", {})]), completion("Check-in is 14:00.")],
    )
    answer = answer_question("When is check-in?", deps)
    rules = json.loads(client.calls[1]["messages"][-1]["content"])
    assert rules["checkin_time"] == "14:00"
    assert rules["cancellation_cutoff_hours_before_checkin"] == 48
    assert rules["source"] == "hotel settings (database)"
    assert any(c["section_title"] == "get_hotel_rules" for c in answer.contexts)


def test_nothing_relevant_tells_the_model_to_say_so(make_hotel, app_engine, hash_embedder):
    h = make_hotel()  # no documents
    deps, client = _deps(
        h,
        app_engine,
        hash_embedder,
        [
            completion(None, [tool_call("search_hotel_docs", {"query": "gym"})]),
            completion("I don't have that information. Shall I ask the manager?"),
        ],
    )
    answer = answer_question("Do you have a gym?", deps)
    assert client.calls[1]["messages"][-1]["content"] == NO_RESULTS
    assert answer.contexts == []


def test_bad_tool_calls_become_typed_errors(sunrise, app_engine, hash_embedder):
    deps, client = _deps(
        sunrise,
        app_engine,
        hash_embedder,
        [
            completion(
                None,
                [
                    tool_call("create_booking", {"x": 1}, "c1"),
                    tool_call("search_hotel_docs", "not json", "c2"),
                    tool_call("search_hotel_docs", {"query": "x", "hotel_id": "other"}, "c3"),
                ],
            ),
            completion("Sorry."),
        ],
    )
    answer_question("hi", deps)
    results = [json.loads(m["content"]) for m in client.calls[1]["messages"] if m["role"] == "tool"]
    assert [r["code"] for r in results] == ["unknown_tool", "invalid_request", "invalid_request"]


def test_tool_loop_is_bounded(sunrise, app_engine, hash_embedder):
    loop = [completion(None, [tool_call("get_room_types", {})])] * MAX_TOOL_ROUNDS
    deps, client = _deps(sunrise, app_engine, hash_embedder, [*loop, completion("Final.")])
    answer = answer_question("rooms?", deps)
    assert answer.reply == "Final."
    assert "tools" not in client.calls[-1]  # the last call can't ask for more tools


def test_budget_exhausted_gives_safe_reply_and_handoff(sunrise, app_engine, hash_embedder):
    deps, _ = _deps(
        sunrise,
        app_engine,
        hash_embedder,
        [completion(None, [tool_call("get_room_types", {})]), completion("never")],
        budget=CallBudget(limit=1),
    )
    answer = answer_question("rooms?", deps)
    assert answer.reply == FALLBACK_REPLY and answer.handoff and answer.llm_calls == 1


def test_turn_trace_has_agent_tool_retrieval_and_generation_spans(
    spans, sunrise, app_engine, hash_embedder, conversation
):
    conv = conversation(sunrise)
    deps, _ = _deps(
        sunrise,
        app_engine,
        hash_embedder,
        [
            completion(None, [tool_call("search_hotel_docs", {"query": "parking"})]),
            completion("ok"),
        ],
        conversation_id=conv,
    )
    answer_question("parking?", deps)
    from hotelflow.llm import tracing

    tracing.flush()
    by_name: dict[str, Any] = {s.name: dict(s.attributes) for s in spans.get_finished_spans()}
    for name, kind in [
        ("concierge.turn", "chain"),
        ("node.concierge_agent", "agent"),
        ("llm.concierge", "generation"),
        ("tool.search_hotel_docs", "tool"),
        ("rag.retrieve", "retriever"),
    ]:
        attrs = by_name[name]
        assert attrs["langfuse.observation.type"] == kind
        assert json.loads(attrs["langfuse.observation.metadata.hotel_id"]) == str(sunrise.id)
        assert json.loads(attrs["langfuse.observation.metadata.conversation_id"]) == str(conv)
    gen = by_name["llm.concierge"]
    assert json.loads(gen["langfuse.observation.metadata.prompt_version"]) == "git-3"
    assert gen["langfuse.observation.model.name"] == "fake"
