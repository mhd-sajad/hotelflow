"""Production seed rules (owner, 19 Dec; docs/deployment.md §4; SEC-06)."""

from __future__ import annotations

import os
import subprocess

import pytest

from hotelflow.db import seed as seed_mod
from tests.conftest import ROOT

LOCAL = "postgresql+psycopg://hotelflow:x@localhost:5432/hotelflow"
AZURE = "postgresql+psycopg://hfadmin:x@psql-hf.postgres.database.azure.com:5432/hotelflow"


def test_local_seed_uses_the_public_demo_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOTELFLOW_ENV", raising=False)
    monkeypatch.delenv("STAFF_PASSWORD", raising=False)
    assert seed_mod.staff_password() == "demo-password"
    monkeypatch.setenv("STAFF_PASSWORD", "my-own-local-one")
    assert seed_mod.staff_password() == "my-own-local-one"


@pytest.mark.parametrize("value", ["", "demo-password", "short-pw"])
def test_sec06_production_refuses_a_missing_demo_or_short_password(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    monkeypatch.setenv("STAFF_PASSWORD", value)
    with pytest.raises(RuntimeError, match="STAFF_PASSWORD"):
        seed_mod.staff_password()


def test_production_takes_the_secret_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    monkeypatch.setenv("STAFF_PASSWORD", "Kq3vX9pLm2Rt8wZa")
    assert seed_mod.staff_password() == "Kq3vX9pLm2Rt8wZa"


def test_reset_is_allowed_only_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOTELFLOW_ENV", raising=False)
    seed_mod.ensure_local_reset(LOCAL)
    seed_mod.ensure_local_reset(LOCAL.replace("localhost", "db"))  # docker compose
    with pytest.raises(RuntimeError, match="refusing to reset"):
        seed_mod.ensure_local_reset(AZURE)
    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    with pytest.raises(RuntimeError, match="refusing to reset"):
        seed_mod.ensure_local_reset(LOCAL)


def test_seed_reset_refuses_production_before_touching_the_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import create_engine

    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    monkeypatch.setenv("STAFF_PASSWORD", "Kq3vX9pLm2Rt8wZa")
    engine = create_engine(AZURE)  # never connected: the check comes first
    with pytest.raises(RuntimeError, match="refusing to reset"):
        seed_mod.seed(reset=True, engine=engine)


def test_demo_reset_refuses_a_remote_database(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import create_engine

    from hotelflow.db.seed import demo

    monkeypatch.delenv("HOTELFLOW_ENV", raising=False)
    with pytest.raises(RuntimeError, match="refusing to reset"):
        demo.reset(create_engine(AZURE))


def test_demo_sh_reset_refuses_production() -> None:
    run = subprocess.run(  # noqa: S603 - our own script, fixed arguments
        ["bash", str(ROOT / "scripts" / "demo.sh"), "reset"],  # noqa: S607
        env={**os.environ, "HOTELFLOW_ENV": "production"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert run.returncode == 1
    assert "local demo only" in run.stderr
