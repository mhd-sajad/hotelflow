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
