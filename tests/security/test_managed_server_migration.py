"""SEC-04 on a managed server: migrations run by an admin that is **not** a superuser.

Azure Database for PostgreSQL gives the admin login ``CREATEROLE`` and ``CREATEDB`` but not
superuser (docs/deployment.md §4). PG 16 then refuses ``ALTER ROLE … NOSUPERUSER NOBYPASSRLS``
and ``ALTER FUNCTION … OWNER TO`` a role the admin can't ``SET ROLE`` to. This test builds that
situation on the CI server: a throw-away database owned by a non-superuser admin, then runs
``alembic upgrade head`` as that admin and checks the result is as safe as the local one.

Roles are cluster-wide, so ``hotelflow_app`` and ``hotelflow_lookup`` already exist; the test
gives the admin ``ADMIN OPTION`` on them, which is what a non-superuser gets on roles it
created itself. Needs the owner role of MIGRATION_DATABASE_URL to be a superuser (local Docker
and CI); skipped otherwise.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from hotelflow.db.config import APP_ROLE, app_database_url, owner_database_url
from tests.conftest import ROOT

ADMIN = "hf_test_managed_admin"
DB = "hf_test_managed"
LOOKUP_ROLE = "hotelflow_lookup"


def _superuser_url() -> URL:
    return make_url(owner_database_url())


@pytest.fixture
def managed_db() -> Iterator[tuple[URL, URL]]:
    owner = _superuser_url()
    engine = create_engine(owner, isolation_level="AUTOCOMMIT")
    with engine.connect() as c:
        if not c.execute(
            text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        ).scalar():
            pytest.skip("needs a superuser owner role to build the managed-server copy")
    password = secrets.token_hex(16)

    def cleanup() -> None:
        with engine.connect() as c:
            c.execute(text(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)"))
            exists = c.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ADMIN})
            if exists.scalar():
                c.execute(text(f"DROP OWNED BY {ADMIN}"))
                c.execute(text(f"DROP ROLE {ADMIN}"))

    cleanup()
    with engine.connect() as c:
        c.execute(text(f"CREATE ROLE {ADMIN} LOGIN CREATEROLE CREATEDB PASSWORD '{password}'"))
        # What CREATEROLE gives on roles it created itself (PG 16 default: no INHERIT, no SET).
        for role in (APP_ROLE, LOOKUP_ROLE):
            if c.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).scalar():
                c.execute(
                    text(f"GRANT {role} TO {ADMIN} WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
                )
        c.execute(text(f"CREATE DATABASE {DB} OWNER {ADMIN}"))
    # Azure: allow-listed extensions; here the superuser creates them, as the admin would.
    ext = create_engine(owner.set(database=DB), isolation_level="AUTOCOMMIT")
    with ext.connect() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
    ext.dispose()
    admin_url = owner.set(username=ADMIN, password=password, database=DB)
    app_url = make_url(app_database_url()).set(database=DB)
    try:
        yield admin_url, app_url
    finally:
        cleanup()
        engine.dispose()


def test_sec04_migrations_run_without_superuser(managed_db: tuple[URL, URL]) -> None:
    admin_url, app_url = managed_db
    env = {
        **os.environ,
        "MIGRATION_DATABASE_URL": admin_url.render_as_string(hide_password=False),
        "DATABASE_URL": app_url.render_as_string(hide_password=False),
    }
    run = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-3000:]

    engine = create_engine(admin_url)
    with engine.connect() as c:
        assert not c.execute(
            text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        ).scalar()
        for role in (APP_ROLE, LOOKUP_ROLE):
            attrs = c.execute(
                text(
                    "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication "
                    "FROM pg_roles WHERE rolname = :r"
                ),
                {"r": role},
            ).one()
            assert not any(attrs), (role, attrs)
        owned = c.execute(
            text(
                "SELECT count(*) FROM pg_class WHERE relowner = "
                "(SELECT oid FROM pg_roles WHERE rolname = :r)"
            ),
            {"r": APP_ROLE},
        ).scalar()
        assert owned == 0
        rls = c.execute(
            text(
                "SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class "
                "WHERE relname IN ('hotels', 'bookings', 'users', 'doc_chunks') "
                "AND relnamespace = 'public'::regnamespace"
            )
        ).scalar()
        assert rls
        lookups = c.execute(
            text(
                "SELECT p.proname, pg_get_userbyid(p.proowner) AS owner, p.prosecdef, "
                "has_function_privilege(:app, p.oid, 'EXECUTE') AS app_exec, "
                "coalesce((SELECT bool_or(a.grantee = 0) FROM aclexplode(p.proacl) a), true) "
                "AS public_exec FROM pg_proc p WHERE p.proname LIKE 'hotelflow\\_%'"
            ),
            {"app": APP_ROLE},
        ).all()
        assert {r.proname for r in lookups} >= {
            "hotelflow_hotel_by_slug",
            "hotelflow_user_for_login",
            "hotelflow_listed_hotels",
            "hotelflow_hotel_ids",
        }
        for r in lookups:
            if r.prosecdef:
                assert r.owner == LOOKUP_ROLE and r.app_exec and not r.public_exec, r
        # The lookup role got CREATE on public only for the owner change.
        assert not c.execute(
            text("SELECT has_schema_privilege(:r, 'public', 'CREATE')"), {"r": LOOKUP_ROLE}
        ).scalar()
    engine.dispose()

    # The app role still sees nothing without a tenant (RLS on, no BYPASSRLS).
    app = create_engine(app_url)
    with app.connect() as c:
        assert c.execute(text("SELECT count(*) FROM hotels")).scalar() == 0
    app.dispose()
