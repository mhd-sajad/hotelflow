"""Pinned, baked-in models and their one-time loading (docs/deployment.md §4)."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from hotelflow import model_files
from hotelflow.guards import injection
from hotelflow.rag import embed


def test_both_models_are_pinned_to_full_commit_shas() -> None:
    assert set(model_files.MODELS) == {embed.DEFAULT_MODEL, injection.MODEL_ID}
    for revision in model_files.MODELS.values():
        assert len(revision) == 40 and int(revision, 16) >= 0  # a commit, never "main"


def test_only_the_loaded_files_are_downloaded() -> None:
    assert "model.safetensors" in model_files.ALLOW
    assert not any("onnx" in p or ".bin" in p for p in model_files.ALLOW)


def test_e5_loads_the_pinned_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class FakeST:
        def __init__(self, name: str, device: str, revision: str | None) -> None:
            seen.update(name=name, revision=revision)

        def get_embedding_dimension(self) -> int:
            return 384

    import sentence_transformers

    monkeypatch.setattr(sentence_transformers, "SentenceTransformer", FakeST)
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("EMBEDDING_REVISION", raising=False)
    embed.E5Embedder()
    assert seen == {"name": embed.DEFAULT_MODEL, "revision": embed.DEFAULT_REVISION}
    monkeypatch.setenv("EMBEDDING_MODEL", "someone/other-model")
    embed.E5Embedder()
    assert seen["revision"] is None  # another model: its own default branch


def test_concurrent_first_calls_load_the_classifier_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Several first chats at once used to load (and import transformers) in parallel."""
    loads: list[int] = []

    class Slow:
        name = "fake"

        def __init__(self) -> None:
            loads.append(1)
            time.sleep(0.2)

        def score(self, text: str) -> float:
            return 0.0

    monkeypatch.setenv("INJECTION_CLASSIFIER", "on")
    monkeypatch.setattr(injection, "DebertaClassifier", Slow)
    injection.default_classifier.cache_clear()
    got: list[Any] = []
    threads = [
        threading.Thread(target=lambda: got.append(injection.default_classifier()))
        for _ in range(6)
    ]
    try:
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert len(loads) == 1 and len({id(g) for g in got}) == 1
    finally:
        injection.default_classifier.cache_clear()


def test_concurrent_first_calls_load_the_embedder_once(monkeypatch: pytest.MonkeyPatch) -> None:
    loads: list[int] = []

    class Slow:
        def __init__(self) -> None:
            loads.append(1)
            time.sleep(0.2)

    monkeypatch.setattr(embed, "E5Embedder", Slow)
    embed.default_embedder.cache_clear()
    threads = [threading.Thread(target=embed.default_embedder) for _ in range(6)]
    try:
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert len(loads) == 1
    finally:
        embed.default_embedder.cache_clear()
