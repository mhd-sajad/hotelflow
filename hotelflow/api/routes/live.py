"""``WS /api/{hotel}/live`` (SPEC §8): a manager's live feed (see ``api/live.py``).

The JWT comes as the WebSocket subprotocol pair ``bearer, <token>``. A missing or bad token, a
token for another hotel or a non-manager role closes the socket with code 1008 before it is
accepted, so nothing is ever sent to it. The socket closes (1008) when the token expires, so a
feed never outlives the login; the web client logs in again and reconnects.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from hotelflow.api.deps import get_engine, lookup_hotel, staff_from_token
from hotelflow.api.errors import ApiError
from hotelflow.api.settings import get_settings

router = APIRouter(tags=["live"])


@router.websocket("/api/{hotel}/live")
async def live(websocket: WebSocket, hotel: str) -> None:
    app = websocket.app
    protocols = websocket.scope.get("subprotocols") or []
    token = protocols[1] if len(protocols) == 2 and protocols[0] == "bearer" else ""
    settings = app.dependency_overrides.get(get_settings, get_settings)()
    engine = app.dependency_overrides.get(get_engine, get_engine)()
    try:
        claims = staff_from_token(token, hotel, settings)
        found = lookup_hotel(engine, hotel)
        if found is None or found.id != claims.hotel_id or claims.role != "manager":
            raise ApiError(404, "hotel_not_found", "Hotel not found.")
    except ApiError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    hub = getattr(app.state, "live_hub", None)
    await websocket.accept(subprotocol="bearer")
    if hub is None:  # live updates switched off (LIVE_UPDATES=false)
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return
    hub.add(claims.hotel_id, websocket)
    try:
        await asyncio.wait_for(_until_closed(websocket), timeout=_seconds_left(claims.expires_at))
    except TimeoutError:  # token expired while connected
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(claims.hotel_id, websocket)


def _seconds_left(expires_at: datetime | None) -> float:
    if expires_at is None:
        return 0.0
    return max(0.0, (expires_at - datetime.now(UTC)).total_seconds())


async def _until_closed(websocket: WebSocket) -> None:
    while True:
        await websocket.receive_text()  # the client sends nothing; this waits for close
