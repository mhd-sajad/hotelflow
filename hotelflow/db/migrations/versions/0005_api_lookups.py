"""API lookups and live notifications (SPEC §8, SEC-01, SEC-04, owner decision 10 Dec, Day 5).

Revision ID: 0005_api_lookups
Revises: 0004_sessions_idempotency
Create Date: 2026-12-15

**Cross-hotel lookups.** RLS hides every hotel but the one in ``app.hotel_id``, yet two requests
must find a hotel *before* a tenant is known: the guest page (slug → hotel, the tenant resolver)
and staff login (email → user and hotel). The homepage also lists the hotels that chose to be
listed. These are the only three cross-hotel reads (SEC-04), each a ``SECURITY DEFINER``
function that:

* is owned by ``hotelflow_lookup``, a ``NOLOGIN`` role that can read **only** the columns the
  functions return (column-level grants) through a read-only RLS policy of its own;
* has a fixed ``search_path`` (``pg_catalog, pg_temp``) and fully qualified table names, so a
  caller can't swap a table or operator in;
* is executable by ``hotelflow_app`` only (``EXECUTE`` revoked from ``PUBLIC``).

The app role itself gains nothing: its policies and grants are unchanged.

**Live notifications** (SPEC §8 ``WS /live``, AC-06, AC-13): an ``AFTER INSERT OR UPDATE``
trigger on bookings, alerts, documents and conversations sends
``pg_notify('hotelflow_live', {"hotel_id", "table", "id", "op"})``. Postgres delivers it only
when the writing transaction commits, from whichever process wrote (API, agent, scheduler), and
the payload carries ids only; the API reads the row again inside that hotel's tenant session
before pushing it to that hotel's WebSocket clients. Conversations notify only when status,
summary or outcome change (not on every message).
"""

from collections.abc import Sequence

from alembic import op

from hotelflow.db.roles import ensure_safe_role_sql, give_to_role_sql

revision: str = "0005_api_lookups"
down_revision: str | None = "0004_sessions_idempotency"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "hotelflow_app"
LOOKUP_ROLE = "hotelflow_lookup"
LIVE_CHANNEL = "hotelflow_live"
LIVE_TABLES = ("bookings", "alerts", "documents", "conversations")

OWNER_SQL = f"""
ALTER FUNCTION public.hotelflow_hotel_by_slug(text) OWNER TO {LOOKUP_ROLE};
ALTER FUNCTION public.hotelflow_user_for_login(text) OWNER TO {LOOKUP_ROLE};
ALTER FUNCTION public.hotelflow_listed_hotels() OWNER TO {LOOKUP_ROLE};
"""

UPGRADE_SQL = f"""
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{LOOKUP_ROLE}') THEN
        CREATE ROLE {LOOKUP_ROLE} NOLOGIN;
    END IF;
END
$$;
ALTER ROLE {LOOKUP_ROLE} NOLOGIN;
{ensure_safe_role_sql(LOOKUP_ROLE)}
GRANT USAGE ON SCHEMA public TO {LOOKUP_ROLE};
-- Only the columns the three functions return or match on.
GRANT SELECT (id, slug, name, listed) ON public.hotels TO {LOOKUP_ROLE};
GRANT SELECT (id, hotel_id, email, password_hash, role) ON public.users TO {LOOKUP_ROLE};
CREATE POLICY lookup_read ON public.hotels FOR SELECT TO {LOOKUP_ROLE} USING (true);
CREATE POLICY lookup_read ON public.users FOR SELECT TO {LOOKUP_ROLE} USING (true);

-- Tenant resolver (SEC-01): slug -> hotel. Exact match on the stored (lowercase) slug.
CREATE FUNCTION public.hotelflow_hotel_by_slug(p_slug text)
RETURNS TABLE (id uuid, slug text, name text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $fn$
    SELECT h.id, h.slug, h.name FROM public.hotels h WHERE h.slug = p_slug
$fn$;

-- Staff login: email -> user, role, hotel. Case-insensitive like users_email_lower_unique.
CREATE FUNCTION public.hotelflow_user_for_login(p_email text)
RETURNS TABLE (user_id uuid, hotel_id uuid, hotel_slug text, role text, password_hash text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $fn$
    SELECT u.id, u.hotel_id, h.slug, u.role, u.password_hash
    FROM public.users u JOIN public.hotels h ON h.id = u.hotel_id
    WHERE lower(u.email) = lower(p_email)
$fn$;

-- Homepage: hotels that chose to be listed (slug and name only).
CREATE FUNCTION public.hotelflow_listed_hotels()
RETURNS TABLE (slug text, name text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $fn$
    SELECT h.slug, h.name FROM public.hotels h WHERE h.listed ORDER BY h.name
$fn$;

-- Grants first: after the owner changes, only the new owner (or a superuser) can change them.
REVOKE ALL ON FUNCTION public.hotelflow_hotel_by_slug(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.hotelflow_user_for_login(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.hotelflow_listed_hotels() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.hotelflow_hotel_by_slug(text) TO {APP_ROLE};
GRANT EXECUTE ON FUNCTION public.hotelflow_user_for_login(text) TO {APP_ROLE};
GRANT EXECUTE ON FUNCTION public.hotelflow_listed_hotels() TO {APP_ROLE};
{give_to_role_sql(LOOKUP_ROLE, OWNER_SQL)}

-- Live notifications (ids only; the API re-reads the row under RLS).
CREATE FUNCTION public.hotelflow_notify_live() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $fn$
BEGIN
    IF TG_TABLE_NAME = 'conversations' AND TG_OP = 'UPDATE' THEN
        IF NEW.status IS NOT DISTINCT FROM OLD.status
           AND NEW.summary IS NOT DISTINCT FROM OLD.summary
           AND NEW.outcome IS NOT DISTINCT FROM OLD.outcome THEN
            RETURN NULL;
        END IF;
    END IF;
    PERFORM pg_notify('{LIVE_CHANNEL}', json_build_object(
        'hotel_id', NEW.hotel_id, 'table', TG_TABLE_NAME, 'id', NEW.id, 'op', lower(TG_OP)
    )::text);
    RETURN NULL;
END
$fn$;
"""

DOWNGRADE_SQL = f"""
DROP FUNCTION IF EXISTS public.hotelflow_notify_live() CASCADE;
DROP FUNCTION IF EXISTS public.hotelflow_hotel_by_slug(text);
DROP FUNCTION IF EXISTS public.hotelflow_user_for_login(text);
DROP FUNCTION IF EXISTS public.hotelflow_listed_hotels();
DROP POLICY IF EXISTS lookup_read ON public.hotels;
DROP POLICY IF EXISTS lookup_read ON public.users;
REVOKE ALL ON public.hotels FROM {LOOKUP_ROLE};
REVOKE ALL ON public.users FROM {LOOKUP_ROLE};
REVOKE ALL ON SCHEMA public FROM {LOOKUP_ROLE};
"""


def _triggers_sql() -> str:
    return "\n".join(
        f"CREATE TRIGGER live_notify AFTER INSERT OR UPDATE ON public.{t} "
        f"FOR EACH ROW EXECUTE FUNCTION public.hotelflow_notify_live();"
        for t in LIVE_TABLES
    )


def upgrade() -> None:
    op.execute(UPGRADE_SQL)
    op.execute(_triggers_sql())


def downgrade() -> None:
    # CASCADE on the trigger function drops the four triggers. The role is kept (like the
    # app role in 0001): it may own objects in other databases of the same cluster.
    op.execute(DOWNGRADE_SQL)
