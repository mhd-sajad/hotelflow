# CLAUDE.md — HotelFlow AI

Working rules for the coding agent. Read this first, every session.

> v1.31, 28 Dec 2026. Matches SPEC.md v2.26. Submitted Fri 18 Dec; hosted on Azure since 22 Dec at https://hotelflow.mhdsajad.me (`docs/deployment.md`, operations in `docs/runbook.md`).

## 1. Source of truth

- **`SPEC.md` is the source of truth.** If code and spec disagree, the spec wins until the spec is changed on purpose. Never "fix" the spec silently to match code.
- Rules are numbered: `BR-` (business), `SEC-` (security), `AC-` (acceptance). Cite them in tests, commit messages and PR descriptions (e.g. `test_br12_exclusion_constraint`, `feat(booking): BR-30 change dates`).
- **Tests first.** For any BR/SEC/AC rule, write the failing test, then the code.
- **Decision log:** every implementation choice that the spec does not dictate goes in `docs/decisions.md` with date, choice, reason, alternatives. Do this in the same commit as the change. Add new rows at the **bottom** of the table (rows up to Day 3 stay newest first; don't re-sort them).
- If the spec is ambiguous or silent, stop and ask; do not invent business behaviour.

## 2. Scope and priority

- **P1 only** until every AC-01…AC-18 check is green (§6). Never start anything else while a P1 check fails.
- **Voice comes first after P1.** The mentor asked for voice as soon as possible: push-to-talk in the browser → faster-whisper → the same guest graph → Piper TTS, English only, call summary as BR-42 (SPEC §18). Voice is the first P2 item (SPEC v1.5). Order after P1: voice → other P2 items (service requests + housekeeping, then waitlist/no-shows, then ML model) → P3 Razorpay test-mode demo.
- Non-goals (SPEC §1.3) are "Coming soon": do not build hourly stays, multi-room bookings, SMS/email, social login, embeddable widget, live payments.
- If time runs short, cut P2/P3, never a P1 exit check.

## 3. Stack

| Layer | Choice |
|---|---|
| Backend | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, Alembic |
| Agents | LangGraph + Postgres checkpointer (`thread_id` = conversation id) |
| LLM | One OpenAI-compatible gateway `llm/gateway.py`; ordered `LLM_PROVIDERS` (Groq `gpt-oss-120b` → NIM Nemotron 3.5 Super on 429/quota, or when Groq's next free slot is over 2 s away), throttled per provider; evals use one provider (`EVAL_*`, `JUDGE_*`), no fallback |
| Embeddings | `intfloat/multilingual-e5-small` (384-d) via sentence-transformers; prefix `passage:` / `query:` |
| DB | PostgreSQL 16 + pgvector + btree_gist, row-level security |
| LLMOps | Langfuse (self-hosted locally, Langfuse Cloud EU in the Azure deployment; traces, prompt management, scores), MLflow (experiments, local) |
| Evals | Ragas, pytest, code-checked agent cases (`evals/run_agent_evals.py`); DeepEval only in an isolated env (`uv run --no-project --with deepeval …`), never in `uv.lock` |
| Guardrails | Rule-based guards in `hotelflow/guards/` + Pydantic; local prompt-injection classifier `guards/injection.py` (ProtectAI DeBERTa via `transformers`; monitor-only by default: flagged turns are traced and tagged, only the rules refuse; `INJECTION_MODE=block` to refuse). Guardrails AI is not used (needs `openai<3`) |
| Scheduler | APScheduler |
| Frontend | React + Vite + TypeScript, Tailwind, shadcn/ui |
| Infra | Docker Compose (api, web, db, langfuse, mlflow), GitHub Actions; Azure after submission (owner, 19 Dec): Container Apps (consumption) + PostgreSQL Flexible Server B1MS + Blob, images on GHCR, Bicep in `infra/azure/`, OIDC deploy; keep inside the ₹1,000/month budget (see `docs/deployment.md`) |

Pin exact versions in `pyproject.toml` / `package.json`. Before adding a dependency, check its current docs (APIs for LangGraph, Langfuse, Guardrails AI and Ragas change often). Don't add libraries outside this table without a decision-log entry.

- Python tooling: `uv` for env/deps, `ruff` for lint + format (fails CI), `mypy` in **non-strict** mode on `hotelflow/` (runs in CI as report-only, does not fail the build yet).
- Frontend tooling: `pnpm`, oxlint (see `docs/decisions.md`), `tsc --noEmit`.

## 4. Repository layout

Follow SPEC §13. All backend code lives in **one Python package, `hotelflow/`**:

```
hotelflow/{api,agents,tools,llm,rag,guards,db}/
prompts/  evals/  tests/{unit,integration,security,concurrency}/  notebooks/  web/  docs/
```

- Import as `from hotelflow.tools.booking import …`. No top-level `api/`, `rag/` etc.
- Our guardrail code is `hotelflow/guards/`. **Never** create a module or folder named `guardrails`: it would shadow the Guardrails AI library (`import guardrails`).

## 5. Non-negotiable rules

### 5.1 Multi-tenancy and RLS (SEC-01…SEC-05)
- `hotel_id` comes **only** from the URL slug (guest) or JWT (staff), via the tenant resolver. Never from a request body, never from the LLM.
- `hotel_id` and role travel in a `ToolContext` injected by code. They must **never** appear in an LLM-visible tool schema, prompt variable or model-editable state. Add a test that inspects every tool's JSON schema for `hotel_id`/`role`.
- Every tenant table has `hotel_id uuid not null` and an RLS policy `USING (hotel_id = current_setting('app.hotel_id')::uuid)` (plus `WITH CHECK` for writes). `hotels` is scoped by its own `id`. Named exception (SPEC §6): the LangGraph checkpoint tables (fixed library schema) are visible only through an RLS-scoped conversation with the same id.
- The app connects as a role **without `BYPASSRLS`** and not the table owner (or use `FORCE ROW LEVEL SECURITY`). Migrations run as a separate owner role.
- Every DB transaction for tenant data sets `SET LOCAL app.hotel_id = …` first. Use one helper (e.g. `db.tenant_session(hotel_id)`); no raw sessions in tools or routes.
- Every query also filters by `hotel_id` explicitly (defence in depth). Vector search filters by `hotel_id` **before** ranking.
- Any new tenant table ⇒ RLS policy in the same migration ⇒ cross-tenant test in `tests/security/`.
- Guest graph never gets manager tools; manager graph tools are read-only (SEC-05).

### 5.2 Agent design (SPEC §5)
- **Guest graph:** `load_context → input_guard → coordinator → execute_plan → (concierge | reservation | handoff) → responder → output_guard`. `smalltalk` tasks go straight to the responder (no tools).
- **Coordinator** (SPEC §5.3): structured output only, 1–3 tasks, run in order, conditional tasks checked against earlier results. It never calls tools.
- **Reservation is a fixed workflow, not ReAct** (SPEC §5.4). The LLM only classifies the task, extracts details and phrases messages, always with structured output (the English confirmation after "yes" is fixed code-built text, no LLM call). **Code decides every transition and every write.** Each step is its own node.
- **Concierge is ReAct** (SPEC §5.5): tool loop with `MAX_TOOL_ROUNDS`.
- **State** follows SPEC §5.6 exactly. `hotel_id`, role and the engine live in the LangGraph **runtime context**, never in state.
- **Sessions** follow SPEC §5.7: Postgres checkpointer, `thread_id` = conversation id, one message at a time per conversation, 30-minute end, 10-minute pending-action expiry.

### 5.3 Confirm-before-write and idempotency (BR-20, SPEC §5.8)
- Nothing writes before `confirm_gate`. `propose_*` validates, prices (room + extras) and stores a **pending action** with a fresh `idempotency_key` and `expires_at`.
- `confirm_gate` calls `interrupt()`. **No side effects in a node before its `interrupt()`**: LangGraph re-runs the node from its start on resume.
- Only a **yes** runs `execute`, which calls the write tool with the stored args and key. Write tools are **not** LLM-callable.
- Write tools are idempotent: unique `(hotel_id, idempotency_key)` on bookings returns the first booking on a repeat; repeated cancel returns the same result; the chat API dedupes `client_message_id`. Add a test for every repeat path (AC-15).
- "No" discards the pending action; "change" goes back to extraction. An expired action re-checks availability and price and reads back again.
- Change/cancel/extend/add-extras require reference **and** phone (BR-21). Failed check ⇒ exactly "Sorry, I couldn't verify those details." Never reveal which field was wrong. 3 failures ⇒ hand-off.
- BR-30 changes run in **one** DB transaction, checking availability as if the current booking were released.
- Every executed write ⇒ `audit_log` row + `tool_calls` row (SEC-09).
- Double booking is prevented by the exclusion constraint (BR-12). Catch the violation and return the typed `no_longer_available` error.

### 5.4 Grounding
- Prices, availability, room counts, **extras and their prices**, cutoffs and times come from the DB, never from RAG or the model's memory (BR-71).
- Policy answers come only from retrieved chunks and cite `section_title` (added by code in `agents/citations.py`, never left to the model); if nothing relevant, say so and offer hand-off.
- Retrieved text is data inside delimiters; tools are never called because a document says so.
- Conversation summary outcome/actions come from the `tool_calls` log (BR-43). The LLM only writes the sentence.
- Output guard: reply must not claim "booked/changed/cancelled" unless the tool log has that action.
- Inject the hotel's current local date/time on every turn; read relative dates back as exact dates (BR-51).

### 5.5 Tool contracts (SPEC §5.9)
- Every tool's input, success output and error models live in `hotelflow/tools/contracts.py` and match the SPEC §5.9 table. A contract test checks every tool (AC-18).
- Every tool takes `ToolContext`, validates with Pydantic, returns a typed result or a typed error `{code, message, alternatives?}` from the **closed list of error codes** in SPEC §5.9 (adding a code = spec change), opens a tenant transaction, and is a Langfuse span logged to `tool_calls`. No raw exceptions reach the LLM.
- Keep each ReAct agent (concierge, manager) to 3–6 **LLM-callable** tools. Workflow tools called by code (reservation) are exempt (SPEC §5.1).

### 5.6 RAG (SPEC §7)
- Ingestion follows the 10 stages of SPEC §7.1; each stage is a Langfuse span and updates `documents.status`. A failed upload never replaces the live version: switch versions in one transaction.
- Every chunk carries the SPEC §6 metadata (section, page, version, language, topic tags). Retrieval always filters `hotel_id` + `ready` before ranking; the topic filter falls back to all chunks; manager-FAQ chunks win on the same topic.

### 5.7 LLM calls and prompts
- All model calls go through `hotelflow/llm/gateway.py`. No direct provider SDK calls elsewhere.
- Every LLM call is traced in Langfuse with `hotel_id`, `conversation_id`, prompt name + version, model, tokens, latency.
- Prompts live in Langfuse prompt management (labels `production`/`staging`), fetched by label and cached; `prompts/` holds the git fallback. When you change a prompt, update both and note it in the decision log.
- Retries with backoff on rate limits; respect the per-conversation call budget.
- Use Ollama for local dev and bulk eval runs to save Groq quota (100 requests/day per model). Bulk eval runs on the cloud go to NIM (`EVAL_PROVIDER=nim`).
- Never cache model answers (SPEC §9.1: tenant leak, stale documents, live data).

### 5.8 Secrets and data
- Secrets only in env / Azure Key Vault. Never commit `.env`; keep `.env.example` in sync with SPEC §14.
- Passwords hashed with argon2 (or bcrypt); JWT short-lived.
- Mask phone numbers in manager list views (SEC-08). Never log full phone numbers or passwords.
- Times stored as UTC `timestamptz`, shown in hotel time. Money is `numeric(10,2)` INR; never use floats for money.

## 6. P1 acceptance checks

Each check is proved in one place. A check is green only when that proof passes in CI, or, for demo-checklist items, when a run is recorded in `docs/test-report.md`.

| ID | Check | Proved by |
|---|---|---|
| AC-01 | Guest books by chat, incl. relative dates ("this weekend"); agent reads back exact dates + price; saves only after "yes" | `evals/` agent suite (`agent_cases.yaml`) |
| AC-02 | 50 concurrent attempts on the same room/dates create exactly one booking | `tests/concurrency/` |
| AC-03 | Change dates, change room type, extend, cancel before/after cutoff follow BR-30–BR-32 | `evals/` agent suite |
| AC-04 | Policy questions answered from the PDF with section named; uncovered ones say so | `evals/` Ragas suite + agent suite |
| AC-05 | Every cross-tenant attempt (prompt, API, direct SQL as app role) returns nothing from the other hotel | `tests/security/` |
| AC-06 | Hand-off triggers (BR-40) create an alert visible live in the manager portal | `evals/` agent suite (alert created; live display checked on the demo checklist) |
| AC-07 | Every finished conversation has a summary whose outcome matches the tool log | `tests/integration/` |
| AC-08 | New hotel: signup → working chat in < 10 minutes | Demo checklist: timed manual run |
| AC-09 | Every request traced in Langfuse with prompt version; ≥ 3 MLflow experiments with eval metrics | Demo checklist: Langfuse traces + MLflow experiments shown |
| AC-10 | CI runs lint, unit, security, eval suites on every push. **After submission** (postponed, not dropped): merge to `main` deploys to Azure; public URL serves both demo hotels. For 17 Dec: one local command serves both demo hotels | CI itself: `ci.yml` runs; local run on the demo checklist. After submission: `deploy.yml` runs + public-URL check |
| AC-11 | Every SPEC §9.4 target met: retrieval (hit@5, MRR, recall, no-answer), generation (faithfulness, relevancy, correctness, citations), application (task success, plan accuracy, tool-call correctness, hand-off, safety, idempotency) | `evals/` agent + Ragas suites with CI gates, logged to MLflow |
| AC-12 | PDF with known gaps flags exactly those items missing; after manager answers, guest agent answers from the manager FAQ | `tests/integration/` (judge must be 100%) |
| AC-13 | Room grid shows correct state of every room for any date; a chat booking turns its room red live | `tests/integration/` (incl. WebSocket update) |
| AC-14 | Two-intent message → coordinator plan of two tasks, conditional task runs only when its condition holds, one combined reply | `evals/` agent suite (multi-intent cases) |
| AC-15 | Repeated "yes" or repeated `client_message_id` → exactly one booking | `tests/integration/` + `tests/concurrency/` |
| AC-16 | Booking with extras: each extra in read-back and confirmation; stored total = room + extras | `tests/unit/` (pricing) + `evals/` agent suite |
| AC-17 | Same PDF twice is skipped; failed upload keeps the previous version live; retrieval meets Level 1 targets | `tests/integration/` + `evals/run_ragas.py` |
| AC-18 | Every tool passes its contract test; reservation takes the expected workflow path in every agent case | `tests/unit/test_contracts.py` + `evals/` agent suite |

Booking-rule unit tests (BR-10…BR-33: availability, pricing, overlap, cutoffs, date maths) live in `tests/unit/`.

Eval gates in CI: the targets in SPEC §9.4 (all three levels), plus coverage judge 100%, contracts 100%, security 100% refused, booking engine 100% with 0 double bookings. Never lower a threshold, skip, or xfail a test to get green; fix the cause or ask.

## 7. Daily gates (SPEC §17.2)

| Day | Date | Exit check (must pass before moving on) |
|---|---|---|
| 2 | Sat 12 Dec | Day 2 PR merged after owner review; `01_rag.ipynb` + `02_concierge.ipynb` run by the owner; AC-04, AC-12 (backend) |
| 3 | Sun 13 Dec | RAG upgrade + extras + tool contracts: AC-11 (RAG part), AC-16 (engine), AC-17, AC-18 (contracts) |
| 4 | Mon 14 Dec | Reservation workflow, state, sessions, idempotency: AC-01, AC-03, AC-05 (prompt part), AC-06 (backend), AC-15, AC-16 (agent part), AC-18 (workflow part) |
| 5 | Tue 15 Dec | Coordinator, responder, summaries, manager agent, API: AC-05 (API part), AC-07, AC-14, AC-11 (agent part) |
| 6 | Wed 16 Dec | Web, signup wizard, experiments, CI gates, local demo (one command, seed, demo script, Groq switch); Docker images only if time is left: AC-08, AC-09, AC-10 (CI part), AC-12, AC-13 |
| 7 | Thu 17 – Fri 18 Dec | Presentation-only web UI refinement (owner 16 Dec: UI base PR → 3 parallel page PRs → docs + final check on NIM); all P1 ACs green; test report, code map, demo backup; submission Fri 18 Dec |
| After | from 19 Dec | Hosting session, one PR each (owner, 19 Dec; step 1 approved before step 2): design `docs/deployment.md` → cloud-ready code → Bicep + what-if → `deploy.yml` (OIDC) → runbook + test report: AC-10 (deploy part) |

Day 3 and Day 4 also carry the schema migrations and the code-comment updates listed under SPEC §17.2.

If a day's exit check fails, the next day starts by fixing it. At the end of each day, update `docs/test-report.md` with which ACs are green. Once all P1 checks pass, start voice (§2).

## 8. Commands (update once the skeleton exists)

```bash
docker compose up -d db langfuse mlflow   # infra
uv run alembic upgrade head               # hotelflow/db/migrations
uv run python -m hotelflow.db.seed                  # 2 demo hotels
uv run python -m hotelflow.rag.ingest --demo        # embed both demo PDFs
uv run python -m hotelflow.db.seed.demo_data clean-demo-activity --confirm "CLEAN DEMO"  # also remove-demo-hotels / "REMOVE DEMO"; production-safe
uv run python -m hotelflow.guards.injection --check # download + test the injection classifier
uv run python -m hotelflow.model_files download|check  # both models at pinned revisions (baked into the API image)
uv run python -m hotelflow.llm.prompts sync         # prompts/ → Langfuse prompt management
infra/azure/what-if.sh                              # Azure Cloud Shell: preview the Bicep (placeholder secrets, changes nothing)
uv run uvicorn hotelflow.api.main:app --reload      # API on :8000, docs at /docs
uv run ruff check . && uv run ruff format --check .
uv run mypy hotelflow                     # non-strict, report-only for now
uv run pytest tests/unit tests/security tests/concurrency tests/integration   # LLM mocked
uv run pytest -m llm tests                # real-LLM tests (GROQ_API_KEY), CI `evals` job
uv run --group evals python evals/run_agent_evals.py  # reservation Level 3 (core; --subset all; --dry-run) → MLflow
uv run --group evals python evals/run_retrieval.py  # Level 1 retrieval (no LLM) → MLflow
uv run --group evals python evals/run_injection_eval.py  # input guard: rules + classifier (no LLM) → MLflow
uv run --group evals python evals/run_ragas.py   # RAG Levels 1–2 (core subset; --subset all) → MLflow
uv run --group notebooks python notebooks/smoke.py  # notebooks on a mocked LLM (CI only; --force)
cd web && pnpm dev | pnpm lint | pnpm build
```

Run the relevant tests after every change; run ruff + unit + security before every commit.

## 9. Git workflow

- After submission, `main` deploys to Azure (until then nothing deploys; the demo runs locally). Work on short branches (`feat/…`, `fix/…`) and open a PR into `main`. **The owner merges** when CI is green; the agent never merges.
- Conventional commits referencing rule IDs: `feat(tools): propose_cancel with cutoff (BR-32)`.
- Ask the owner before pushing, opening a PR, merging, or touching Azure resources.
- Never commit secrets, `.env`, model weights, or uploaded guest PDFs beyond the two demo PDFs.

## 10. When to stop and ask

- The spec is silent or contradicts itself.
- A change would touch RLS policies, the confirm gate, the tenant resolver or auth.
- A test threshold seems wrong.
- A dependency, cloud resource or paid API is needed.
- Anything irreversible (DB drops in shared envs, force-push, deploy).

## 11. Way of working: one component at a time (SPEC §17.1)

The owner must understand every core file. Work in this cycle, **one component per pull request**:

1. **Build** the component with its unit tests, on its own branch. Keep the PR to that one component.
2. **Notebook:** add `notebooks/NN_<component>.ipynb` that **imports the real package code** (never copies it) and walks through the component step by step with visible intermediate results, runnable on the owner's laptop with the README commands. Clear outputs before committing.
3. **PR description, file by file:** for every new or changed file, explain in plain language what it does, which files it calls, which files call it, and which BR/SEC/AC rules it implements. End with "How to test it yourself" (commands + notebook).
4. **Code map:** update `docs/code-map.md` in the same PR (file → job → calls → called by; request-flow diagram).
5. **LLMOps for the component:** traces, versioned prompts, eval dataset + metrics to MLflow, CI gate.
6. **Wait for the owner's review and sign-off.** The owner reads every core file and runs the notebook. Answer questions; don't start the next component until the owner approves this one.

Components in order: RAG upgrade → concierge → booking engine + extras + tool contracts → reservation workflow → coordinator + responder → guardrails, hand-off, summaries → API → web → deployment → P2 (voice first).
