# 9. Database

[Guide index](00-index.md) · Previous: [8. RAG](08-rag.md) · Next: [10. Safety and guardrails](10-safety-and-guardrails.md)

**What and why, in three sentences.** One PostgreSQL 16 database holds hotels, bookings, chats, document vectors and the paused conversations. The most important safety rules live in the database itself: hotels cannot see each other's rows, and two bookings cannot overlap in one room. So these rules hold even if the application code has a bug.

Main files: `hotelflow/db/models.py`, `hotelflow/db/session.py`, `hotelflow/db/migrations/versions/`, `hotelflow/db/seed/`, `hotelflow/tools/booking.py`.

---

## 9.1 The tables

```mermaid
erDiagram
    hotels ||--o{ users : "has staff"
    hotels ||--o{ room_types : has
    room_types ||--o{ rooms : has
    rooms ||--o{ bookings : "booked in"
    bookings ||--o{ booking_extras : has
    extras ||--o{ booking_extras : "priced in"
    conversations ||--o{ messages : has
    conversations ||--o{ tool_calls : logs
    conversations ||--o{ alerts : raises
    conversations ||--o{ bookings : "made in"
    documents ||--o{ doc_chunks : "split into"
    hotels ||--o{ coverage_checks : has
    hotels ||--o{ audit_log : has
```

| Table | One row is | Worth knowing |
|---|---|---|
| `hotels` | One hotel | Slug, time zone, check-in and checkout time, cancellation cutoff, `listed` |
| `users` | One staff login | The email is unique in the whole system. Only the password hash is stored |
| `room_types` | "Deluxe" at one hotel | Capacity, nightly price, photo |
| `rooms` | Room 101 | `ready` or `out_of_service` |
| `extras` | Breakfast, extra bed | Price unit: per stay, per night, or per guest per night |
| `bookings` | One stay in one room | Reference `HF-` + 6 digits, start and end time, status, total, idempotency key |
| `booking_extras` | An extra on a booking | Keeps the price of that day |
| `conversations` | One chat | `active` or `ended`, summary, outcome, link to the previous chat |
| `messages` | One message | `client_message_id` against duplicates |
| `tool_calls` | One tool call | The proof of what really happened |
| `alerts` | One hand-off | At most one open alert per chat and reason |
| `documents` | One PDF version | Status, version, file hash |
| `doc_chunks` | One piece of text | The text, topic tags and a vector with 384 numbers |
| `coverage_checks` | One standard question per hotel | covered, missing or answered |
| `audit_log` | One change | Who, what, when. The app can add rows but not change or delete them |
| `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` | Saved graph state | Created for LangGraph ([chapter 5](05-langgraph.md)). A fourth table, `checkpoint_migrations`, holds the library's version |

Times are stored in UTC and shown in hotel time. Money is `numeric(10,2)` and never a floating-point number, because those cannot hold values such as 0.10 exactly.

## 9.2 Migrations with Alembic

A **migration** is a script that changes the database structure step by step. **Alembic** runs them in order and remembers which ones are done.

| File | Adds |
|---|---|
| `hotelflow/db/migrations/versions/0001_p1_schema.py` | The main tables, row-level security, the app role, the no-overlap rule |
| `hotelflow/db/migrations/versions/0002_extras.py` | Extras |
| `hotelflow/db/migrations/versions/0003_doc_versions.py` | Document versions, hash, page, topics |
| `hotelflow/db/migrations/versions/0004_sessions_idempotency.py` | Idempotency keys, message IDs, LangGraph tables |
| `hotelflow/db/migrations/versions/0005_api_lookups.py` | Lookup functions and live notifications |
| `hotelflow/db/migrations/versions/0006_job_hotel_ids.py` | A function that lists hotel IDs for the summary job |

```bash
uv run alembic upgrade head     # bring the database to the newest version
```

## 9.3 Two database users

| Role | Used by | May do |
|---|---|---|
| `hotelflow` (the owner; the server admin `hfadmin` on Azure) | Migrations and seed | Create and change tables |
| `hotelflow_app` | API, agents, summary job | Read and write rows, only for the current hotel. No deleting of bookings, no changing of logs |

There is also `hotelflow_lookup`, which nobody can log in with. It owns the small functions that find a hotel by its slug or a user by email **before** a hotel is known. These functions run with that role's rights (`SECURITY DEFINER`) and return only a few columns.

## 9.4 Row-level security (RLS)

**What.** RLS is a PostgreSQL feature. A rule on the table decides which rows a user can see. A query without a filter still returns only the allowed rows.

**How.** Each transaction first says which hotel it works for. The rule compares every row with that hotel.

From `hotelflow/db/migrations/versions/0001_p1_schema.py`, lines 284 to 290:

```python
for table in TENANT_TABLES:
    parts += [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;",
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (hotel_id = {TENANT}) WITH CHECK (hotel_id = {TENANT});",
    ]
```

- `ENABLE` switches the feature on for the table.
- `FORCE` applies it even to the table's owner.
- `USING` is the rule for reading: the row's hotel must be the current hotel.
- `WITH CHECK` is the rule for writing: you cannot create a row for another hotel.
- `{TENANT}` stands for `NULLIF(current_setting('app.hotel_id', true), '')::uuid`. If no hotel is set, it is NULL. Nothing equals NULL, so **no rows** are returned. This is called **fail closed**.

All code opens the database through one helper:

From `hotelflow/db/session.py`, lines 33 to 54:

```python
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
```

- `isinstance(hotel_id, uuid.UUID)`: a plain text is refused. The value must come from the hotel resolver.
- `set_config('app.hotel_id', :h, true)`: `true` means "only for this transaction". The next request on the same connection starts clean.
- `current_user` is checked in the same query. If somebody passes the owner's connection, the helper refuses. Then RLS cannot be bypassed by accident.
- `session.begin()`: everything inside is one **transaction**. All of it is saved or none of it.
- `yield session`: the caller's code runs here.

Each query also has a normal `WHERE hotel_id = …`. Two walls are better than one.

**The checkpoint tables** have no hotel column, because LangGraph defines them. Their rule is: a row is visible only if its `thread_id` is a conversation that the current hotel can see.

## 9.5 No double booking

From `hotelflow/db/migrations/versions/0001_p1_schema.py`, lines 164 to 168:

```sql
-- BR-12: no two active bookings on one room may overlap, enforced by the database.
CONSTRAINT bookings_no_overlap EXCLUDE USING gist (
    room_id WITH =,
    tstzrange(start_at, end_at, '[)') WITH &&
) WHERE (status IN ('confirmed', 'checked_in'))
```

- `EXCLUDE` means: no two rows may match on all of these conditions.
- `room_id WITH =`: the same room, and
- `tstzrange(start_at, end_at, '[)') WITH &&`: overlapping time ranges.
- `'[)'`: the start is included and the end is not. A checkout at 11:00 and a check-in at 12:00 on the same day are fine.
- `WHERE status IN (...)`: cancelled bookings do not block a room.

This needs the extension `btree_gist`.

**Why not check in Python first?** Python does check first, to give a friendly answer. But two requests can check at the same moment, and both see a free room. Only the database can decide the winner.

When the constraint refuses a room, the code tries the next one:

From `hotelflow/tools/booking.py`, lines 579 to 594:

```python
    for _ in range(MAX_ATTEMPTS_PER_ROOM):
        try:
            with session.begin_nested():
                result = write(room)
                session.flush()
            return result
        except DBAPIError as exc:
            if _must_retry(exc):
                continue
            if _is_overlap(exc):
                break  # someone else took this room first; try the next one
            raise
raise _fail(
    "no_longer_available",
    "Sorry, that room was just booked by someone else and is no longer available.",
)
```

- `begin_nested()` creates a **savepoint**. If the insert fails, only this small part is undone, not the whole transaction.
- `_must_retry` handles deadlocks and similar short conflicts.
- `_is_overlap(exc)`: someone else took this room. `break` moves on to the next room.
- If no room is left, the guest gets the error `no_longer_available`.

A test sends 50 bookings at the same time for the last room. Exactly one wins (`tests/concurrency/test_ac02_parallel_bookings.py`).

## 9.6 Saying "yes" twice: idempotency

**Idempotent** means: doing it twice has the same result as doing it once. There are three layers.

| Layer | Protects against | How |
|---|---|---|
| `client_message_id` | The browser sends the same message again after a network problem | The stored reply is returned and the graph does not run |
| Conversation lock | Two messages at the same moment | The second waits |
| `idempotency_key` | The same pending action is executed twice | The database returns the first booking |

From `hotelflow/tools/booking.py`, lines 949 to 959:

```python
_lock_key(s, idempotency_key)
if idempotency_key is not None:
    first = s.scalars(
        select(Booking).where(
            Booking.hotel_id == ctx.hotel_id, Booking.idempotency_key == idempotency_key
        )
    ).one_or_none()
    if first is not None:
        return _summary(s, ctx, _hotel_rules(s, ctx), first)
_check_not_expired(_now(now), expires_at)
hotel, rt, free, n, lines = _plan_new(s, ctx, args, _now(now))
```

- `_lock_key` makes two writers with the same key wait for each other.
- If a booking with this key exists, return it. No second row.
- Only then check the expiry and plan the booking. The order matters: a repeated "yes" after the expiry still returns the booking that was already made.

A unique rule on `(hotel_id, idempotency_key)` is the last safety net.

## 9.7 What one booking writes

When Asha Rao says "yes" in the running example, one transaction writes:

1. A row in `bookings`: room 105, 1 January 12:00 to 3 January 11:00, total 8800.00, `pay_at_hotel`.
2. A row in `booking_extras`: Breakfast, 4 portions (2 guests × 2 nights), 1800.00.
3. A row in `audit_log`: `booking.create` by `agent`.
4. A row in `tool_calls`: `create_booking`, successful.

After the commit, a trigger sends the notification for the live room grid.

**Changing a booking** (BR-30) also happens in one transaction, and availability is checked as if the old booking were already gone. So a guest can move from Friday–Sunday to Saturday–Monday in the same room. The price is calculated again at today's prices. **Extending** (BR-31) creates a new linked booking for the extra nights.

## 9.8 Demo data

`uv run python -m hotelflow.db.seed` creates the two demo hotels. Bookings are placed relative to today: 30 days back and 45 days ahead. It is safe to run again: existing hotels are kept.

| Command | Where | What it does |
|---|---|---|
| `scripts/demo.sh reset` | **Laptop only** | Deletes test hotels, seeds again, and keeps the rooms of the demo script free |
| `uv run python -m hotelflow.db.seed.demo_data clean-demo-activity --confirm "CLEAN DEMO"` | Laptop or Azure | Deletes bookings, chats and alerts of the two demo hotels, then creates fresh seeded bookings |
| `uv run python -m hotelflow.db.seed.demo_data remove-demo-hotels --confirm "REMOVE DEMO"` | Laptop or Azure | Deletes both demo hotels |

On Azure the last two run through the GitHub workflow `demo-data.yml`.

**Useful for the demo.** The seeded pattern depends on the day on which it is created. For this guide a test database was seeded with the clock set to different days. These are the free Deluxe rooms for the weekend 1 to 3 January:

| Seeded or cleaned on | Free Deluxe rooms, Fri 1 to Sun 3 Jan |
|---|---|
| 27 Dec | 3 |
| 28 Dec | **1** |
| 29 Dec | 3 |

So clean on the morning of the 29th rather than on the 28th, and look at the room grid before you start. These counts include no bookings made by chat afterwards.

## Remember this

- RLS: the transaction says which hotel, the table's rule hides everything else, and no hotel means no rows.
- The exclusion constraint decides who gets the last room.
- Idempotency key: the second "yes" returns the first booking.
- The app user cannot delete bookings or change logs.
