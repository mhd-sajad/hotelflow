"""FastAPI entry point. Routes, auth and the tenant resolver arrive from Day 1."""

from fastapi import FastAPI

from hotelflow import __version__

app = FastAPI(title="HotelFlow AI", version=__version__)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe used by Docker, CI and Azure."""
    return {"status": "ok", "version": __version__}
