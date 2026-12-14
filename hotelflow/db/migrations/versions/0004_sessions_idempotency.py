"""Sessions, idempotency and the LangGraph checkpointer (SPEC §5.7, §5.8, §6, Day 4).

Revision ID: 0004_sessions_idempotency
Revises: 0003_doc_versions
Create Date: 2026-12-14

* ``bookings.idempotency_key`` (uuid), unique per hotel: a repeated create with the same key
  returns the first booking (§5.8).
* ``messages.client_message_id``, unique per conversation: the same chat message twice is
  processed once (§5.8, AC-15).
* ``conversations`` gains ``status`` (active, ended), ``last_message_at`` and
  ``previous_conversation_id`` (a message to an ended conversation starts a linked one, §5.7).
* ``audit_log``: unique ``(hotel_id, detail_json->>'idempotency_key')``, so a change, extension
  or cancel recorded under a key can't be recorded twice; a repeat returns the stored result.
* ``alerts``: at most one **open** alert per conversation and reason (``create_alert``, §5.9).
* The LangGraph Postgres checkpointer tables (``langgraph-checkpoint-postgres`` 3.3.0 schema),
  created here by the owner role because the app role can't create tables. They carry no
  ``hotel_id``: ``thread_id`` is the conversation id, so their RLS policy lets a row through
  only when its conversation is visible, i.e. belongs to the hotel in ``app.hotel_id``
  (conversations is itself under RLS). Fail closed: no tenant set, no rows.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_sessions_idempotency"
down_revision: str | None = "0003_doc_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "hotelflow_app"

# Library schema version this migration creates (len(langgraph.checkpoint.postgres.base
# .MIGRATIONS)); tests/unit/test_session.py fails if a library upgrade adds a migration.
CHECKPOINT_SCHEMA_VERSIONS = 10
CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")

UPGRADE_SQL = """
ALTER TABLE bookings ADD COLUMN idempotency_key uuid;
ALTER TABLE bookings ADD CONSTRAINT bookings_hotel_idempotency_key
    UNIQUE (hotel_id, idempotency_key);

ALTER TABLE messages ADD COLUMN client_message_id text
    CHECK (client_message_id IS NULL OR length(client_message_id) BETWEEN 1 AND 120);
ALTER TABLE messages ADD CONSTRAINT messages_conversation_client_id
    UNIQUE (conversation_id, client_message_id);

ALTER TABLE conversations
    ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'ended')),
    ADD COLUMN last_message_at timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN previous_conversation_id uuid,
    ADD CONSTRAINT conversations_previous_fk FOREIGN KEY (hotel_id, previous_conversation_id)
        REFERENCES conversations (hotel_id, id) ON DELETE SET NULL (previous_conversation_id),
    ADD CONSTRAINT conversations_not_own_previous CHECK (previous_conversation_id <> id),
    ADD CONSTRAINT conversations_ended_has_time CHECK (status = 'active' OR ended_at IS NOT NULL);
UPDATE conversations SET status = 'ended' WHERE ended_at IS NOT NULL;
UPDATE conversations SET last_message_at = started_at;
CREATE INDEX conversations_hotel_status ON conversations (hotel_id, status, last_message_at);

CREATE UNIQUE INDEX audit_log_hotel_idempotency_key
    ON audit_log (hotel_id, (detail_json ->> 'idempotency_key'))
    WHERE detail_json ? 'idempotency_key';

CREATE UNIQUE INDEX alerts_one_open_per_reason
    ON alerts (hotel_id, conversation_id, reason)
    WHERE status = 'open' AND conversation_id IS NOT NULL;

-- langgraph-checkpoint-postgres 3.3.0 schema (its MIGRATIONS list, indexes not CONCURRENTLY
-- because Alembic runs in a transaction and the tables are new).
CREATE TABLE checkpoint_migrations (v integer PRIMARY KEY);
CREATE TABLE checkpoints (
    thread_id            text NOT NULL,
    checkpoint_ns        text NOT NULL DEFAULT '',
    checkpoint_id        text NOT NULL,
    parent_checkpoint_id text,
    type                 text,
    checkpoint           jsonb NOT NULL,
    metadata             jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE TABLE checkpoint_blobs (
    thread_id     text NOT NULL,
    checkpoint_ns text NOT NULL DEFAULT '',
    channel       text NOT NULL,
    version       text NOT NULL,
    type          text NOT NULL,
    blob          bytea,
    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
);
CREATE TABLE checkpoint_writes (
    thread_id     text NOT NULL,
    checkpoint_ns text NOT NULL DEFAULT '',
    checkpoint_id text NOT NULL,
    task_id       text NOT NULL,
    idx           integer NOT NULL,
    channel       text NOT NULL,
    type          text,
    blob          bytea NOT NULL,
    task_path     text NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
CREATE INDEX checkpoints_thread_id_idx ON checkpoints (thread_id);
CREATE INDEX checkpoint_blobs_thread_id_idx ON checkpoint_blobs (thread_id);
CREATE INDEX checkpoint_writes_thread_id_idx ON checkpoint_writes (thread_id);
"""

# A checkpoint row is visible only when its thread is a conversation of the current hotel.
THREAD_VISIBLE = (
    "EXISTS (SELECT 1 FROM conversations c "
    "WHERE c.id = NULLIF(thread_id, '')::uuid)"  # conversations is under RLS itself
)


def _checkpoint_rls_sql() -> str:
    versions = ", ".join(f"({v})" for v in range(CHECKPOINT_SCHEMA_VERSIONS))
    parts = [
        f"INSERT INTO checkpoint_migrations (v) VALUES {versions};",
        f"GRANT SELECT ON checkpoint_migrations TO {APP_ROLE};",
    ]
    for table in CHECKPOINT_TABLES:
        parts += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;",
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING ({THREAD_VISIBLE}) WITH CHECK ({THREAD_VISIBLE});",
            # The saver upserts (INSERT ... ON CONFLICT DO UPDATE); DELETE for delete_thread.
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE};",
        ]
    return "\n".join(parts)


DOWNGRADE_SQL = """
DROP TABLE IF EXISTS checkpoint_writes, checkpoint_blobs, checkpoints, checkpoint_migrations;
DROP INDEX IF EXISTS alerts_one_open_per_reason;
DROP INDEX IF EXISTS audit_log_hotel_idempotency_key;
DROP INDEX IF EXISTS conversations_hotel_status;
ALTER TABLE conversations
    DROP CONSTRAINT conversations_ended_has_time,
    DROP CONSTRAINT conversations_not_own_previous,
    DROP CONSTRAINT conversations_previous_fk,
    DROP COLUMN previous_conversation_id,
    DROP COLUMN last_message_at,
    DROP COLUMN status;
ALTER TABLE messages DROP CONSTRAINT messages_conversation_client_id;
ALTER TABLE messages DROP COLUMN client_message_id;
ALTER TABLE bookings DROP CONSTRAINT bookings_hotel_idempotency_key;
ALTER TABLE bookings DROP COLUMN idempotency_key;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)
    op.execute(_checkpoint_rls_sql())


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
