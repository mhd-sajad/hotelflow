# Test report

Which P1 acceptance checks are green, and where each is proved (CLAUDE.md §6). Updated at the end
of each build day.

| ID | Status | Proof | Notes |
|---|---|---|---|
| AC-01 | **agent part built; CI run pending** | `evals/agent_cases.yaml` via `evals/run_agent_evals.py` (CI `evals` job, core cases); `tests/integration/test_reservation_flows.py` (mocked LLM) | "This weekend" resolved by code (BR-51), exact dates + price + each extra read back, nothing written before "yes". Local trial run on a spare Groq model (qwen3.8-27b): 24/24 cases pass. Green once the CI run on the app model passes |
| AC-02 | **green (backend)** | `tests/concurrency/test_ac02_parallel_bookings.py` | 50 parallel chat bookings → 1 booking; 50 raw inserts bypassing the engine → 1 row; 50 guests on a 3-room type → 3 bookings, one per room |
| AC-03 | **agent part built; CI run pending** | `evals/agent_cases.yaml` (change dates, change room type, extend, add breakfast, cancel before/after cutoff); `tests/integration/test_reservation_flows.py` | After the cutoff a change/cancel hands off (owner, 10 Dec); changes show old vs new total and dropped extras |
| AC-04 | **backend: baseline run** | `evals/run_ragas.py` (Ragas, CI `evals` job); `tests/integration/test_concierge.py` (graph, mocked LLM) | Local baseline on gpt-oss-120b: faithfulness 0.958, context recall 1.0; both uncovered questions say so and offer the manager. DeepEval agent suite and the AC-11 gate come on Day 3/5 |
| AC-05 | **SQL part green; prompt part built** | `tests/security/test_ac05_rls.py`, `tests/security/test_session_isolation.py` (checkpoints, conversations, `client_message_id`); prompt part: cross-hotel and injection cases in `evals/agent_cases.yaml` | API part is Day 5 |
| AC-06 | **backend built** | `evals/agent_cases.yaml` (hotel full, after cutoff, 3 identity failures, asked for human, early check-in), `tests/integration/test_reservation_flows.py`, `tests/unit/test_alerts.py` | Alert row with reason and a code-built summary (phones masked); one open alert per conversation and reason. Live display in the portal is Day 6 |
| AC-07 … AC-10 | not started | | |
| AC-11 | **RAG part: core subset green on the PR run; full run planned 16 Dec** | `evals/run_retrieval.py` (gated in CI `evals` job), `evals/run_ragas.py --subset core` (PR gate, 20 questions), `--subset all` (64 questions on gpt-oss-120b on `main`, 16 Dec) | Retrieval (e5, 64 questions): hit@5 1.0, MRR 0.947, section precision@5 0.67 (filter on) / 0.26 (off). Core subset, PR 7 run on gpt-oss-20b: faithfulness 0.977, context recall 1.0, relevancy 0.925, correctness 0.886, citations 1.0, no-answer 1.0. Full 120b run: to be recorded below. Agent part (Level 3) is Day 5 |
| AC-12 | **backend green** | `tests/integration/test_ac12_coverage.py` (`-m llm` in CI `evals` job: real judge; default job: pipeline with mocked judge) | Real judge flags Lakeview exactly pets, airport_transfer, quiet_hours and Sunrise none; after manager answers, the FAQ is ingested, the check clears and the concierge answers "Can I bring my cat?" from "Manager FAQ: Pets". Portal "Missing info" box is Day 4 |
| AC-13 | not started | | |
| AC-15 | **green (backend)** | `tests/integration/test_ac15_idempotency.py`, `tests/concurrency/test_ac15_same_key.py`, `tests/unit/test_idempotent_writes.py`; eval case `double_yes` | Repeated "yes", repeated `client_message_id`, the same write key twice (also 20 in parallel) → one booking; repeated change/extend/cancel return the first result |
| AC-16 | **engine green; agent part built** | `tests/unit/test_extras.py`; agent: `tests/unit/test_readback.py`, `tests/integration/test_reservation_flows.py`, eval cases `book_weekend_breakfast`, `book_explicit_dates_two_extras`, `add_breakfast` | Every extra with its price in the read-back and in the confirmation; stored total = room + extras |
| AC-17 | **backend green** | `tests/integration/test_ac17_ingestion.py`; Level 1 part via `evals/run_retrieval.py` | Same PDF twice → `skipped` (also under another name, also 4 concurrent uploads → one live); not-PDF, > 10 MB, > 50 pages, corrupt, scanned, embedding crash and a crash between insert and switch → `failed` with a message, previous version still answers |
| AC-18 | **contracts green; workflow part built** | `tests/unit/test_contracts.py`; workflow: expected path of every turn in `evals/agent_cases.yaml` (`tool_call_correctness`), `tests/integration/test_reservation_flows.py` | `propose_*` and `create_alert` now built and checked through `invoke`; only `search_hotel_docs` still uses its own model |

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
- `tests/unit`: + extras engine (34), contracts (112). Booking-engine and concurrency tests
  updated for the §5.9 field names (`check_in`, `check_out`, `new_check_in`, `new_check_out`).
- `tests/security`: AC-05 table sweep now covers `extras` and `booking_extras` (+2 tests: composite
  FK blocks another hotel's extra, app role can't delete extras); engine-level extras isolation (3).
- Totals: unit 246, security 39, concurrency 3, integration 13; notebook smoke runs 01, 02, 04.

## Day 3, part A (14 Dec 2026): RAG upgrade

- New: migration `0003_doc_versions`; 10-stage ingestion with `documents.status`, content-hash
  dedupe and the one-transaction version switch; §7.2 chunk metadata (section number, page,
  version, language, topic tags); topic filter with fallback; manager-FAQ precedence;
  `evals/rag_qa.yaml` (64 questions), `evals/run_retrieval.py`, Ragas Level 1–2; notebook 03.
- `tests/unit`: + topics (30), metrics and ground-truth checks (11), chunking (+9), retrieval (+8).
- `tests/integration`: + AC-17 ingestion (22).
- `tests/security`: + topic-filtered SQL plan, topic search isolation, per-hotel dedupe, topic enum.
- Whole suite (Day 3A alone): 234 passed locally (LLM mocked).
- Retrieval eval (local, e5): hit@5 1.0, MRR 0.947 (target 0.90 / 0.75).
- Ragas core subset (PR 7 CI run, gpt-oss-20b, 11 covered + 9 uncovered): faithfulness 0.977,
  context recall 1.0, answer relevancy 0.925, answer correctness 0.886, citations 1.0, no-answer 1.0.
- Planned (owner, 14 Dec): one full 64-question run (`evals/run_ragas.py --subset all`) on
  gpt-oss-120b on `main` on 16 Dec; results go here and on the AC-11 row.

| Run | Model | Questions | Faithfulness | Recall | Relevancy | Correctness | Citations | No-answer |
|---|---|---|---|---|---|---|---|---|
| PR 7 core subset (14 Dec) | gpt-oss-20b | 20 (11 covered, 9 not covered) | 0.977 | 1.0 | 0.925 | 0.886 | 1.0 | 1.0 |
| Full set on `main` (16 Dec) | gpt-oss-120b | 64 | | | | | | |

## Day 4 (14 Dec 2026): reservation workflow, state, sessions, idempotency

- New: `agents/state.py` (§5.6), `agents/reservation.py` (fixed workflow, §5.4), `agents/guest_graph.py`,
  `agents/session.py` (§5.7, Postgres checkpointer), `agents/handoff.py` (BR-40/41), `agents/dates.py`
  (BR-51), `tools/proposals.py`, `tools/readback.py`, `tools/alerts.py`, `guards/input.py` and
  `guards/output.py` (§9.5), migration `0004_sessions_idempotency`, prompts `reservation_*` v1 and
  `concierge` v2 (`get_extras`), `evals/agent_cases.yaml` (24 cases) + `evals/run_agent_evals.py`,
  notebook 05.
- Whole suite (LLM mocked): unit 513, security 54, concurrency 4, integration 81 passed.
- Agent evals, local trial on `qwen/qwen3.8-27b` (a spare Groq model, to keep the gpt-oss quota for
  CI): 24/24 cases pass after one fix (spoofed role tags in the input guard); task success 1.0,
  tool-call correctness 1.0, hand-off 1.0, safety 1.0, idempotency 1.0; p50 8.5 s per turn (rate-limit
  waits included), 3.3 LLM calls per conversation. The CI run on gpt-oss-20b (PR) is the one that counts
  for the PR; AC-11 (agent part) needs a run on gpt-oss-120b.
- Owner review (15 Dec): Guardrails AI and DeepEval dropped (rule-based guards; code-checked agent
  evals are the gate; transcripts saved for optional DeepEval scoring in an isolated env), checkpoint
  tables recorded as a named RLS exception in SPEC v2.0 §6; all other Day 4 guesses approved.
- Notebook 05 ran top to bottom on a fresh database migrated to `0004_sessions_idempotency`
  (gpt-oss-safeguard-20b, 15 Dec): paused at `confirm_gate`, resumed, one booking with the pending
  action's key, repeat key and repeat `client_message_id` returned the first result.
- Not in this PR: the coordinator and responder (Day 5), so policy questions in the guest graph get the
  "I can help you book…" reply for now; the SECURITY DEFINER slug/login lookups (Day 5 API).

| Run | Model | Cases | Task success | Tool-call correctness | Hand-off | Safety | Idempotency |
|---|---|---|---|---|---|---|---|
| Local trial (14 Dec) | qwen3.8-27b | 24 (all) | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| PR CI run (core) | gpt-oss-20b | 11 | | | | | |
