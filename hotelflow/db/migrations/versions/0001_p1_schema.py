"""P1 schema, RLS and app role (SPEC §6, SEC-01..SEC-05, BR-12).

Revision ID: 0001_p1_schema
Revises:
Create Date: 2026-12-10

Written as plain SQL so every constraint and policy is visible in one place.
Tenant child tables use composite foreign keys ``(hotel_id, x_id)`` so a row can never point at
another hotel's row, even though FK checks themselves bypass RLS.
"""

from collections.abc import Sequence

from alembic import op

from hotelflow.db.roles import ensure_safe_role_sql

revision: str = "0001_p1_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "hotelflow_app"

# Every tenant table, in creation order. `hotels` is scoped by its own id.
TENANT_TABLES = [
    "users",
    "room_types",
    "rooms",
    "conversations",
    "bookings",
    "documents",
    "doc_chunks",
    "coverage_checks",
    "messages",
    "tool_calls",
    "alerts",
    "audit_log",
]

# Least privilege for the app role. Logs are append-only; bookings are never deleted
# (cancel is a status change, BR-32).
GRANTS = {
    "hotels": "SELECT, INSERT, UPDATE",
    "users": "SELECT, INSERT, UPDATE, DELETE",
    "room_types": "SELECT, INSERT, UPDATE, DELETE",
    "rooms": "SELECT, INSERT, UPDATE, DELETE",
    "conversations": "SELECT, INSERT, UPDATE",
    "bookings": "SELECT, INSERT, UPDATE",
    "documents": "SELECT, INSERT, UPDATE, DELETE",
    "doc_chunks": "SELECT, INSERT, UPDATE, DELETE",
    "coverage_checks": "SELECT, INSERT, UPDATE, DELETE",
    "messages": "SELECT, INSERT",
    "tool_calls": "SELECT, INSERT",
    "alerts": "SELECT, INSERT, UPDATE",
    "audit_log": "SELECT, INSERT",
}

# NULLIF(..., '') + missing_ok: an unset or reset app.hotel_id matches no rows (fail closed).
TENANT = "NULLIF(current_setting('app.hotel_id', true), '')::uuid"

SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE hotels (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug             text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
    name             text NOT NULL,
    timezone         text NOT NULL DEFAULT 'Asia/Kolkata',
    checkin_time     time NOT NULL DEFAULT '12:00',
    checkout_time    time NOT NULL DEFAULT '11:00',
    max_advance_days integer NOT NULL DEFAULT 90 CHECK (max_advance_days BETWEEN 1 AND 730),
    cancel_cutoff_h  integer NOT NULL DEFAULT 24 CHECK (cancel_cutoff_h BETWEEN 0 AND 720),
    listed           boolean NOT NULL DEFAULT false,
    created_at       timestamptz NOT NULL DEFAULT now(),
    -- BR-02: the gap between checkout and check-in is the cleaning window, so back-to-back
    -- stays on one room never overlap.
    CONSTRAINT hotels_checkout_before_checkin CHECK (checkout_time <= checkin_time)
);

CREATE TABLE users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id      uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    email         text NOT NULL,
    password_hash text NOT NULL,
    role          text NOT NULL CHECK (role IN ('manager', 'housekeeping')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT users_email_unique UNIQUE (email)
);
CREATE UNIQUE INDEX users_email_lower_unique ON users (lower(email));

CREATE TABLE room_types (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id          uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    name              text NOT NULL,
    capacity_adults   integer NOT NULL CHECK (capacity_adults >= 1),
    capacity_children integer NOT NULL DEFAULT 0 CHECK (capacity_children >= 0),
    description       text NOT NULL DEFAULT '',
    nightly_price     numeric(10, 2) NOT NULL CHECK (nightly_price > 0),
    image_url         text,
    CONSTRAINT room_types_hotel_id_id UNIQUE (hotel_id, id),
    CONSTRAINT room_types_hotel_name UNIQUE (hotel_id, name)
);

CREATE TABLE rooms (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id     uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    room_type_id uuid NOT NULL,
    number       text NOT NULL,
    floor        integer NOT NULL DEFAULT 0,
    status       text NOT NULL DEFAULT 'ready' CHECK (status IN ('ready', 'out_of_service')),
    CONSTRAINT rooms_hotel_id_id UNIQUE (hotel_id, id),
    CONSTRAINT rooms_hotel_number UNIQUE (hotel_id, number),
    CONSTRAINT rooms_room_type_fk FOREIGN KEY (hotel_id, room_type_id)
        REFERENCES room_types (hotel_id, id)
);

CREATE TABLE conversations (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id          uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    channel           text NOT NULL DEFAULT 'chat' CHECK (channel IN ('chat', 'voice')),
    started_at        timestamptz NOT NULL DEFAULT now(),
    ended_at          timestamptz,
    guest_phone       text,
    summary           text,
    outcome           text,
    langfuse_trace_id text,
    CONSTRAINT conversations_hotel_id_id UNIQUE (hotel_id, id)
);

CREATE TABLE bookings (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id           uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    reference          text NOT NULL CHECK (reference ~ '^HF-[0-9]+$'),
    room_id            uuid NOT NULL,
    guest_name         text NOT NULL CHECK (length(btrim(guest_name)) > 0),
    phone              text NOT NULL,
    email              text,
    start_at           timestamptz NOT NULL,
    end_at             timestamptz NOT NULL,
    adults             integer NOT NULL CHECK (adults >= 1),
    children           integer NOT NULL DEFAULT 0 CHECK (children >= 0),
    status             text NOT NULL DEFAULT 'confirmed'
                       CHECK (status IN ('confirmed', 'checked_in', 'completed', 'cancelled',
                                         'no_show')),
    price_total        numeric(10, 2) NOT NULL CHECK (price_total >= 0),
    payment_status     text NOT NULL DEFAULT 'pay_at_hotel'
                       CHECK (payment_status IN ('pay_at_hotel')),
    extends_booking_id uuid,
    channel            text NOT NULL DEFAULT 'chat' CHECK (channel IN ('chat', 'manager', 'voice')),
    conversation_id    uuid,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT bookings_hotel_id_id UNIQUE (hotel_id, id),
    CONSTRAINT bookings_hotel_reference UNIQUE (hotel_id, reference),
    CONSTRAINT bookings_range_valid CHECK (end_at > start_at),
    CONSTRAINT bookings_room_fk FOREIGN KEY (hotel_id, room_id)
        REFERENCES rooms (hotel_id, id),
    CONSTRAINT bookings_extends_fk FOREIGN KEY (hotel_id, extends_booking_id)
        REFERENCES bookings (hotel_id, id),
    CONSTRAINT bookings_conversation_fk FOREIGN KEY (hotel_id, conversation_id)
        REFERENCES conversations (hotel_id, id) ON DELETE SET NULL (conversation_id),
    -- BR-12: no two active bookings on one room may overlap, enforced by the database.
    CONSTRAINT bookings_no_overlap EXCLUDE USING gist (
        room_id WITH =,
        tstzrange(start_at, end_at, '[)') WITH &&
    ) WHERE (status IN ('confirmed', 'checked_in'))
);
CREATE INDEX bookings_hotel_start ON bookings (hotel_id, start_at);

CREATE TABLE documents (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id    uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    filename    text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('policy_pdf', 'manager_faq')),
    version     integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    status      text NOT NULL DEFAULT 'uploaded'
                CHECK (status IN ('uploaded', 'processing', 'ready', 'failed')),
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT documents_hotel_id_id UNIQUE (hotel_id, id)
);

CREATE TABLE doc_chunks (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id      uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    document_id   uuid NOT NULL,
    section_title text NOT NULL DEFAULT '',
    content       text NOT NULL,
    embedding     vector(384) NOT NULL,
    chunk_index   integer NOT NULL CHECK (chunk_index >= 0),
    CONSTRAINT doc_chunks_document_fk FOREIGN KEY (hotel_id, document_id)
        REFERENCES documents (hotel_id, id) ON DELETE CASCADE,
    CONSTRAINT doc_chunks_document_index UNIQUE (document_id, chunk_index)
);
CREATE INDEX doc_chunks_hotel ON doc_chunks (hotel_id);
CREATE INDEX doc_chunks_embedding_hnsw ON doc_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE coverage_checks (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id       uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    question_key   text NOT NULL,
    question       text NOT NULL,
    status         text NOT NULL CHECK (status IN ('covered', 'missing', 'answered')),
    manager_answer text,
    checked_at     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT coverage_checks_hotel_key UNIQUE (hotel_id, question_key)
);

CREATE TABLE messages (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id        uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    conversation_id uuid NOT NULL,
    role            text NOT NULL CHECK (role IN ('user', 'assistant', 'system', 'tool')),
    content         text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT messages_conversation_fk FOREIGN KEY (hotel_id, conversation_id)
        REFERENCES conversations (hotel_id, id) ON DELETE CASCADE
);
CREATE INDEX messages_conversation ON messages (conversation_id, created_at);

CREATE TABLE tool_calls (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id        uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    conversation_id uuid NOT NULL,
    tool            text NOT NULL,
    args_json       jsonb NOT NULL DEFAULT '{}'::jsonb,
    result_json     jsonb NOT NULL DEFAULT '{}'::jsonb,
    ok              boolean NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT tool_calls_conversation_fk FOREIGN KEY (hotel_id, conversation_id)
        REFERENCES conversations (hotel_id, id) ON DELETE CASCADE
);
CREATE INDEX tool_calls_conversation ON tool_calls (conversation_id, created_at);

CREATE TABLE alerts (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id        uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    conversation_id uuid,
    reason          text NOT NULL,
    summary         text NOT NULL DEFAULT '',
    status          text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'taken', 'resolved')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT alerts_conversation_fk FOREIGN KEY (hotel_id, conversation_id)
        REFERENCES conversations (hotel_id, id) ON DELETE SET NULL (conversation_id)
);
CREATE INDEX alerts_hotel_status ON alerts (hotel_id, status);

CREATE TABLE audit_log (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id    uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    actor       text NOT NULL CHECK (actor IN ('agent', 'manager', 'system')),
    action      text NOT NULL,
    entity      text NOT NULL,
    entity_id   uuid,
    detail_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_log_hotel_created ON audit_log (hotel_id, created_at);
"""

APP_ROLE_SQL = f"""
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
        CREATE ROLE {APP_ROLE} NOLOGIN;
    END IF;
END
$$;
-- SEC-04: never superuser, never BYPASSRLS. LOGIN/password are set by migrations/env.py.
{ensure_safe_role_sql(APP_ROLE)}
GRANT USAGE ON SCHEMA public TO {APP_ROLE};
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
"""


def _rls_sql() -> str:
    parts = [
        "ALTER TABLE hotels ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE hotels FORCE ROW LEVEL SECURITY;",
        f"CREATE POLICY tenant_isolation ON hotels "
        f"USING (id = {TENANT}) WITH CHECK (id = {TENANT});",
    ]
    for table in TENANT_TABLES:
        parts += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;",
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (hotel_id = {TENANT}) WITH CHECK (hotel_id = {TENANT});",
        ]
    for table, privileges in GRANTS.items():
        parts.append(f"GRANT {privileges} ON {table} TO {APP_ROLE};")
    return "\n".join(parts)


def upgrade() -> None:
    op.execute(SCHEMA_SQL)
    op.execute(APP_ROLE_SQL)
    op.execute(_rls_sql())


def downgrade() -> None:
    for table in reversed(["hotels", *TENANT_TABLES]):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE;")
    op.execute(f"REVOKE ALL ON SCHEMA public FROM {APP_ROLE};")
    # The role itself is kept: it may own sessions or be shared by other databases.
