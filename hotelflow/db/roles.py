"""Role SQL shared by the migrations (SEC-04, docs/deployment.md §4)."""

from __future__ import annotations


def ensure_safe_role_sql(role: str) -> str:
    """SQL that makes ``role`` a plain role: no superuser, BYPASSRLS, CREATEDB, CREATEROLE or
    replication (SEC-04).

    A superuser (local Docker, CI) sets the attributes with ``ALTER ROLE``. A managed server's
    admin (Azure Database for PostgreSQL: ``CREATEROLE`` but not superuser) may not name the
    SUPERUSER/BYPASSRLS/REPLICATION attributes in PG 16, and a role it creates can't have them
    anyway; there the SQL only checks them and stops the migration if any is set.
    Used by 0001 (app role) and 0005 (lookup role); docs/deployment.md §4.
    """
    return f"""
DO $role$
BEGIN
    IF (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        ALTER ROLE {role} NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
    ELSIF EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = '{role}'
        AND (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication)
    ) THEN
        RAISE EXCEPTION 'role {role} has superuser, BYPASSRLS, CREATEDB, CREATEROLE or '
            'REPLICATION; remove them as an administrator before migrating (SEC-04)';
    END IF;
END
$role$;
"""  # noqa: S608 - role names are module constants, never input


def give_to_role_sql(role: str, alter_owner_statements: str) -> str:
    """Run ``ALTER … OWNER TO role`` statements so they also work without superuser.

    PG 16 lets a non-superuser give an object to ``role`` only if it may ``SET ROLE`` to it and
    ``role`` may create in the schema. On a managed server (Azure: the admin has ``CREATEROLE``,
    so ``ADMIN OPTION`` on roles it created, but not superuser) this grants the admin
    ``SET``-only membership (``INHERIT FALSE``: no privileges of ``role`` flow to the admin) and
    lends ``role`` ``CREATE`` on ``public`` just for the statements. A superuser skips both.
    """
    return f"""
DO $own$
BEGIN
    IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        IF NOT pg_has_role(current_user, '{role}', 'SET') THEN
            EXECUTE format('GRANT {role} TO %I WITH INHERIT FALSE, SET TRUE', current_user);
        END IF;
        GRANT CREATE ON SCHEMA public TO {role};
    END IF;
END
$own$;
{alter_owner_statements.strip()}
REVOKE CREATE ON SCHEMA public FROM {role};
"""  # noqa: S608 - role names are module constants, never input
