"""Langfuse tracing (SPEC §9.2, CLAUDE.md §5.5).

One trace per conversation turn, grouped into a Langfuse session by ``conversation_id``. Every
LLM call (``generation``), retrieval (``retriever``) and tool call (``tool``) is an observation
whose metadata carries ``hotel_id`` and ``conversation_id``; generations also carry the model
and the prompt name + version.

Tracing is off (a no-op client) when ``LANGFUSE_PUBLIC_KEY``/``LANGFUSE_SECRET_KEY`` are not set
or ``LANGFUSE_TRACING_ENABLED=false``, so tests and CI never need a Langfuse server. Tests can
pass an OpenTelemetry span exporter to :func:`configure` to inspect what would be sent.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal

from langfuse import Langfuse, propagate_attributes

from hotelflow.guards.pii import langfuse_mask

ObservationType = Literal["span", "generation", "retriever", "tool", "agent", "chain", "evaluator"]


@dataclass(frozen=True, slots=True)
class TraceScope:
    """Who the current work is for. Set by code (API, graph, CLI), never by the model."""

    hotel_id: uuid.UUID
    conversation_id: uuid.UUID | None = None

    def metadata(self) -> dict[str, str]:
        meta = {"hotel_id": str(self.hotel_id)}
        if self.conversation_id is not None:
            meta["conversation_id"] = str(self.conversation_id)
        return meta


_scope: ContextVar[TraceScope | None] = ContextVar("hotelflow_trace_scope", default=None)
_client: Langfuse | None = None


def tracing_enabled() -> bool:
    if os.environ.get("LANGFUSE_TRACING_ENABLED", "true").lower() in {"0", "false", "no"}:
        return False
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def configure(*, span_exporter: Any | None = None, enabled: bool | None = None) -> Langfuse:
    """(Re)build the Langfuse client. Tests pass an in-memory ``span_exporter``."""
    global _client
    if _client is not None:
        _client.shutdown()
    on = tracing_enabled() if enabled is None else enabled
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY") or "pk-lf-disabled"
    if span_exporter is not None:
        # The SDK keeps one client per public key; a test exporter needs its own.
        public_key = f"pk-lf-test-{uuid.uuid4().hex[:12]}"
    _client = Langfuse(
        public_key=public_key,
        secret_key=os.environ.get("LANGFUSE_SECRET_KEY") or "sk-lf-disabled",
        base_url=os.environ.get("LANGFUSE_HOST", "http://localhost:3000"),
        tracing_enabled=on,
        span_exporter=span_exporter,
        mask=langfuse_mask,  # SEC-08: no full phone numbers in traces
        environment=os.environ.get("LANGFUSE_ENVIRONMENT", "development"),
    )
    return _client


def langfuse() -> Langfuse:
    return _client if _client is not None else configure()


def current_scope() -> TraceScope | None:
    return _scope.get()


@contextmanager
def trace_turn(
    name: str,
    scope: TraceScope,
    *,
    input: Any | None = None,
    tags: list[str] | None = None,
) -> Iterator[Any]:
    """Root observation of one unit of work (a chat turn, an ingestion, a coverage run).

    ``conversation_id`` becomes the Langfuse ``session_id`` so all turns of a chat group
    together; ``hotel_id`` is propagated to every child observation's metadata.
    """
    token = _scope.set(scope)
    try:
        with (
            propagate_attributes(
                session_id=str(scope.conversation_id) if scope.conversation_id else None,
                metadata=scope.metadata(),
                tags=tags,
                trace_name=name,
            ),
            langfuse().start_as_current_observation(
                name=name, as_type="chain", input=input, metadata=scope.metadata()
            ) as root,
        ):
            yield root
    finally:
        _scope.reset(token)


@contextmanager
def observe(
    name: str,
    as_type: ObservationType = "span",
    *,
    input: Any | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> Iterator[Any]:
    """A child observation with the current hotel/conversation in its metadata."""
    scope = _scope.get()
    meta = {**(scope.metadata() if scope else {}), **(metadata or {})}
    with langfuse().start_as_current_observation(
        name=name,
        as_type=as_type,
        input=input,
        metadata=meta,
        **kwargs,
    ) as obs:
        yield obs


def tag_trace(observation: Any, tags: list[str]) -> None:
    """Add tags to the trace an observation belongs to (Langfuse merges every span's tags)."""
    span = getattr(observation, "_otel_span", None)
    if span is None or not hasattr(span, "set_attribute"):
        return
    existing = list((getattr(span, "attributes", None) or {}).get("langfuse.trace.tags") or [])
    span.set_attribute("langfuse.trace.tags", [*existing, *(t for t in tags if t not in existing)])


def flush() -> None:
    if _client is not None:
        _client.flush()
