"""Hotel ids for the BR-42 conversation job (SEC-04; owner decision 15 Dec, Day 5).

Revision ID: 0006_job_hotel_ids
Revises: 0005_api_lookups
Create Date: 2026-12-15

The job that ends idle conversations and writes their summaries (``hotelflow/jobs``) runs as
the app role, which sees one hotel at a time (RLS). It needs the list of hotels to visit, so
this adds a fourth cross-hotel lookup in the same shape as the three of 0005:
``hotelflow_hotel_ids()`` returns **hotel ids only** (no slug, name or anything else), is
``SECURITY DEFINER`` owned by the ``NOLOGIN`` role ``hotelflow_lookup`` (which can already read
``hotels.id``), has a fixed ``search_path`` and is executable by ``hotelflow_app`` only. The job
then opens each hotel's own tenant session, so every conversation, message and tool call it
reads or writes is still behind RLS.
"""

from collections.abc import Sequence

from alembic import op

from hotelflow.db.roles import give_to_role_sql

revision: str = "0006_job_hotel_ids"
down_revision: str | None = "0005_api_lookups"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "hotelflow_app"
LOOKUP_ROLE = "hotelflow_lookup"

OWNER_SQL = f"ALTER FUNCTION public.hotelflow_hotel_ids() OWNER TO {LOOKUP_ROLE};"

OWNER_SQL = f"ALTER FUNCTION public.hotelflow_hotel_ids() OWNER TO {LOOKUP_ROLE};"

UPGRADE_SQL = f"""
CREATE FUNCTION public.hotelflow_hotel_ids()
RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $fn$
    SELECT h.id FROM public.hotels h ORDER BY h.id
$fn$;
-- Grants first: after the owner changes, only the new owner (or a superuser) can change them.
REVOKE ALL ON FUNCTION public.hotelflow_hotel_ids() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.hotelflow_hotel_ids() TO {APP_ROLE};
{give_to_role_sql(LOOKUP_ROLE, OWNER_SQL)}
"""

DOWNGRADE_SQL = "DROP FUNCTION IF EXISTS public.hotelflow_hotel_ids();"


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
