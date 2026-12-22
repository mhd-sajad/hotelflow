"""Production settings (`HOTELFLOW_ENV=production`, docs/deployment.md §4; SEC-06)."""

from __future__ import annotations

import pytest

from hotelflow.api.settings import get_settings
from hotelflow.db.config import app_database_url, owner_database_url, pool_settings, with_tls
from hotelflow.runtime import environment, is_production

AZURE = "postgresql+psycopg://hotelflow_app:pw@psql-x.postgres.database.azure.com:5432/hotelflow"


@pytest.fixture(autouse=True)
def _fresh_settings():  # type: ignore[no-untyped-def]
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_environment_defaults_to_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOTELFLOW_ENV", raising=False)
    assert environment() == "local" and not is_production()
    monkeypatch.setenv("HOTELFLOW_ENV", " Production ")
    assert is_production()


def test_unknown_environment_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOTELFLOW_ENV", "prod")
    with pytest.raises(ValueError, match="HOTELFLOW_ENV"):
        environment()


def test_local_urls_are_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOTELFLOW_ENV", raising=False)
    assert with_tls(AZURE) == AZURE


def test_production_adds_sslmode_require(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", AZURE)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", AZURE.replace("hotelflow_app", "hfadmin"))
    assert app_database_url() == AZURE + "?sslmode=require"
    assert owner_database_url().endswith("?sslmode=require")
    assert ":pw@" in app_database_url()  # password kept for the driver


@pytest.mark.parametrize("mode", ["require", "verify-ca", "verify-full"])
def test_production_keeps_a_secure_sslmode(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    assert with_tls(f"{AZURE}?sslmode={mode}").endswith(f"sslmode={mode}")


@pytest.mark.parametrize("mode", ["disable", "allow", "prefer"])
def test_production_refuses_plain_text_sslmodes(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    with pytest.raises(ValueError, match="sslmode"):
        with_tls(f"{AZURE}?sslmode={mode}")


def test_pool_defaults_and_b1ms_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DB_POOL_SIZE", raising=False)
    monkeypatch.delenv("DB_MAX_OVERFLOW", raising=False)
    assert pool_settings() == (10, 20)
    monkeypatch.setenv("DB_POOL_SIZE", "5")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "5")
    assert pool_settings() == (5, 5)
    monkeypatch.setenv("DB_POOL_SIZE", "0")
    with pytest.raises(ValueError):
        pool_settings()


def _production(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    defaults = {"JWT_SECRET": "x" * 48, "PUBLIC_BASE_URL": "https://hf.example.io/"}
    for key, value in {**defaults, **env}.items():
        monkeypatch.setenv(key, value)


def test_production_settings_use_the_public_url_for_cors(monkeypatch: pytest.MonkeyPatch) -> None:
    _production(monkeypatch)
    s = get_settings()
    assert s.public_base_url == "https://hf.example.io"
    assert s.cors_origins == ("https://hf.example.io",)


@pytest.mark.parametrize("secret", ["", "change-me", "short"])
def test_sec06_production_refuses_a_missing_or_weak_jwt_secret(
    monkeypatch: pytest.MonkeyPatch, secret: str
) -> None:
    _production(monkeypatch, JWT_SECRET=secret)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        get_settings()


@pytest.mark.parametrize("url", ["", "http://hf.example.io"])
def test_production_needs_an_https_public_url(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    _production(monkeypatch, PUBLIC_BASE_URL=url)
    with pytest.raises(RuntimeError, match="PUBLIC_BASE_URL"):
        get_settings()


def test_local_settings_still_start_without_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOTELFLOW_ENV", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    s = get_settings()
    assert s.public_base_url == "http://localhost:5173"
    assert s.cors_origins == ("http://localhost:5173",)
