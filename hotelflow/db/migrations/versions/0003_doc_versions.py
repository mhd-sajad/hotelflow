"""Document versions and chunk metadata (SPEC §6, §7.1, §7.2, AC-17).

Revision ID: 0003_doc_versions
Revises: 0001_p1_schema (re-pointed to 0002_extras once the Day 3B extras migration is on main)
Create Date: 2026-12-14

* ``documents`` gains ``content_hash``, ``error`` and ``page_count``; ``status`` gains
  ``superseded``. Old versions are kept as ``superseded`` instead of being deleted (replaces
  PR 4's delete-on-re-upload rule, SPEC §17.2).
* The same file can't be live twice: ``content_hash`` is unique per hotel among rows that are
  ``processing`` or ``ready`` (a failed or superseded copy doesn't block a new upload).
* ``doc_chunks`` gains the §7.2 metadata: ``document_version``, ``section_number``, ``page``,
  ``topic_tags`` (GIN index) and ``language``.

No new table, so the RLS policies and grants of 0001 already cover every column here.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_doc_versions"
down_revision: str | None = "0001_p1_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_SQL = """
ALTER TABLE documents
    ADD COLUMN content_hash text CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    ADD COLUMN error        text,
    ADD COLUMN page_count   integer CHECK (page_count >= 0);
ALTER TABLE documents DROP CONSTRAINT documents_status_check;
ALTER TABLE documents ADD CONSTRAINT documents_status_check
    CHECK (status IN ('uploaded', 'processing', 'ready', 'failed', 'superseded'));
-- One row per version of a document (kind + filename names the document).
ALTER TABLE documents ADD CONSTRAINT documents_version_unique
    UNIQUE (hotel_id, kind, filename, version);
-- SPEC §6: same file uploaded twice is skipped. Only live or in-flight rows count.
CREATE UNIQUE INDEX documents_hotel_hash_live ON documents (hotel_id, content_hash)
    WHERE status IN ('processing', 'ready');
CREATE INDEX documents_hotel_status ON documents (hotel_id, status);

ALTER TABLE doc_chunks
    ADD COLUMN document_version integer NOT NULL DEFAULT 1 CHECK (document_version >= 1),
    ADD COLUMN section_number   text,
    ADD COLUMN page             integer NOT NULL DEFAULT 1 CHECK (page >= 1),
    ADD COLUMN topic_tags       text[] NOT NULL DEFAULT '{}',
    ADD COLUMN language         text NOT NULL DEFAULT 'en';
-- Chunks written before this migration take their document's version.
UPDATE doc_chunks c SET document_version = d.version
    FROM documents d WHERE d.hotel_id = c.hotel_id AND d.id = c.document_id;
CREATE INDEX doc_chunks_topic_tags ON doc_chunks USING gin (topic_tags);
"""

DOWNGRADE_SQL = """
DROP INDEX IF EXISTS doc_chunks_topic_tags;
ALTER TABLE doc_chunks
    DROP COLUMN language,
    DROP COLUMN topic_tags,
    DROP COLUMN page,
    DROP COLUMN section_number,
    DROP COLUMN document_version;

DROP INDEX IF EXISTS documents_hotel_status;
DROP INDEX IF EXISTS documents_hotel_hash_live;
ALTER TABLE documents DROP CONSTRAINT documents_version_unique;
-- Superseded versions can't exist under the old rule: drop them (their chunks cascade).
DELETE FROM documents WHERE status = 'superseded';
ALTER TABLE documents DROP CONSTRAINT documents_status_check;
ALTER TABLE documents ADD CONSTRAINT documents_status_check
    CHECK (status IN ('uploaded', 'processing', 'ready', 'failed'));
ALTER TABLE documents DROP COLUMN page_count, DROP COLUMN error, DROP COLUMN content_hash;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
