"""Day 6 seed (owner, 15 Dec): each demo hotel gets a manager and a housekeeping login that open
their own hotel's portal (SEC-01, SEC-06); re-running the seed doesn't duplicate them."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, delete, select

from hotelflow.db import seed as seed_mod
from hotelflow.db.models import Hotel, User
from hotelflow.db.session import tenant_session

SLUGS = [spec.slug for spec in seed_mod.HOTELS]


@pytest.fixture
def seeded(owner_engine: Engine) -> Iterator[Engine]:
    # CI seeds the demo hotels before the tests and the notebooks use them afterwards, so only
    # remove the hotels this test created.
    existed = set()
    for slug in SLUGS:
        hid = seed_mod.demo_hotel_id(slug)
        with tenant_session(hid, owner_engine, allow_owner=True) as s:
            if s.get(Hotel, hid) is not None:
                existed.add(slug)
    now = datetime(2027, 1, 4, 4, 30, tzinfo=UTC)
    seed_mod.seed(engine=owner_engine, now=now)
    seed_mod.seed(engine=owner_engine, now=now)  # second run: hotels exist, nothing duplicated
    yield owner_engine
    for slug in set(SLUGS) - existed:
        hid = seed_mod.demo_hotel_id(slug)
        with tenant_session(hid, owner_engine, allow_owner=True) as s:
            s.execute(delete(Hotel).where(Hotel.id == hid))


def test_each_demo_hotel_has_one_manager_and_one_housekeeping_login(seeded: Engine) -> None:
    for slug in SLUGS:
        hid = seed_mod.demo_hotel_id(slug)
        with tenant_session(hid, seeded, allow_owner=True) as s:
            rows = s.execute(select(User.email, User.role).where(User.hotel_id == hid)).all()
        assert sorted(rows) == [
            (f"housekeeping@{slug}.demo", "housekeeping"),
            (f"manager@{slug}.demo", "manager"),
        ]


@pytest.mark.parametrize("role", ["manager", "housekeeping"])
@pytest.mark.parametrize("slug", SLUGS)
def test_demo_logins_open_their_own_hotel(seeded: Engine, api: Any, slug: str, role: str) -> None:
    res = api.post(
        "/api/login",
        json={"email": f"{role}@{slug}.demo", "password": seed_mod.STAFF_PASSWORD},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["hotel_slug"] == slug and body["role"] == role
    hdr = {"Authorization": f"Bearer {body['access_token']}"}
    assert api.get(f"/api/{slug}/housekeeping/today", headers=hdr).status_code == 200
    other = next(s for s in SLUGS if s != slug)
    assert api.get(f"/api/{other}/housekeeping/today", headers=hdr).status_code == 404
    assert api.get(f"/api/{slug}/dashboard", headers=hdr).status_code == (
        200 if role == "manager" else 403
    )


def test_sec06_production_seed_sets_the_secret_password_and_rotates_it(
    seeded: Engine, api: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Production logins use STAFF_PASSWORD, never demo-password; a new value replaces the old
    one on the next seed run (the migrate job runs the seed on every deploy)."""
    slug = SLUGS[0]
    email = f"manager@{slug}.demo"

    def login(password: str) -> int:
        return api.post("/api/login", json={"email": email, "password": password}).status_code

    monkeypatch.setenv("HOTELFLOW_ENV", "production")
    try:
        for secret in ("First-Secret-Pw-2026", "Second-Secret-Pw-2026"):
            monkeypatch.setenv("STAFF_PASSWORD", secret)
            seed_mod.seed(engine=seeded, now=datetime(2027, 1, 4, 4, 30, tzinfo=UTC))
            assert login(secret) == 200
            assert login(seed_mod.STAFF_PASSWORD) == 401
        assert login("First-Secret-Pw-2026") == 401
    finally:  # the shared test database keeps the local demo password
        monkeypatch.delenv("HOTELFLOW_ENV")
        monkeypatch.delenv("STAFF_PASSWORD")
        for spec in seed_mod.HOTELS:
            seed_mod.seed_staff(seeded, spec)
    assert login(seed_mod.STAFF_PASSWORD) == 200
