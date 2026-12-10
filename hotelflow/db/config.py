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

APP_ROLE = "hotelflow_app"

_DEFAULT_APP_URL = "postgresql+psycopg://hotelflow_app:hotelflow_app@localhost:5432/hotelflow"
_DEFAULT_OWNER_URL = "postgresql+psycopg://hotelflow:hotelflow@localhost:5432/hotelflow"


def app_database_url() -> str:
    return os.environ.get("DATABASE_URL", _DEFAULT_APP_URL)


def owner_database_url() -> str:
    return os.environ.get("MIGRATION_DATABASE_URL", _DEFAULT_OWNER_URL)


def app_role_credentials() -> tuple[str, str | None]:
    """User name and password of the app role, taken from ``DATABASE_URL``."""
    url = make_url(app_database_url())
    return url.username or "", url.password
