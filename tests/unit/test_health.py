"""Day 0 smoke test: the package imports and the API answers /health (SPEC §17 Day 0 gate)."""

from fastapi.testclient import TestClient

from hotelflow import __version__
from hotelflow.api.main import app


def test_health_returns_ok() -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}
