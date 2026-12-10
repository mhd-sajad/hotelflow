"""Alembic environment. Runs as the owner role (MIGRATION_DATABASE_URL).

After the migrations, the app role's LOGIN and password are synced from DATABASE_URL, so the
password lives only in the environment (SEC-06) and an existing dev volume needs no manual step.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from psycopg import sql
from sqlalchemy import Connection, create_engine, text

from hotelflow.db.config import APP_ROLE, app_role_credentials, owner_database_url
from hotelflow.db.models import Base

target_metadata = Base.metadata

if context.config.config_file_name is not None:
    fileConfig(context.config.config_file_name)


def _sync_app_role_login(connection: Connection) -> None:
    user, password = app_role_credentials()
    if user != APP_ROLE:
        raise RuntimeError(
            f"DATABASE_URL must connect as the app role '{APP_ROLE}' (SEC-04), not '{user}'."
        )
    if not password:
        return
    exists = connection.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": APP_ROLE}
    ).scalar()
    if not exists:
        return  # migrations not applied yet (e.g. downgrade to base)
    stmt = sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
        sql.Identifier(APP_ROLE), sql.Literal(password)
    )
    raw = connection.connection.driver_connection
    connection.exec_driver_sql(stmt.as_string(raw))


def run_migrations_offline() -> None:
    context.configure(url=owner_database_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(owner_database_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
            _sync_app_role_login(connection)
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
