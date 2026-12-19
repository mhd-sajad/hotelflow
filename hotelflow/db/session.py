"""The one way to touch tenant data: ``tenant_session(hotel_id)`` (CLAUDE.md §5.1, SEC-04).

It opens a transaction as the app role and runs ``SET LOCAL app.hotel_id`` (via ``set_config``
with ``is_local = true``) before anything else, so RLS scopes every statement in it. The setting
ends with the transaction, so a pooled connection never carries a tenant into the next request.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from hotelflow.db.config import APP_ROLE, app_database_url, pool_settings


@lru_cache(maxsize=1)
def app_engine() -> Engine:
    size, overflow = pool_settings()
    return create_engine(
        app_database_url(), pool_pre_ping=True, pool_size=size, max_overflow=overflow
    )


class NotAppRoleError(RuntimeError):
    """A tenant session was opened on a connection that is not the app role (SEC-04)."""


def set_tenant(session: Session, hotel_id: uuid.UUID, *, allow_owner: bool = False) -> None:
    if not isinstance(hotel_id, uuid.UUID):
        raise TypeError("hotel_id must be a uuid.UUID resolved by the tenant resolver (SEC-01)")
    user = session.execute(
        text("SELECT current_user, set_config('app.hotel_id', :h, true)"), {"h": str(hotel_id)}
    ).scalar_one()
    if user != APP_ROLE and not allow_owner:
        raise NotAppRoleError(f"tenant data must be read as '{APP_ROLE}', not '{user}'")


@contextmanager
def tenant_session(
    hotel_id: uuid.UUID, engine: Engine | None = None, *, allow_owner: bool = False
) -> Iterator[Session]:
    """Transaction scoped to one hotel. Commits on success, rolls back on any exception.

    Refuses any connection that is not the app role (so RLS can't be bypassed by handing a
    tool the owner engine). Only the seed and test fixtures pass ``allow_owner=True``.
    """
    with Session(engine or app_engine(), expire_on_commit=False) as session, session.begin():
        set_tenant(session, hotel_id, allow_owner=allow_owner)
        yield session
