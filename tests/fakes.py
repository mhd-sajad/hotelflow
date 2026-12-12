"""Test doubles: no network, no model download (the normal CI job never calls Groq).

* :class:`HashEmbedder` is a deterministic bag-of-words embedder (hashing trick, 384-d,
  L2-normalised). Texts that share words are close, so retrieval tests behave sensibly.
* :class:`ScriptedLLM` stands in for the OpenAI-compatible client behind the gateway: each
  ``chat.completions.create`` call pops the next scripted reply (or calls a function).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from hotelflow.db.models import EMBEDDING_DIM

_WORD = re.compile(r"[a-z0-9]+")
_STOP = {
    "a", "an", "the", "is", "are", "do", "does", "can", "i", "my", "you", "your", "to", "of",
    "and", "or", "in", "on", "at", "for", "there", "any", "be", "it", "with", "what", "how",
    "guests", "guest", "hotel", "passage", "query",
}  # fmt: skip


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


class HashEmbedder:
    name = "test-hash-embedder"
    dim = EMBEDDING_DIM

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for word in _WORD.findall(text.lower()):
            if word in _STOP:
                continue
            h = int.from_bytes(hashlib.sha256(_stem(word).encode()).digest()[:4], "big")
            v[h % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        if norm == 1.0 and not any(v):
            v[0] = 1.0  # never a zero vector (cosine undefined)
        return [x / norm for x in v]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


def tool_call(name: str, arguments: dict[str, Any] | str, call_id: str = "call_1") -> Any:
    args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return SimpleNamespace(
        id=call_id, type="function", function=SimpleNamespace(name=name, arguments=args)
    )


def completion(content: str | None = "", tool_calls: list[Any] | None = None) -> Any:
    message = SimpleNamespace(content=content, tool_calls=tool_calls or None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="stop")],
        model="fake-model",
        usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7),
    )


Reply = Any | Exception | Callable[[dict[str, Any]], Any]


@dataclass
class ScriptedLLM:
    """``client.chat.completions.create(**kwargs)``: returns/raises the next scripted item."""

    script: list[Reply] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if not self.script:
            raise AssertionError("ScriptedLLM: no scripted reply left")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(kwargs)
        return item
