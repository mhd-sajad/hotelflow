"""FastAPI entry point (SPEC §8): ``uv run uvicorn hotelflow.api.main:app --reload``.

``create_app()`` wires the error shape, CORS (``CORS_ORIGINS``), the liveness and readiness
probes and the routers. OpenAPI docs are at ``/docs``.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from hotelflow import __version__
from hotelflow.api import errors
from hotelflow.api.deps import EngineDep
from hotelflow.api.errors import ApiError
from hotelflow.api.routes import auth, chat, public
from hotelflow.api.settings import get_settings


def create_app() -> FastAPI:
    app = FastAPI(title="HotelFlow AI", version=__version__)
    errors.install(app)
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
    return app


app = create_app()
