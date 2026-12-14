"""Sessions (SPEC §5.7) and chat-message idempotency (SPEC §5.8, AC-15).

:func:`handle_message` is what the Day 5 chat endpoint calls for one guest message:

1. **Conversation.** No ``conversation_id`` → a new conversation. An ``ended`` conversation, or
   one idle for 30 minutes, is ended (``status = ended``; the BR-42 summary job is Day 5) and the
   message starts a **new conversation linked to it** (``previous_conversation_id``). An unknown
   id (or another hotel's, which RLS hides) also starts a new one.
2. **One message at a time.** A dedicated app-role connection takes a Postgres advisory lock on
   the conversation; a second message waits for it, and after 30 s gets :data:`PLEASE_WAIT`.
3. **Same ``client_message_id`` twice** → the stored reply of the first, nothing re-run.
4. **The graph** runs with the Postgres checkpointer on that same connection; ``thread_id`` is
   the conversation id. If the conversation is paused at the confirm gate, the message resumes
   it (``Command(resume=...)``); otherwise it is a new turn.
5. The guest message (with its ``client_message_id``) and the reply are stored together, and
   ``last_message_at`` moves on.

The checkpointer's connection sets ``app.hotel_id`` for its session, so the checkpoint tables'
RLS policy (migration 0004) only shows this hotel's threads, and ``hotel_id`` stays out of the
graph state (SEC-02).
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from sqlalchemy import Engine, select, update

from hotelflow.agents.guest_graph import build_guest_graph
from hotelflow.agents.state import GuestDeps
from hotelflow.db.models import Conversation, Message
from hotelflow.db.session import app_engine, tenant_session
from hotelflow.llm import tracing

IDLE_END = timedelta(minutes=30)  # SPEC §5.7
LOCK_WAIT_SECONDS = 30.0
PLEASE_WAIT = "I'm still working on your previous message. Please wait a moment."


class ConversationBusy(RuntimeError):
    """Another message of this conversation is still being processed after the wait."""


@dataclass
class TurnResult:
    conversation_id: uuid.UUID
    reply: str
    path: list[str] = field(default_factory=list)  # nodes run this turn, in order (AC-18)
    duplicate: bool = False  # same client_message_id as an earlier message (§5.8)
    previous_conversation_id: uuid.UUID | None = None  # set when a new linked one started
    awaiting_confirmation: bool = False  # paused at the confirm gate
    state: dict[str, Any] = field(default_factory=dict)


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


def _psycopg_url(engine: Engine) -> str:
    return engine.url.set(drivername="postgresql").render_as_string(hide_password=False)


@contextmanager
def conversation_connection(
    hotel_id: uuid.UUID,
    conversation_id: uuid.UUID,
    engine: Engine,
    *,
    wait_seconds: float = LOCK_WAIT_SECONDS,
) -> Iterator[psycopg.Connection[Any]]:
    """An app-role connection holding the conversation's lock, scoped to the hotel.

    ``pg_try_advisory_lock`` is retried until ``wait_seconds``; the lock is released when the
    connection closes. ``app.hotel_id`` is set for the whole session (not ``SET LOCAL``):
    the checkpointer commits many small transactions on it.
    """
    conn = psycopg.connect(
        _psycopg_url(engine), autocommit=True, row_factory=dict_row, prepare_threshold=0
    )
    try:
        user = conn.execute(
            "SELECT current_user AS u, set_config('app.hotel_id', %s, false)", (str(hotel_id),)
        ).fetchone()
        if user is None or user["u"] != "hotelflow_app":
            raise RuntimeError("conversations must run as the app role (SEC-04)")
        key = f"conversation:{conversation_id}"
        deadline = time.monotonic() + wait_seconds
        while True:
            got = conn.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS ok", (key,)
            ).fetchone()
            if got and got["ok"]:
                break
            if time.monotonic() >= deadline:
                raise ConversationBusy(str(conversation_id))
            time.sleep(0.1)
        yield conn
    finally:
        conn.close()


def _open_conversation(
    hotel_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    channel: str,
    now: datetime,
    engine: Engine,
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """The conversation this message belongs to: (id, previous id if a linked one started)."""
    with tenant_session(hotel_id, engine) as s:
        previous: uuid.UUID | None = None
        if conversation_id is not None:
            conv = s.scalars(
                select(Conversation).where(
                    Conversation.hotel_id == hotel_id, Conversation.id == conversation_id
                )
            ).one_or_none()
            if conv is not None:
                if conv.status == "active" and now - conv.last_message_at < IDLE_END:
                    return conv.id, None
                if conv.status == "active":
                    conv.status, conv.ended_at = "ended", now  # BR-42 summary: Day 5 job
                previous = conv.id
        new = Conversation(
            hotel_id=hotel_id,
            channel=channel,
            status="active",
            started_at=now,
            last_message_at=now,
            previous_conversation_id=previous,
        )
        s.add(new)
        s.flush()
        return new.id, previous


def end_conversation(
    hotel_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> bool:
    """The guest closed the chat (SPEC §8 ``/end``). Returns False if already ended/unknown."""
    with tenant_session(hotel_id, engine) as s:
        res = s.execute(
            update(Conversation)
            .where(
                Conversation.hotel_id == hotel_id,
                Conversation.id == conversation_id,
                Conversation.status == "active",
            )
            .values(status="ended", ended_at=_now(now))
        )
        return bool(res.rowcount)  # type: ignore[attr-defined]


def end_idle_conversations(
    hotel_id: uuid.UUID, *, now: datetime | None = None, engine: Engine | None = None
) -> list[uuid.UUID]:
    """End every active conversation idle for 30 minutes (run by the Day 5 scheduler)."""
    t = _now(now)
    with tenant_session(hotel_id, engine) as s:
        rows = s.scalars(
            update(Conversation)
            .where(
                Conversation.hotel_id == hotel_id,
                Conversation.status == "active",
                Conversation.last_message_at <= t - IDLE_END,
            )
            .values(status="ended", ended_at=t)
            .returning(Conversation.id)
        ).all()
        return list(rows)


def _reply_id(client_message_id: str) -> str:
    """The reply is stored under the guest message's id + ``:reply``, so a repeat finds it."""
    return f"{client_message_id}:reply"


def _stored_reply(
    hotel_id: uuid.UUID, conversation_id: uuid.UUID, client_message_id: str, engine: Engine
) -> str | None:
    with tenant_session(hotel_id, engine) as s:
        rows = dict(
            s.execute(
                select(Message.client_message_id, Message.content).where(
                    Message.hotel_id == hotel_id,
                    Message.conversation_id == conversation_id,
                    Message.client_message_id.in_(
                        [client_message_id, _reply_id(client_message_id)]
                    ),
                )
            ).all()
        )
    if client_message_id not in rows:
        return None
    return str(rows.get(_reply_id(client_message_id)) or "")


def _store_turn(
    hotel_id: uuid.UUID,
    conversation_id: uuid.UUID,
    text: str,
    reply: str,
    client_message_id: str | None,
    now: datetime,
    engine: Engine,
) -> None:
    with tenant_session(hotel_id, engine) as s:
        s.add_all(
            [
                Message(
                    hotel_id=hotel_id,
                    conversation_id=conversation_id,
                    client_message_id=client_message_id,
                    role="user",
                    content=text,
                    created_at=now,
                ),
                Message(
                    hotel_id=hotel_id,
                    conversation_id=conversation_id,
                    client_message_id=_reply_id(client_message_id) if client_message_id else None,
                    role="assistant",
                    content=reply,
                    created_at=now + timedelta(milliseconds=1),
                ),
            ]
        )
        s.execute(
            update(Conversation)
            .where(Conversation.hotel_id == hotel_id, Conversation.id == conversation_id)
            .values(last_message_at=now)
        )


def _last_assistant(values: dict[str, Any]) -> str:
    for m in reversed(values.get("messages") or []):
        if m.get("role") == "assistant":
            return str(m.get("content", ""))
    return ""


def handle_message(
    deps: GuestDeps,
    text: str,
    *,
    conversation_id: uuid.UUID | None = None,
    client_message_id: str | None = None,
    channel: str = "chat",
    wait_seconds: float = LOCK_WAIT_SECONDS,
) -> TurnResult:
    """Process one guest message for the hotel in ``deps.ctx`` (resolved by code, SEC-01)."""
    engine = deps.engine or app_engine()
    hotel_id = deps.ctx.hotel_id
    now = _now(deps.now)
    conv_id, previous = _open_conversation(hotel_id, conversation_id, channel, now, engine)
    deps = replace(deps, ctx=replace(deps.ctx, conversation_id=conv_id), engine=engine)
    try:
        with conversation_connection(hotel_id, conv_id, engine, wait_seconds=wait_seconds) as conn:
            if client_message_id:
                stored = _stored_reply(hotel_id, conv_id, client_message_id, engine)
                if stored is not None:
                    return TurnResult(conv_id, stored, duplicate=True)
            graph = build_guest_graph(checkpointer=PostgresSaver(conn))
            config: dict[str, Any] = {"configurable": {"thread_id": str(conv_id)}}
            paused = bool(graph.get_state(config).interrupts)
            payload: Any = (
                Command(resume=text)
                if paused
                else {"messages": [{"role": "user", "content": text}]}
            )
            path: list[str] = []
            scope = tracing.TraceScope(hotel_id, conv_id)
            with tracing.trace_turn("guest.turn", scope, input={"message": text}) as root:
                for chunk in graph.stream(payload, config, context=deps, stream_mode="updates"):
                    path += [k for k in chunk if not k.startswith("__")]
                snapshot = graph.get_state(config)
                if snapshot.interrupts:
                    path.append("confirm_gate")  # paused there, waiting for the guest
                reply = _last_assistant(snapshot.values)
                root.update(output={"reply": reply, "path": path})
            _store_turn(hotel_id, conv_id, text, reply, client_message_id, now, engine)
            return TurnResult(
                conv_id,
                reply,
                path=path,
                previous_conversation_id=previous,
                awaiting_confirmation=bool(snapshot.interrupts),
                state=dict(snapshot.values),
            )
    except ConversationBusy:
        return TurnResult(conv_id, PLEASE_WAIT)
