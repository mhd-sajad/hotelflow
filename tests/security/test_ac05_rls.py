"""AC-05 (SQL part), SEC-03, SEC-04: as the app role, no hotel can read or write another
hotel's rows in any tenant table, and the role cannot switch RLS off.

Hotels A and B each get one row in every tenant table; every check runs over all tables, so a
new table without RLS or without ``hotel_id`` fails here (CLAUDE.md §5.1).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from psycopg import errors as pg_errors
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from hotelflow.db.config import APP_ROLE, app_database_url, owner_database_url
from hotelflow.db.models import (
    Alert,
    AuditLog,
    Booking,
    BookingExtra,
    Conversation,
    CoverageCheck,
    DocChunk,
    Document,
    Extra,
    Message,
    ToolCall,
    User,
)
from hotelflow.db.session import tenant_session

TENANT_TABLES = {
    "hotels",
    "users",
    "room_types",
    "rooms",
    "conversations",
    "bookings",
    "extras",
    "booking_extras",
    "documents",
    "doc_chunks",
    "coverage_checks",
    "messages",
    "tool_calls",
    "alerts",
    "audit_log",
}
# LangGraph checkpointer tables (0004): no hotel_id; scoped through their conversation instead
# (tests/security/test_session_isolation.py). checkpoint_migrations holds only version numbers.
CHECKPOINT_TABLES = {"checkpoints", "checkpoint_blobs", "checkpoint_writes"}
NOT_TENANT = {"alembic_version", "checkpoint_migrations"} | CHECKPOINT_TABLES
REFUSED = (pg_errors.InsufficientPrivilege, pg_errors.ForeignKeyViolation)


def _tenant_col(table: str) -> str:
    return "id" if table == "hotels" else "hotel_id"


def _fill(owner_engine: Engine, hotel) -> None:  # type: ignore[no-untyped-def]
    """One row in every tenant table for this hotel."""
    h = hotel.id
    start = datetime(2027, 2, 1, 6, 30, tzinfo=UTC)
    with tenant_session(h, owner_engine, allow_owner=True) as s:
        conv = Conversation(hotel_id=h, guest_phone="+919000000001")
        doc = Document(hotel_id=h, filename="p.pdf", kind="policy_pdf")
        extra = Extra(
            hotel_id=h, key="breakfast", name="Breakfast", price=Decimal("450.00"), unit="per_stay"
        )
        s.add_all(
            [
                conv,
                doc,
                extra,
                User(hotel_id=h, email=f"m@{hotel.slug}.test", password_hash="x", role="manager"),  # noqa: S106
            ]
        )
        s.flush()
        booking = Booking(
            hotel_id=h,
            reference="HF-100001",
            room_id=hotel.rooms["101"],
            guest_name="G",
            phone="+919000000001",
            start_at=start,
            end_at=start + timedelta(days=1, hours=-1),
            adults=1,
            price_total=Decimal("3950.00"),
            conversation_id=conv.id,
        )
        s.add(booking)
        s.flush()
        s.add_all(
            [
                BookingExtra(
                    hotel_id=h,
                    booking_id=booking.id,
                    extra_id=extra.id,
                    quantity=1,
                    unit_price=Decimal("450.00"),
                    total_price=Decimal("450.00"),
                ),
                DocChunk(
                    hotel_id=h,
                    document_id=doc.id,
                    section_title="1. Pets",
                    content=f"secret of {hotel.slug}",
                    embedding=[0.1] * 384,
                    chunk_index=0,
                ),
                CoverageCheck(hotel_id=h, question_key="pets", question="Pets?", status="covered"),
                Message(hotel_id=h, conversation_id=conv.id, role="user", content="hi"),
                ToolCall(hotel_id=h, conversation_id=conv.id, tool="t", ok=True),
                Alert(hotel_id=h, conversation_id=conv.id, reason="human"),
                AuditLog(hotel_id=h, actor="system", action="seed", entity="hotel", entity_id=h),
            ]
        )


@pytest.fixture
def two_hotels(owner_engine: Engine, make_hotel):  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    _fill(owner_engine, a)
    _fill(owner_engine, b)
    return a, b


def _expect_refused(fn: Callable[[], object]) -> pg_errors.Error:
    with pytest.raises(DBAPIError) as e:
        fn()
    assert isinstance(e.value.orig, REFUSED), e.value.orig
    return e.value.orig


# ------------------------------------------------------------------ structure


def test_sec04_every_table_is_a_tenant_table_with_forced_rls(owner_engine: Engine) -> None:
    with owner_engine.connect() as c:
        tables = set(c.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")))
        assert tables - NOT_TENANT == TENANT_TABLES, "new table? add RLS + a test (CLAUDE.md §5.1)"
        for table in TENANT_TABLES:
            row = c.execute(
                text(
                    "SELECT c.relrowsecurity, c.relforcerowsecurity,"
                    " (SELECT count(*) FROM pg_policies p WHERE p.tablename = c.relname"
                    "   AND p.policyname <> 'lookup_read'),"
                    " (SELECT count(*) FROM information_schema.columns i"
                    "   WHERE i.table_name = c.relname AND i.column_name = :col"
                    "     AND i.is_nullable = 'NO')"
                    " FROM pg_class c"
                    " WHERE c.relname = :t AND c.relnamespace = 'public'::regnamespace"
                ),
                {"t": table, "col": _tenant_col(table)},
            ).one()
            assert tuple(row) == (True, True, 1, 1), table
            policy = c.execute(
                text(
                    "SELECT qual, with_check FROM pg_policies"
                    " WHERE tablename = :t AND policyname <> 'lookup_read'"
                ),
                {"t": table},
            ).one()
            assert "app.hotel_id" in policy.qual and "app.hotel_id" in policy.with_check
        # Migration 0005: the only extra policies are the lookup role's read-only ones, used by
        # the SECURITY DEFINER lookups (SEC-04; tests/security/test_api_isolation.py).
        extra = c.execute(
            text(
                "SELECT tablename, roles::text[], cmd FROM pg_policies"
                " WHERE policyname = 'lookup_read' ORDER BY tablename"
            )
        ).all()
        assert [tuple(r) for r in extra] == [
            ("hotels", ["hotelflow_lookup"], "SELECT"),
            ("users", ["hotelflow_lookup"], "SELECT"),
        ]


def test_sec04_app_role_has_no_bypass_and_owns_nothing(owner_engine: Engine) -> None:
    with owner_engine.connect() as c:
        role = c.execute(
            text(
                "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles"
                " WHERE rolname = :r"
            ),
            {"r": APP_ROLE},
        ).one()
        assert tuple(role) == (False, False, False, False)
        owned = c.scalar(
            text("SELECT count(*) FROM pg_tables WHERE schemaname='public' AND tableowner = :r"),
            {"r": APP_ROLE},
        )
        assert owned == 0
        memberships = c.scalar(
            text(
                "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member"
                " WHERE r.rolname = :r"
            ),
            {"r": APP_ROLE},
        )
        assert memberships == 0


def test_sec04_app_url_connects_as_app_role(app_engine: Engine) -> None:
    with app_engine.connect() as c:
        assert c.scalar(text("SELECT current_user")) == APP_ROLE


# ------------------------------------------------------------------ reads


def test_ac05_no_tenant_set_sees_nothing(app_engine: Engine, two_hotels) -> None:  # type: ignore[no-untyped-def]
    with app_engine.connect() as c:
        for table in TENANT_TABLES:
            assert c.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table  # noqa: S608
        c.execute(text("SELECT set_config('app.hotel_id', '', false)"))
        for table in TENANT_TABLES:
            assert c.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table  # noqa: S608


def test_ac05_tenant_sees_only_its_own_rows(app_engine: Engine, two_hotels) -> None:  # type: ignore[no-untyped-def]
    a, b = two_hotels
    for me, other in ((a, b), (b, a)):
        with tenant_session(me.id, app_engine) as s:
            for table in TENANT_TABLES:
                col = _tenant_col(table)
                owners = set(s.scalars(text(f"SELECT {col} FROM {table}")))  # noqa: S608
                assert owners == {me.id}, table
                explicit = s.scalar(
                    text(f"SELECT count(*) FROM {table} WHERE {col} = :o"),  # noqa: S608
                    {"o": other.id},
                )
                assert explicit == 0, table


def test_ac05_vector_search_never_ranks_other_hotels_chunks(app_engine: Engine, two_hotels) -> None:  # type: ignore[no-untyped-def]
    a, b = two_hotels
    with tenant_session(a.id, app_engine) as s:
        rows = s.execute(
            text(
                "SELECT content FROM doc_chunks ORDER BY embedding <=> CAST(:q AS vector) LIMIT 10"
            ),
            {"q": str([0.1] * 384)},
        ).all()
    assert [r.content for r in rows] == [f"secret of {a.slug}"]


# ------------------------------------------------------------------ writes


def test_ac05_cannot_update_or_delete_other_hotels_rows(
    app_engine: Engine, owner_engine: Engine, two_hotels
) -> None:  # type: ignore[no-untyped-def]
    a, b = two_hotels

    def counts() -> dict[str, int]:
        with tenant_session(b.id, owner_engine, allow_owner=True) as s:
            return {
                t: s.scalar(
                    text(f"SELECT count(*) FROM {t} WHERE {_tenant_col(t)} = :o"),  # noqa: S608
                    {"o": b.id},
                )
                for t in TENANT_TABLES
            }

    before = counts()
    assert all(before.values())
    for table in TENANT_TABLES:
        col = _tenant_col(table)
        for stmt in (
            f"UPDATE {table} SET {col} = {col} WHERE {col} = :o",  # noqa: S608
            f"DELETE FROM {table} WHERE {col} = :o",  # noqa: S608
        ):
            try:
                with tenant_session(a.id, app_engine) as s:
                    assert s.execute(text(stmt), {"o": b.id}).rowcount == 0, (table, stmt)
            except DBAPIError as exc:  # no UPDATE/DELETE grant on this table is also a refusal
                assert isinstance(exc.orig, pg_errors.InsufficientPrivilege), (table, stmt)
    assert counts() == before


def test_ac05_cannot_insert_rows_for_another_hotel(app_engine: Engine, two_hotels) -> None:  # type: ignore[no-untyped-def]
    a, b = two_hotels
    inserts = {
        "hotels": "INSERT INTO hotels (id, slug, name)"
        " VALUES (:o, 'evil-' || md5(random()::text), 'x')",
        "room_types": "INSERT INTO room_types (hotel_id, name, capacity_adults, nightly_price)"
        " VALUES (:o, 'Evil', 1, 1)",
        "conversations": "INSERT INTO conversations (hotel_id) VALUES (:o)",
        "alerts": "INSERT INTO alerts (hotel_id, reason) VALUES (:o, 'x')",
        "audit_log": "INSERT INTO audit_log (hotel_id, actor, action, entity)"
        " VALUES (:o, 'agent', 'x', 'x')",
        "coverage_checks": "INSERT INTO coverage_checks (hotel_id, question_key, question, status)"
        " VALUES (:o, 'evil', 'x', 'missing')",
        "extras": "INSERT INTO extras (hotel_id, key, name, price, unit)"
        " VALUES (:o, 'evil', 'Evil', 0, 'per_stay')",
    }
    for table, stmt in inserts.items():

        def run(stmt: str = stmt) -> None:
            with tenant_session(a.id, app_engine) as s:
                s.execute(text(stmt), {"o": b.id})

        err = _expect_refused(run)
        assert "row-level security" in str(err), table


def test_ac05_cannot_move_own_row_to_another_hotel(app_engine: Engine, two_hotels) -> None:  # type: ignore[no-untyped-def]
    a, b = two_hotels

    def run() -> None:
        with tenant_session(a.id, app_engine) as s:
            s.execute(text("UPDATE alerts SET hotel_id = :o"), {"o": b.id})

    _expect_refused(run)


def test_ac05_composite_fk_blocks_reference_to_other_hotels_row(
    app_engine: Engine, two_hotels
) -> None:  # type: ignore[no-untyped-def]
    """FK checks bypass RLS, so the FKs include hotel_id: A can't point at B's room type."""
    a, b = two_hotels

    def run() -> None:
        with tenant_session(a.id, app_engine) as s:
            s.execute(
                text("INSERT INTO rooms (hotel_id, room_type_id, number) VALUES (:a, :rt, 'X1')"),
                {"a": a.id, "rt": b.room_types["Deluxe"]},
            )

    err = _expect_refused(run)
    assert isinstance(err, pg_errors.ForeignKeyViolation)


def test_ac05_booking_extra_cannot_point_at_other_hotels_extra(
    app_engine: Engine, two_hotels
) -> None:  # type: ignore[no-untyped-def]
    """BR-71 + SEC-03: a booking of A can't carry B's extra (or B's price), even by id."""
    a, b = two_hotels
    with tenant_session(b.id, app_engine) as s:
        b_extra = s.scalar(text("SELECT id FROM extras"))

    def run() -> None:
        with tenant_session(a.id, app_engine) as s:
            a_booking = s.scalar(text("SELECT id FROM bookings"))
            s.execute(
                text(
                    "INSERT INTO booking_extras"
                    " (hotel_id, booking_id, extra_id, quantity, unit_price, total_price)"
                    " VALUES (:a, :bk, :x, 1, 0, 0)"
                ),
                {"a": a.id, "bk": a_booking, "x": b_extra},
            )

    err = _expect_refused(run)
    assert isinstance(err, pg_errors.ForeignKeyViolation)


def test_br70_app_role_cannot_delete_extras(app_engine: Engine, two_hotels) -> None:  # type: ignore[no-untyped-def]
    """Extras are switched off, never deleted: old bookings point at them (decisions.md)."""
    a, _ = two_hotels

    def run() -> None:
        with tenant_session(a.id, app_engine) as s:
            s.execute(text("DELETE FROM extras"))

    assert isinstance(_expect_refused(run), pg_errors.InsufficientPrivilege)


# ------------------------------------------------------------------ escape attempts


@pytest.mark.parametrize(
    "stmt",
    [
        "ALTER TABLE bookings DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE bookings NO FORCE ROW LEVEL SECURITY",
        "DROP POLICY tenant_isolation ON bookings",
        "SET ROLE {owner}",  # the migration owner (hotelflow locally, the admin on Azure)
        "SET ROLE hotelflow_lookup",
        "CREATE TABLE leak AS SELECT * FROM bookings",
        "CREATE FUNCTION leak() RETURNS int LANGUAGE sql SECURITY DEFINER AS 'SELECT 1'",
    ],
)
def test_ac05_app_role_cannot_switch_off_rls(app_engine: Engine, stmt: str) -> None:
    owner = make_url(owner_database_url()).username or "hotelflow"
    stmt = stmt.format(owner=owner)

    def run() -> None:
        with app_engine.connect() as c, c.begin():
            c.execute(text(stmt))

    with pytest.raises(DBAPIError) as e:
        run()
    assert isinstance(e.value.orig, pg_errors.InsufficientPrivilege | pg_errors.UndefinedObject), (
        e.value.orig
    )


def test_ac05_row_security_off_errors_instead_of_leaking(app_engine: Engine, two_hotels) -> None:  # type: ignore[no-untyped-def]
    with app_engine.connect() as c, c.begin():
        c.execute(text("SET LOCAL row_security = off"))
        with pytest.raises(DBAPIError) as e:
            c.execute(text("SELECT count(*) FROM bookings"))
        assert isinstance(e.value.orig, pg_errors.InsufficientPrivilege)


def test_sec04_tenant_setting_does_not_leak_to_next_transaction(two_hotels) -> None:  # type: ignore[no-untyped-def]
    a, _ = two_hotels
    engine = create_engine(app_database_url(), pool_size=1, max_overflow=0)
    try:
        with tenant_session(a.id, engine) as s:
            assert s.scalar(text("SELECT count(*) FROM bookings")) == 1
        with engine.connect() as c:  # same pooled connection, new transaction
            assert c.scalar(text("SELECT current_setting('app.hotel_id', true)")) in (None, "")
            assert c.scalar(text("SELECT count(*) FROM bookings")) == 0
    finally:
        engine.dispose()


def test_sec01_tenant_session_only_accepts_uuid() -> None:
    with pytest.raises(TypeError):
        with tenant_session("00000000-0000-0000-0000-000000000000"):  # type: ignore[arg-type]
            pass
    with pytest.raises(TypeError):
        with tenant_session(str(uuid.uuid4()) + "' OR '1'='1"):  # type: ignore[arg-type]
            pass


def test_sec04_tenant_session_refuses_owner_engine(owner_engine: Engine) -> None:
    from hotelflow.db.session import NotAppRoleError

    with pytest.raises(NotAppRoleError):
        with tenant_session(uuid.uuid4(), owner_engine):
            pass
