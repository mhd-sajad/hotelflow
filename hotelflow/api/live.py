"""Live portal updates: ``WS /api/{hotel}/live`` (SPEC §8, §11.1; AC-06, AC-13).

How an event travels:

1. Any process commits a write to ``bookings``, ``alerts``, ``documents`` or ``conversations``
   (agent, manager, scheduler job). The trigger of migration 0005 sends
   ``pg_notify('hotelflow_live', {hotel_id, table, id, op})``: ids only.
2. :class:`LiveHub` keeps one ``LISTEN hotelflow_live`` connection per API process (app role).
3. For each notification it re-reads that row **inside that hotel's tenant session** (RLS) and
   builds the same shape the REST routes return (phones masked, SEC-08).
4. It sends the event only to WebSockets opened with a manager token **for that hotel**
   (``hid`` in the JWT, checked against the URL slug, SEC-01).

Browsers can't set headers on a WebSocket, so the token travels as the subprotocol pair
``["bearer", <jwt>]``; the server answers with the ``bearer`` subprotocol.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections import defaultdict
from typing import Any

import psycopg
from fastapi import WebSocket
from sqlalchemy import Engine, select
from starlette.concurrency import run_in_threadpool

from hotelflow.api import views
from hotelflow.db.models import Alert, Booking, Conversation, Document
from hotelflow.db.session import tenant_session

log = logging.getLogger(__name__)
CHANNEL = "hotelflow_live"


def build_event(
    engine: Engine, hotel_id: uuid.UUID, table: str, row_id: uuid.UUID
) -> dict[str, Any] | None:
    """Re-read the row under RLS and turn it into a ``LiveEvent`` (``web/src/api/types.ts``)."""
    with tenant_session(hotel_id, engine) as s:
        if table == "bookings":
            b = s.scalars(
                select(Booking).where(Booking.hotel_id == hotel_id, Booking.id == row_id)
            ).one_or_none()
            if b is None:
                return None
            out = views.bookings_out(s, views.load_hotel(s, hotel_id), [b])[0]
            return {"type": "booking", "booking": out.model_dump(mode="json")}
        if table == "alerts":
            a = s.scalars(
                select(Alert).where(Alert.hotel_id == hotel_id, Alert.id == row_id)
            ).one_or_none()
            return (
                None
                if a is None
                else {"type": "alert", "alert": views.alert_out(a).model_dump(mode="json")}
            )
        if table == "conversations":
            c = s.scalars(
                select(Conversation).where(
                    Conversation.hotel_id == hotel_id, Conversation.id == row_id
                )
            ).one_or_none()
            return (
                None
                if c is None
                else {
                    "type": "conversation",
                    "conversation": views.conversation_summary(c).model_dump(mode="json"),
                }
            )
        if table == "documents":
            d = s.scalars(
                select(Document).where(Document.hotel_id == hotel_id, Document.id == row_id)
            ).one_or_none()
            return (
                None
                if d is None
                else {
                    "type": "document",
                    "document": views.document_out(d).model_dump(mode="json"),
                }
            )
    return None


class LiveHub:
    def __init__(self, dsn: str, engine: Engine) -> None:
        self._dsn = dsn
        self._engine = engine
        self._sockets: dict[uuid.UUID, set[WebSocket]] = defaultdict(set)
        self._task: asyncio.Task[None] | None = None
        self.ready = asyncio.Event()

    def add(self, hotel_id: uuid.UUID, ws: WebSocket) -> None:
        self._sockets[hotel_id].add(ws)

    def remove(self, hotel_id: uuid.UUID, ws: WebSocket) -> None:
        self._sockets[hotel_id].discard(ws)

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task

    async def _run(self) -> None:
        delay = 1.0
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    self._dsn, autocommit=True
                ) as conn:
                    await conn.execute(f"LISTEN {CHANNEL}")
                    self.ready.set()
                    delay = 1.0
                    async for note in conn.notifies():
                        await self.dispatch(note.payload)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.ready.clear()
                log.exception("live listener lost its connection; retrying in %.0f s", delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)

    async def dispatch(self, payload: str) -> None:
        try:
            data = json.loads(payload)
            hotel_id, row_id, table = (
                uuid.UUID(data["hotel_id"]),
                uuid.UUID(data["id"]),
                data["table"],
            )
        except (ValueError, KeyError, TypeError):
            return
        sockets = list(self._sockets.get(hotel_id, ()))
        if not sockets:
            return  # nobody of this hotel is watching: don't even read the row
        event = await run_in_threadpool(build_event, self._engine, hotel_id, table, row_id)
        if event is None:
            return
        for ws in sockets:
            try:
                await ws.send_json(event)
            except Exception:
                self.remove(hotel_id, ws)
