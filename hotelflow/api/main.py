"""FastAPI entry point (SPEC §8): ``uv run uvicorn hotelflow.api.main:app --reload``.

``create_app()`` wires the error shape, CORS (``CORS_ORIGINS``), the liveness and readiness
probes and the routers. OpenAPI docs are at ``/docs``.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from hotelflow import __version__
from hotelflow.api import errors, media
from hotelflow.api.bodylimit import UploadSizeLimit
from hotelflow.api.deps import EngineDep, get_engine
from hotelflow.api.errors import ApiError
from hotelflow.api.live import LiveHub
from hotelflow.api.media import (
    CACHE_CONTROL,
    PHOTO_NAME,
    URL_PREFIX,
    media_dir,
    media_storage,
)
from hotelflow.api.routes import auth, chat, documents, housekeeping, live, manager, public
from hotelflow.api.settings import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load the two models first when ``PRELOAD_MODELS=true`` (the API image), then start the
    live-update listener (``api/live.py``) unless ``LIVE_UPDATES=false``."""
    if os.environ.get("PRELOAD_MODELS", "false").lower() in {"1", "true", "yes"}:
        from hotelflow.model_files import preload

        await run_in_threadpool(preload)
    hub = None
    if os.environ.get("LIVE_UPDATES", "true").lower() not in {"0", "false", "no"}:
        engine = app.dependency_overrides.get(get_engine, get_engine)()
        dsn = engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
        hub = LiveHub(dsn, engine)
        hub.start()
    app.state.live_hub = hub
    try:
        yield
    finally:
        if hub is not None:
            await hub.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="HotelFlow AI", version=__version__, lifespan=lifespan)
    errors.install(app)
    # Lists repeat the same keys per row: 290 bookings are 160 KB as JSON, about 15 KB gzipped.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
    app.add_middleware(UploadSizeLimit)  # inside CORS, so a 413 still carries CORS headers
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(get_settings().cors_origins),
        allow_credentials=False,  # the JWT travels in the Authorization header, not a cookie
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe used by Docker and CI."""
        return {"status": "ok", "version": __version__}

    @app.get("/ready")
    def ready(engine: EngineDep) -> dict[str, str]:
        """Readiness: the database answers as the app role and migration 0005 is applied."""
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT count(*) FROM hotelflow_listed_hotels()")).scalar_one()
        except Exception as exc:
            raise ApiError(503, "not_ready", "Database not ready.") from exc
        return {"status": "ready"}

    app.include_router(public.router)
    app.include_router(auth.router)
    app.include_router(chat.router)
    app.include_router(manager.router)
    app.include_router(documents.router)
    app.include_router(housekeeping.router)
    app.include_router(live.router)
    # Room-type photos; public like the guest page that shows them.
    if media_storage() == "azure_blob":

        @app.get(URL_PREFIX + "/rooms/{name}", include_in_schema=False)
        def room_photo(name: str) -> Response:
            """A photo from the private Blob container (docs/deployment.md §4)."""
            data = media.blob_photos().read(name) if PHOTO_NAME.match(name) else None
            if data is None:
                raise ApiError(404, "not_found", "Photo not found.")
            return Response(data, media_type="image/webp", headers={"Cache-Control": CACHE_CONTROL})

    else:
        folder = media_dir()
        folder.mkdir(parents=True, exist_ok=True)
        app.mount(URL_PREFIX, StaticFiles(directory=folder), name="media")
    return app


app = create_app()
