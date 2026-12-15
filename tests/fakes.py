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


def _sample(schema: dict[str, Any], root: dict[str, Any]) -> Any:
    """The simplest value that fits a (strict) JSON schema: first enum value, "mock" strings."""
    if "$ref" in schema:
        return _sample(root["$defs"][schema["$ref"].split("/")[-1]], root)
    if "anyOf" in schema:
        return _sample(schema["anyOf"][0], root)
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object":
        props = schema.get("properties", {})
        return {k: _sample(v, root) for k, v in props.items()}
    if kind == "array":
        return []
    if kind in ("integer", "number"):
        return 0
    if kind == "boolean":
        return False
    if kind == "null":
        return None
    return "mock"


@dataclass
class OfflineLLM:
    """A client that answers any request without a network call (notebook smoke runs in CI).

    * structured output (``response_format`` json_schema): the simplest valid object;
    * a tool-using agent whose last message is from the user: one ``search_hotel_docs`` call
      with the user's text (so the tool path runs);
    * otherwise: a fixed sentence that says it is a mock.
    """

    calls: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        fmt = kwargs.get("response_format") or {}
        if fmt.get("type") == "json_schema":
            schema = fmt["json_schema"]["schema"]
            return completion(json.dumps(_sample(schema, schema)))
        messages = kwargs.get("messages") or []
        last = messages[-1] if messages else {}
        if kwargs.get("tools") and last.get("role") == "user":
            return completion(None, [tool_call("search_hotel_docs", {"query": last["content"]})])
        return completion("Mock answer from the offline test LLM (no model was called).")


@dataclass
class WorkflowLLM:
    """Fake client for the reservation workflow: answers by structured-output schema name.

    ``script[schema_name]`` is a queue of dicts (or exceptions) returned for that schema, e.g.
    ``{"Classification": [{"task": "book", "language": "en"}], "ExtractedDetails": [{...}]}``.
    Plain chat calls (the concierge) use the queue ``"chat"`` with ready :func:`completion`
    objects; an item may also be a function of the request. ``Phrased`` with no scripted item
    echoes the code-built draft (the text after "Draft:").
    Missing fields of an ``ExtractedDetails`` item default to null. An unscripted ``Plan`` (the
    Day 5 coordinator) is one reservation task, so reservation tests only script the workflow.
    """

    script: dict[str, list[Any]] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    seen: list[tuple[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def requests(self, schema: str) -> list[str]:
        """The last message's text of every request made for ``schema`` (for prompt checks)."""
        return [m for n, m in self.seen if n == schema]

    def push(self, schema: str, *items: Any) -> None:
        self.script.setdefault(schema, []).extend(items)

    def _create(self, **kwargs: Any) -> Any:
        fmt = kwargs.get("response_format") or {}
        name = fmt.get("json_schema", {}).get("name", "chat")
        self.calls.append(name)
        self.seen.append((name, str((kwargs.get("messages") or [{}])[-1].get("content", ""))))
        queue = self.script.get(name) or []
        if queue:
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            if callable(item):  # computed from the request (e.g. a reply built from the prompt)
                item = item(kwargs)
            if hasattr(item, "choices"):  # a ready completion (concierge tool calls, "chat")
                return item
            if name == "ExtractedDetails":
                schema = fmt["json_schema"]["schema"]
                item = {k: item.get(k) for k in schema["properties"]}
            return completion(json.dumps(item))
        if name == "Phrased":
            text = kwargs["messages"][-1]["content"].split("Draft:\n", 1)[-1].strip()
            return completion(json.dumps({"message": text}))
        if name == "Plan":  # unscripted coordinator: the whole message is one reservation task
            plan = {"tasks": [{"id": "t1", "agent": "reservation", "goal": "guest request"}]}
            return completion(json.dumps({**plan, "language": "en"}))
        raise AssertionError(f"WorkflowLLM: nothing scripted for {name}")
