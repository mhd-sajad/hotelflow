"""Resumable Ragas runner (owner, 15 Dec): answers and scores saved as they finish; a re-run
skips finished work. No LLM: the agent and the judge are stubbed."""

from __future__ import annotations

import asyncio
import importlib.util
import math
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "evals" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_load("eval_guard")
ragas_run = _load("run_ragas")
CASES = ragas_run.select_cases("core", 3)


class _Gateway:
    provider, model, last_route = "groq", "openai/gpt-oss-120b", None


def _answer(calls: list[str]):
    def fake(question: str, _deps: Any) -> Any:
        calls.append(question)
        return SimpleNamespace(
            reply=f"Answer (Section: S). {question}",
            contexts=[{"section_title": "S", "content": "text"}],
            tools_called=["search_hotel_docs"],
            prompt_version="git-test",
        )

    return fake


@pytest.fixture
def stubbed(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []
    monkeypatch.setattr(ragas_run, "answer_question", _answer(calls))
    monkeypatch.setattr(ragas_run, "default_embedder", lambda: None)
    monkeypatch.setattr(
        ragas_run, "demo_hotel_id", lambda _h: "00000000-0000-0000-0000-000000000001"
    )
    monkeypatch.setattr(ragas_run.eval_guard, "check_agent_calls", lambda _w: None)
    return calls


def test_answers_are_saved_one_by_one_and_not_asked_again(tmp_path: Path, stubbed):
    state = ragas_run.RunState(tmp_path)
    first = ragas_run.run_agent(CASES, _Gateway(), state)
    assert len(stubbed) == 3 and len(list(tmp_path.glob("*.json"))) == 3
    again = ragas_run.run_agent(CASES, _Gateway(), state)
    assert len(stubbed) == 3  # nothing re-asked
    assert [r["response"] for r in again] == [r["response"] for r in first]


def test_a_stopped_run_continues_with_the_missing_question_only(tmp_path: Path, stubbed):
    state = ragas_run.RunState(tmp_path)
    ragas_run.run_agent(CASES, _Gateway(), state)
    state.path(ragas_run.question_id(CASES[1])).unlink()  # as if the run stopped there
    ragas_run.run_agent(CASES, _Gateway(), state)
    assert stubbed[3:] == [CASES[1].question]


def test_scores_are_saved_as_they_finish_and_skipped_on_resume(tmp_path: Path, monkeypatch):
    state = ragas_run.RunState(tmp_path)
    row = {
        "id": "q1",
        "question": "Q?",
        "reference": "R",
        "response": "A (Section: S)",
        "retrieved_contexts": ["[S] text"],
        "retrieved_sections": ["S"],
        "not_covered": False,
        "faithfulness": 1.0,  # scored before the stop
        "context_recall": float("nan"),  # a verdict that could not be parsed: done
    }
    state.save(row)
    loaded = state.load("q1")
    assert loaded is not None and math.isnan(loaded["context_recall"])

    scored: list[str] = []

    class Metric:
        def __init__(self, name: str) -> None:
            self.name = name

        async def ascore(self, **_: Any) -> Any:
            scored.append(self.name)
            return SimpleNamespace(value=0.5)

    # Stub Ragas modules: the backend CI job doesn't install the evals group.
    collections = ModuleType("ragas.metrics.collections")
    for cls in ("Faithfulness", "ContextRecall", "AnswerAccuracy", "ContextPrecision"):
        setattr(collections, cls, lambda llm, _n=cls: Metric(_n))
    collections.AnswerRelevancy = lambda llm, embeddings: Metric("AnswerRelevancy")  # type: ignore[attr-defined]
    llms = ModuleType("ragas.llms.base")
    llms.llm_factory = lambda *a, **k: None  # type: ignore[attr-defined]
    for name in ("ragas", "ragas.metrics", "ragas.llms"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, "ragas.metrics.collections", collections)
    monkeypatch.setitem(sys.modules, "ragas.llms.base", llms)
    monkeypatch.setattr(ragas_run, "E5RagasEmbeddings", lambda: SimpleNamespace(impl=None))
    monkeypatch.setattr(ragas_run, "make_async_client", lambda *a, **k: None)
    asyncio.run(ragas_run.score([loaded], ("nim", "judge"), state, with_precision=False))
    assert scored == ["AnswerRelevancy", "AnswerAccuracy"]  # only the missing two
    saved = state.load("q1")
    assert saved is not None and saved["answer_relevancy"] == saved["answer_correctness"] == 0.5


def test_run_key_changes_with_model_judge_and_prompt():
    gw = _Gateway()
    a = ragas_run.run_key("all", gw, ("nim", "judge-a"), "v1")
    assert a != ragas_run.run_key("all", gw, ("nim", "judge-b"), "v1")
    assert a != ragas_run.run_key("all", gw, ("nim", "judge-a"), "v2")
    assert "/" not in a
