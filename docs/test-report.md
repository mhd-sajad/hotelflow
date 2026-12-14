# Test report

Which P1 acceptance checks are green, and where each is proved (CLAUDE.md §6). Updated at the end
of each build day.

| ID | Status | Proof | Notes |
|---|---|---|---|
| AC-01 | not started | `evals/` agent suite | Day 3 |
| AC-02 | **green (backend)** | `tests/concurrency/test_ac02_parallel_bookings.py` | 50 parallel chat bookings → 1 booking; 50 raw inserts bypassing the engine → 1 row; 50 guests on a 3-room type → 3 bookings, one per room |
| AC-03 | engine only | `tests/unit/test_booking_engine.py` (BR-30..BR-32) | The AC itself is proved by the agent eval (Day 3) |
| AC-04 | **backend: baseline run** | `evals/run_ragas.py` (Ragas, CI `evals` job); `tests/integration/test_concierge.py` (graph, mocked LLM) | Local baseline on gpt-oss-120b: faithfulness 0.958, context recall 1.0; both uncovered questions say so and offer the manager. DeepEval agent suite and the AC-11 gate come on Day 3/5 |
| AC-05 | **SQL part green** | `tests/security/test_ac05_rls.py` | Prompt and API parts arrive with the agents (Day 3) and API (Day 4) |
| AC-06 … AC-11 | not started | | |
| AC-12 | **backend green** | `tests/integration/test_ac12_coverage.py` (`-m llm` in CI `evals` job: real judge; default job: pipeline with mocked judge) | Real judge flags Lakeview exactly pets, airport_transfer, quiet_hours and Sunrise none; after manager answers, the FAQ is ingested, the check clears and the concierge answers "Can I bring my cat?" from "Manager FAQ: Pets". Portal "Missing info" box is Day 4 |
| AC-13 | not started | | |
| AC-16 | **engine green** | `tests/unit/test_extras.py` | Quote and booking list each extra with quantity and price; stored `price_total` = room + `booking_extras` (checked row by row; the DB also checks `total_price = unit_price × quantity`). Read-back/confirmation text comes with the reservation workflow (Day 4, agent part) |
| AC-18 | **contracts green** | `tests/unit/test_contracts.py` | 16 tools: the §5.9 table and the error-code list are parsed from SPEC.md and compared with `tools/contracts.py`; built tools checked by signature and through `contracts.invoke`. Workflow part (expected path per agent case) is Day 4 |

## Day 1 (10 Dec 2026)

- `tests/unit`: 55 tests (pure rules + engine against Postgres as the app role).
- `tests/concurrency`: 3 tests (AC-02).
- `tests/security`: 20 tests (AC-05 SQL part, SEC-01, SEC-02 for booking args, SEC-04).
- CI runs migrate → downgrade/upgrade → seed ×2 → unit → concurrency → security on
  `pgvector/pgvector:0.8.2-pg16`.

## Day 2 (12 Dec 2026)

- New: LLM gateway, Langfuse tracing, RAG (pypdf → heading chunks → e5 → pgvector), coverage check +
  manager FAQ, concierge agent graph, prompts (`concierge` v1, `coverage_judge` v1), Ragas baseline.
- `tests/unit`: + chunking (11), gateway/tracing (13), retrieval (8).
- `tests/security`: + RAG isolation and tool-schema checks (10).
- `tests/integration`: AC-12 pipeline (6, mocked judge), concierge graph (7, mocked LLM).
- `-m llm` (real Groq + e5, CI `evals` job): AC-12 real judge ×2, FAQ → concierge (3). Passed
  locally on `openai/gpt-oss-120b`.
- Ragas baseline (local run, 10 questions): faithfulness 0.958, context precision 1.0, context
  recall 1.0, answer relevancy 0.930, section cited 100%, uncovered handled 100%.
- Not yet shown: traces in the local Langfuse (needs `docker compose up` on the owner's machine)
  and the Ragas run in the local MLflow server (CI logs to an SQLite store uploaded as an artifact).

## Day 3, part B (14 Dec 2026): extras and tool contracts

- New: migration `0002_extras` (`extras`, `booking_extras`, RLS, grants), extras pricing in the
  booking engine (BR-70..BR-73), `get_extras`, `quote_booking`, demo extras in the seed,
  `hotelflow/tools/contracts.py` (models, registry, `invoke`), notebook `04_extras_contracts`.
- `tests/unit`: + extras engine (32), contracts (112). Booking-engine and concurrency tests
  updated for the §5.9 field names (`check_in`, `check_out`, `new_check_in`, `new_check_out`).
- `tests/security`: AC-05 table sweep now covers `extras` and `booking_extras` (+2 tests: composite
  FK blocks another hotel's extra, app role can't delete extras); engine-level extras isolation (3).
- Totals: unit 244, security 39, concurrency 3, integration 13; notebook smoke runs 01, 02, 04.
