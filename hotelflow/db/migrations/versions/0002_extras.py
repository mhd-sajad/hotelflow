"""Bookable extras: ``extras`` and ``booking_extras`` with RLS (SPEC §6, BR-70..BR-73, SEC-03/04).

Revision ID: 0002_extras
Revises: 0001_p1_schema
Create Date: 2026-12-14

Same pattern as 0001: plain SQL, ``hotel_id`` on every row, composite foreign keys
``(hotel_id, x_id)`` so a booking can never carry another hotel's extra, forced RLS with the
fail-closed tenant expression, least-privilege grants for the app role.

``booking_extras`` stores the price **as quoted** (BR-73): ``unit_price`` is the extra's price at
quote time and ``quantity`` is the number of billed units (count, or count x nights, or guests x
nights; see ``booking_rules.extra_units``), so ``total_price = unit_price x quantity`` is
checked by the database and later price changes never alter a stored booking.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_extras"
down_revision: str | None = "0001_p1_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "hotelflow_app"
TENANT = "NULLIF(current_setting('app.hotel_id', true), '')::uuid"

# Extras are switched off (`active = false`), never deleted: old bookings point at them (BR-70).
# Booking extras are replaced when a guest changes them (BR-72), so the app may delete those.
GRANTS = {
    "extras": "SELECT, INSERT, UPDATE",
    "booking_extras": "SELECT, INSERT, UPDATE, DELETE",
}

SCHEMA_SQL = """
CREATE TABLE extras (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id    uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    key         text NOT NULL CHECK (key ~ '^[a-z0-9]+(_[a-z0-9]+)*$'),
    name        text NOT NULL CHECK (length(btrim(name)) > 0),
    description text NOT NULL DEFAULT '',
    price       numeric(10, 2) NOT NULL CHECK (price >= 0),
    unit        text NOT NULL CHECK (unit IN ('per_stay', 'per_night', 'per_guest_per_night')),
    active      boolean NOT NULL DEFAULT true,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT extras_hotel_id_id UNIQUE (hotel_id, id),
    CONSTRAINT extras_hotel_key UNIQUE (hotel_id, key)
);
CREATE UNIQUE INDEX extras_hotel_name_lower ON extras (hotel_id, lower(name));

CREATE TABLE booking_extras (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id    uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    booking_id  uuid NOT NULL,
    extra_id    uuid NOT NULL,
    quantity    integer NOT NULL CHECK (quantity >= 1),
    unit_price  numeric(10, 2) NOT NULL CHECK (unit_price >= 0),
    total_price numeric(10, 2) NOT NULL,
    CONSTRAINT booking_extras_booking_extra UNIQUE (booking_id, extra_id),
    CONSTRAINT booking_extras_total CHECK (total_price = unit_price * quantity),
    CONSTRAINT booking_extras_booking_fk FOREIGN KEY (hotel_id, booking_id)
        REFERENCES bookings (hotel_id, id) ON DELETE CASCADE,
    CONSTRAINT booking_extras_extra_fk FOREIGN KEY (hotel_id, extra_id)
        REFERENCES extras (hotel_id, id)
);
CREATE INDEX booking_extras_hotel_booking ON booking_extras (hotel_id, booking_id);
"""


def _rls_sql() -> str:
    parts = []
    for table, privileges in GRANTS.items():
        parts += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;",
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (hotel_id = {TENANT}) WITH CHECK (hotel_id = {TENANT});",
            f"GRANT {privileges} ON {table} TO {APP_ROLE};",
        ]
    return "\n".join(parts)


def upgrade() -> None:
    op.execute(SCHEMA_SQL)
    op.execute(_rls_sql())


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS booking_extras;")
    op.execute("DROP TABLE IF EXISTS extras;")
