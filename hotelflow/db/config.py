"""Database URLs (SPEC §14, CLAUDE.md §5.1).

Two roles, two URLs:

* ``DATABASE_URL``: the **app role** (``hotelflow_app``). No ``BYPASSRLS``, not a table owner.
  Every request, tool and test of tenant data uses this one.
* ``MIGRATION_DATABASE_URL``: the **owner role** that runs Alembic and owns the tables.
  Never used by the API or tools.
"""

from __future__ import annotations

import os

from sqlalchemy.engine import make_url

from hotelflow.runtime import is_production

APP_ROLE = "hotelflow_app"

_DEFAULT_APP_URL = "postgresql+psycopg://hotelflow_app:hotelflow_app@localhost:5432/hotelflow"
_DEFAULT_OWNER_URL = "postgresql+psycopg://hotelflow:hotelflow@localhost:5432/hotelflow"


# libpq sslmodes that never fall back to an unencrypted connection.
SECURE_SSLMODES = ("require", "verify-ca", "verify-full")


def with_tls(url: str) -> str:
    """In production (``HOTELFLOW_ENV=production``) every database URL uses TLS: a URL without
    ``sslmode`` gets ``sslmode=require``; ``disable``/``allow``/``prefer`` are refused
    (Azure Database for PostgreSQL requires SSL, docs/deployment.md §4). Local URLs are
    returned unchanged."""
    if not is_production():
        return url
    parsed = make_url(url)
    mode = parsed.query.get("sslmode")
    if mode is None:
        parsed = parsed.update_query_dict({"sslmode": "require"})
    elif mode not in SECURE_SSLMODES:
        raise ValueError(f"production database URLs need sslmode=require or stricter, not {mode}")
    return parsed.render_as_string(hide_password=False)


def app_database_url() -> str:
    return with_tls(os.environ.get("DATABASE_URL", _DEFAULT_APP_URL))


def owner_database_url() -> str:
    return with_tls(os.environ.get("MIGRATION_DATABASE_URL", _DEFAULT_OWNER_URL))


def pool_settings() -> tuple[int, int]:
    """API connection pool (``DB_POOL_SIZE``, ``DB_MAX_OVERFLOW``). Local default 10 + 20;
    the Azure deployment sets 5 + 5 to stay inside B1MS's 35 user connections."""
    size = int(os.environ.get("DB_POOL_SIZE", "").strip() or 10)
    overflow = int(os.environ.get("DB_MAX_OVERFLOW", "").strip() or 20)
    if size < 1 or overflow < 0:
        raise ValueError("DB_POOL_SIZE must be >= 1 and DB_MAX_OVERFLOW >= 0")
    return size, overflow


def app_role_credentials() -> tuple[str, str | None]:
    """User name and password of the app role, taken from ``DATABASE_URL``."""
    url = make_url(app_database_url())
    return url.username or "", url.password
