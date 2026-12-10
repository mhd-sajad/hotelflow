# Test report

Which P1 acceptance checks are green, and where each is proved (CLAUDE.md §6). Updated at the end
of each build day.

| ID | Status | Proof | Notes |
|---|---|---|---|
| AC-01 | not started | `evals/` agent suite | Day 3 |
| AC-02 | **green (backend)** | `tests/concurrency/test_ac02_parallel_bookings.py` | 50 parallel chat bookings → 1 booking; 50 raw inserts bypassing the engine → 1 row; 50 guests on a 3-room type → 3 bookings, one per room |
| AC-03 | engine only | `tests/unit/test_booking_engine.py` (BR-30..BR-32) | The AC itself is proved by the agent eval (Day 3) |
| AC-04 | not started | | Day 2 |
| AC-05 | **SQL part green** | `tests/security/test_ac05_rls.py` | Prompt and API parts arrive with the agents (Day 3) and API (Day 4) |
| AC-06 … AC-13 | not started | | |

## Day 1 (10 Dec 2026)

- `tests/unit`: 53 tests (pure rules + engine against Postgres as the app role).
- `tests/concurrency`: 3 tests (AC-02).
- `tests/security`: 20 tests (AC-05 SQL part, SEC-01, SEC-02 for booking args, SEC-04).
- CI runs migrate → downgrade/upgrade → seed ×2 → unit → concurrency → security on
  `pgvector/pgvector:0.8.2-pg16`.
