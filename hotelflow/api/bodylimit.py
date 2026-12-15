"""Upload size caps checked on ``Content-Length`` before the body is read (SPEC §7.1 stage 2).

Starlette spools a whole multipart body before a route (or its dependencies) runs, so the size
check inside a route only caps memory, not what the server accepts. This ASGI middleware refuses
an oversized upload with 413 from its headers alone. A request without the header (chunked) still
meets the in-route check; in the hosting session the reverse proxy adds a hard body limit too.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from hotelflow.api import media
from hotelflow.rag import ingest

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

MULTIPART_OVERHEAD = 64 * 1024  # form boundaries and part headers around the file

# (method, path pattern, file limit, message)
RULES: list[tuple[str, re.Pattern[str], int, str]] = [
    ("POST", re.compile(r"^/api/[^/]+/documents/?$"), ingest.MAX_PDF_BYTES, ingest.MSG_TOO_LARGE),
    (
        "PUT",
        re.compile(r"^/api/[^/]+/room-types/[^/]+/image/?$"),
        media.MAX_BYTES,
        "The photo must be 5 MB or smaller.",
    ),
]


class UploadSizeLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            for method, pattern, limit, message in RULES:
                if scope["method"] == method and pattern.match(scope["path"]):
                    if _content_length(scope) > limit + MULTIPART_OVERHEAD:
                        await _refuse(send, message)
                        return
                    break
        await self.app(scope, receive, send)


def _content_length(scope: Scope) -> int:
    for name, value in scope.get("headers", []):
        if name == b"content-length":
            raw = value.decode("latin-1").strip()
            return int(raw) if raw.isdigit() else 0
    return 0


async def _refuse(send: Send, message: str) -> None:
    body = json.dumps({"code": "file_too_large", "message": message}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
