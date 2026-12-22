"""AC-05 (API part), SEC-01, SEC-04: the three cross-hotel lookups give away nothing but what
their caller needs, and no API route lets one hotel reach another."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from hotelflow.api.deps import AnyStaffDep, ManagerDep, get_engine
from hotelflow.api.errors import install
from hotelflow.api.security import StaffClaims, create_token
from hotelflow.api.settings import get_settings
from hotelflow.db.models import Conversation
from hotelflow.db.session import tenant_session
from tests.conftest import PASSWORD

LOOKUPS = {
    "hotelflow_hotel_by_slug": ["id", "slug", "name"],
    "hotelflow_user_for_login": ["user_id", "hotel_id", "hotel_slug", "role", "password_hash"],
    "hotelflow_listed_hotels": ["slug", "name"],
}


def test_sec04_lookups_are_security_definer_with_fixed_search_path(owner_engine) -> None:  # type: ignore[no-untyped-def]
    with owner_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT p.proname, p.prosecdef, p.proconfig, pg_get_userbyid(p.proowner) AS owner,"
                " has_function_privilege('hotelflow_app', p.oid, 'EXECUTE') AS app_exec,"
                " array(SELECT unnest(p.proargnames)) AS args "
                "FROM pg_proc p WHERE p.proname = ANY(:n)"
            ),
            {"n": list(LOOKUPS)},
        ).all()
        public_exec = c.execute(
            text(
                "SELECT bool_or(a.privilege_type = 'EXECUTE' AND a.grantee = 0) FROM pg_proc p, "
                "aclexplode(p.proacl) a WHERE p.proname = ANY(:n)"
            ),
            {"n": list(LOOKUPS)},
        ).scalar()
    assert {r.proname for r in rows} == set(LOOKUPS)
    for r in rows:
        assert r.prosecdef and r.owner == "hotelflow_lookup" and r.app_exec, r.proname
        assert r.proconfig == ["search_path=pg_catalog, pg_temp"], r.proname
        outs = [a for a in r.args if not a.startswith("p_")]
        assert outs == LOOKUPS[r.proname], r.proname  # only the columns the caller needs
    assert not public_exec


def test_sec04_lookup_role_cannot_log_in_or_read_anything_else(owner_engine) -> None:  # type: ignore[no-untyped-def]
    with owner_engine.connect() as c:
        role = c.execute(
            text("SELECT rolcanlogin, rolbypassrls, rolsuper FROM pg_roles WHERE rolname = :r"),
            {"r": "hotelflow_lookup"},
        ).one()
        c.rollback()
    assert not any(role)
    for sql in (
        "SELECT phone FROM bookings LIMIT 1",
        "SELECT timezone FROM hotels LIMIT 1",  # not one of its columns
        "SELECT content FROM messages LIMIT 1",
        "UPDATE hotels SET listed = true",
    ):
        with owner_engine.connect() as c, c.begin():
            c.execute(text("SET LOCAL ROLE hotelflow_lookup"))
            with pytest.raises(ProgrammingError):
                c.execute(text(sql))


def test_sec04_app_role_still_sees_only_its_own_hotel(make_hotel, app_engine) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    with tenant_session(a.id, app_engine) as s:
        assert (
            s.execute(text("SELECT count(*) FROM hotels WHERE id = :b"), {"b": b.id}).scalar() == 0
        )
        # The slug lookup finds B (that's its job) but returns id, slug and name only.
        row = s.execute(text("SELECT * FROM hotelflow_hotel_by_slug(:s)"), {"s": b.slug}).one()
        assert row._fields == ("id", "slug", "name")


def test_sec04_other_roles_cannot_call_the_lookups(owner_engine) -> None:  # type: ignore[no-untyped-def]
    with owner_engine.connect() as c, c.begin():
        c.execute(text("DROP ROLE IF EXISTS hf_test_nobody"))
        c.execute(text("CREATE ROLE hf_test_nobody NOLOGIN"))
        c.execute(text("GRANT USAGE ON SCHEMA public TO hf_test_nobody"))
        # A managed server's admin isn't superuser: it needs SET membership to switch roles.
        c.execute(text("GRANT hf_test_nobody TO CURRENT_USER WITH INHERIT FALSE, SET TRUE"))
        c.execute(text("SET LOCAL ROLE hf_test_nobody"))
        with pytest.raises(DBAPIError):
            with c.begin_nested():
                c.execute(text("SELECT * FROM hotelflow_user_for_login('x@y.z')"))
        c.execute(text("RESET ROLE"))
        c.execute(text("REVOKE ALL ON SCHEMA public FROM hf_test_nobody"))
        c.execute(text("DROP ROLE hf_test_nobody"))


# ------------------------------------------------------------------ staff tokens (SEC-01)


@pytest.fixture
def staff_app(app_engine, api_settings) -> TestClient:  # type: ignore[no-untyped-def]
    """A tiny app with one manager-only and one any-staff route behind the real dependencies."""
    router = APIRouter()

    @router.get("/api/{hotel}/probe-manager")
    def probe_manager(staff: ManagerDep) -> dict[str, Any]:
        return {"hotel_id": str(staff.hotel_id), "role": staff.claims.role}

    @router.get("/api/{hotel}/probe-staff")
    def probe_staff(staff: AnyStaffDep) -> dict[str, Any]:
        return {"hotel_id": str(staff.hotel_id), "role": staff.claims.role}

    app = FastAPI()
    install(app)
    app.include_router(router)
    app.dependency_overrides[get_engine] = lambda: app_engine
    app.dependency_overrides[get_settings] = lambda: api_settings
    return TestClient(app)


def _token(api_settings, hotel, role="manager") -> dict[str, str]:  # type: ignore[no-untyped-def]
    claims = StaffClaims(uuid.uuid4(), hotel.id, hotel.slug, role, "x@example.test")
    return {"Authorization": f"Bearer {create_token(claims, api_settings)}"}


def test_ac05_manager_token_of_hotel_a_on_hotel_b_url_is_404(
    staff_app, api_settings, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    ok = staff_app.get(f"/api/{a.slug}/probe-manager", headers=_token(api_settings, a))
    assert ok.status_code == 200 and ok.json()["hotel_id"] == str(a.id)
    other = staff_app.get(f"/api/{b.slug}/probe-manager", headers=_token(api_settings, a))
    unknown = staff_app.get("/api/no-such-hotel-q/probe-manager", headers=_token(api_settings, a))
    assert other.status_code == unknown.status_code == 404
    assert other.json() == unknown.json()  # can't tell "exists, not yours" from "no such hotel"


def test_ac05_forged_token_naming_b_with_a_hotel_id_is_refused(
    staff_app, api_settings, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    claims = StaffClaims(uuid.uuid4(), a.id, b.slug, "manager", "x@example.test")
    res = staff_app.get(
        f"/api/{b.slug}/probe-manager",
        headers={"Authorization": f"Bearer {create_token(claims, api_settings)}"},
    )
    assert res.status_code == 404


def test_staff_routes_need_a_valid_token_and_the_right_role(
    staff_app, api_settings, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    assert staff_app.get(f"/api/{h.slug}/probe-manager").status_code == 401
    bad = {"Authorization": "Bearer not.a.token"}
    assert staff_app.get(f"/api/{h.slug}/probe-manager", headers=bad).status_code == 401
    hk = _token(api_settings, h, "housekeeping")
    assert staff_app.get(f"/api/{h.slug}/probe-manager", headers=hk).status_code == 403
    assert staff_app.get(f"/api/{h.slug}/probe-staff", headers=hk).json()["role"] == "housekeeping"


def test_ac05_login_token_is_for_the_users_own_hotel(api, make_hotel, staff_user) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    email = staff_user(a)
    session = api.post("/api/login", json={"email": email, "password": PASSWORD}).json()
    assert session["hotel_slug"] == a.slug != b.slug


# ------------------------------------------------------------------ guest routes


def test_ac05_ending_another_hotels_conversation_does_nothing(
    api, make_hotel, conversation, app_engine
) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    conv_b = conversation(b)
    assert api.post(f"/api/{a.slug}/chat/{conv_b}/end").status_code == 204
    with tenant_session(b.id, app_engine) as s:
        assert s.get(Conversation, conv_b).status == "active"  # type: ignore[union-attr]


def test_ac05_public_page_never_shows_another_hotels_data(api, make_hotel) -> None:  # type: ignore[no-untyped-def]
    a = make_hotel({"Garden": (2, 0, "4000.00", ["G1"])})
    b = make_hotel({"Villa": (4, 2, "9000.00", ["V1"])})
    text_a = api.get(f"/api/{a.slug}/public").text
    assert "Villa" not in text_a and str(b.id) not in text_a and b.slug not in text_a
