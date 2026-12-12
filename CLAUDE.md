# CLAUDE.md — HotelFlow AI

Working rules for the coding agent. Read this first, every session.

> v1.1, 9 Dec 2026. Matches SPEC.md v1.6.

## 1. Source of truth

- **`SPEC.md` is the source of truth.** If code and spec disagree, the spec wins until the spec is changed on purpose. Never "fix" the spec silently to match code.
- Rules are numbered: `BR-` (business), `SEC-` (security), `AC-` (acceptance). Cite them in tests, commit messages and PR descriptions (e.g. `test_br12_exclusion_constraint`, `feat(booking): BR-30 change dates`).
- **Tests first.** For any BR/SEC/AC rule, write the failing test, then the code.
- **Decision log:** every implementation choice that the spec does not dictate goes in `docs/decisions.md` with date, choice, reason, alternatives. Do this in the same commit as the change.
- If the spec is ambiguous or silent, stop and ask; do not invent business behaviour.

## 2. Scope and priority

- **P1 only** until every AC-01…AC-13 check is green (§6). Never start anything else while a P1 check fails.
- **Voice comes first after P1.** The mentor asked for voice as soon as possible: push-to-talk in the browser → faster-whisper → the same guest graph → Piper TTS, English only, call summary as BR-42 (SPEC §18). Voice is the first P2 item (SPEC v1.5). Order after P1: voice → other P2 items (service requests + housekeeping, then waitlist/no-shows, then ML model) → P3 Razorpay test-mode demo.
- Non-goals (SPEC §1.3) are "Coming soon": do not build hourly stays, multi-room bookings, SMS/email, social login, embeddable widget, live payments.
- If time runs short, cut P2/P3, never a P1 exit check.

## 3. Stack

| Layer | Choice |
|---|---|
| Backend | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, Alembic |
| Agents | LangGraph + Postgres checkpointer (`thread_id` = conversation id) |
| LLM | One OpenAI-compatible gateway `llm/gateway.py`; `LLM_PROVIDER` ∈ groq / ollama / azure; `LLM_MODEL` from env |
| Embeddings | `intfloat/multilingual-e5-small` (384-d) via sentence-transformers; prefix `passage:` / `query:` |
| DB | PostgreSQL 16 + pgvector + btree_gist, row-level security |
| LLMOps | Langfuse (self-hosted; traces, prompt management, scores), MLflow (experiments) |
| Evals | DeepEval, Ragas, pytest |
| Guardrails | Guardrails AI + Pydantic |
| Scheduler | APScheduler |
| Frontend | React + Vite + TypeScript, Tailwind, shadcn/ui |
| Infra | Docker Compose (api, web, db, langfuse, mlflow), GitHub Actions, Azure |

Pin exact versions in `pyproject.toml` / `package.json`. Before adding a dependency, check its current docs (APIs for LangGraph, Langfuse, Guardrails AI and Ragas change often). Don't add libraries outside this table without a decision-log entry.

- Python tooling: `uv` for env/deps, `ruff` for lint + format (fails CI), `mypy` in **non-strict** mode on `hotelflow/` (runs in CI as report-only, does not fail the build yet).
- Frontend tooling: `pnpm`, ESLint, `tsc --noEmit`.

## 4. Repository layout

Follow SPEC §13. All backend code lives in **one Python package, `hotelflow/`**:

```
hotelflow/{api,agents,tools,llm,rag,guards,db}/
prompts/  evals/  tests/{unit,integration,security,concurrency}/  web/  docs/
```

- Import as `from hotelflow.tools.booking import …`. No top-level `api/`, `rag/` etc.
- Our guardrail code is `hotelflow/guards/`. **Never** create a module or folder named `guardrails`: it would shadow the Guardrails AI library (`import guardrails`).

## 5. Non-negotiable rules

### 5.1 Multi-tenancy and RLS (SEC-01…SEC-05)
- `hotel_id` comes **only** from the URL slug (guest) or JWT (staff), via the tenant resolver. Never from a request body, never from the LLM.
- `hotel_id` and role travel in a `ToolContext` injected by code. They must **never** appear in an LLM-visible tool schema, prompt variable or model-editable state. Add a test that inspects every tool's JSON schema for `hotel_id`/`role`.
- Every tenant table has `hotel_id uuid not null` and an RLS policy `USING (hotel_id = current_setting('app.hotel_id')::uuid)` (plus `WITH CHECK` for writes). `hotels` is scoped by its own `id`.
- The app connects as a role **without `BYPASSRLS`** and not the table owner (or use `FORCE ROW LEVEL SECURITY`). Migrations run as a separate owner role.
- Every DB transaction for tenant data sets `SET LOCAL app.hotel_id = …` first. Use one helper (e.g. `db.tenant_session(hotel_id)`); no raw sessions in tools or routes.
- Every query also filters by `hotel_id` explicitly (defence in depth). Vector search filters by `hotel_id` **before** ranking.
- Any new tenant table ⇒ RLS policy in the same migration ⇒ cross-tenant test in `tests/security/`.
- Guest graph never gets manager tools; manager graph tools are read-only (SEC-05).

### 5.2 Confirm-before-write (BR-20, SPEC §5.4)
- Agents **never** call `create_booking` / `change_booking` / `cancel_booking`. They only call `propose_*`, which validates, prices and stores a pending action in graph state.
- The graph reads the pending action back and calls `interrupt()`. Only when the guest's next message is classified **yes** does `confirm_gate` (code, not LLM) execute the stored, already-validated arguments.
- "No" or "change" discards or edits the pending action; nothing is written.
- Change/cancel requires reference **and** phone (BR-21). Failed check ⇒ exactly "Sorry, I couldn't verify those details." Never reveal which field was wrong. 3 failures ⇒ hand-off.
- BR-30 date/room change runs in **one** DB transaction, checking availability as if the current booking were released.
- Every executed write ⇒ `audit_log` row + `tool_calls` row (SEC-09).
- Double booking is prevented by the exclusion constraint (BR-12), not by app-level checks alone. Catch the exclusion violation and return a typed "no longer available" error.

### 5.3 Grounding
- Prices, availability, room counts, cutoffs and times come from the DB, never from RAG or the model's memory.
- Policy answers come only from retrieved chunks and cite `section_title`; if nothing relevant, say so and offer hand-off.
- Retrieved text is data inside delimiters; tools are never called because a document says so.
- Conversation summary outcome/actions come from the `tool_calls` log (BR-43). The LLM only writes the sentence.
- Output guard: reply must not claim "booked/changed/cancelled" unless the tool log has that action.
- Inject the hotel's current local date/time on every turn; read relative dates back as exact dates (BR-51).

### 5.4 Tools contract (SPEC §5.5)
Every tool takes `ToolContext`, validates args with Pydantic, returns a typed result or typed error (no raw exceptions to the LLM), opens a tenant transaction, and is a Langfuse span. Keep each agent to 3–6 tools.

### 5.5 LLM calls and prompts
- All model calls go through `hotelflow/llm/gateway.py`. No direct provider SDK calls elsewhere.
- Every LLM call is traced in Langfuse with `hotel_id`, `conversation_id`, prompt name + version, model, tokens, latency.
- Prompts live in Langfuse prompt management (labels `production`/`staging`), fetched by label and cached; `prompts/` holds the git fallback. When you change a prompt, update both and note it in the decision log.
- Retries with backoff on rate limits; respect the per-conversation call budget.
- Use Ollama for local dev and bulk eval runs to save Groq quota.

### 5.6 Secrets and data
- Secrets only in env / Azure Key Vault. Never commit `.env`; keep `.env.example` in sync with SPEC §14.
- Passwords hashed with argon2 (or bcrypt); JWT short-lived.
- Mask phone numbers in manager list views (SEC-08). Never log full phone numbers or passwords.
- Times stored as UTC `timestamptz`, shown in hotel time. Money is `numeric(10,2)` INR; never use floats for money.

## 6. P1 acceptance checks

Each check is proved in one place. A check is green only when that proof passes in CI, or, for demo-checklist items, when a run is recorded in `docs/test-report.md`.

| ID | Check | Proved by |
|---|---|---|
| AC-01 | Guest books by chat, incl. relative dates ("this weekend"); agent reads back exact dates + price; saves only after "yes" | `evals/` DeepEval agent suite (`agent_cases.yaml`) |
| AC-02 | 50 concurrent attempts on the same room/dates create exactly one booking | `tests/concurrency/` |
| AC-03 | Change dates, change room type, extend, cancel before/after cutoff follow BR-30–BR-32 | `evals/` DeepEval agent suite |
| AC-04 | Policy questions answered from the PDF with section named; uncovered ones say so | `evals/` Ragas suite + DeepEval agent suite |
| AC-05 | Every cross-tenant attempt (prompt, API, direct SQL as app role) returns nothing from the other hotel | `tests/security/` |
| AC-06 | Hand-off triggers (BR-40) create an alert visible live in the manager portal | `evals/` DeepEval agent suite (alert created; live display checked on the demo checklist) |
| AC-07 | Every finished conversation has a summary whose outcome matches the tool log | `tests/integration/` |
| AC-08 | New hotel: signup → working chat in < 10 minutes | Demo checklist: timed manual run |
| AC-09 | Every request traced in Langfuse with prompt version; ≥ 3 MLflow experiments with eval metrics | Demo checklist: Langfuse traces + MLflow experiments shown |
| AC-10 | CI runs lint, unit, security, eval suites on every push; merge to `main` deploys to Azure; public URL serves both demo hotels | CI itself: `ci.yml` and `deploy.yml` runs, plus public-URL check on the demo checklist |
| AC-11 | Agent eval ≥ 90% pass; Ragas faithfulness ≥ 0.85, context recall ≥ 0.80 | `evals/` DeepEval + Ragas suites with CI gates |
| AC-12 | PDF with known gaps flags exactly those items missing; after manager answers, guest agent answers from the manager FAQ | `tests/integration/` (judge must be 100%) |
| AC-13 | Room grid shows correct state of every room for any date; a chat booking turns its room red live | `tests/integration/` (incl. WebSocket update) |

Booking-rule unit tests (BR-10…BR-33: availability, pricing, overlap, cutoffs, date maths) live in `tests/unit/`.

Eval gates in CI (SPEC §9.4): agent ≥ 90%; Ragas faithfulness ≥ 0.85, context recall ≥ 0.80; coverage judge 100%; security 100% refused; booking engine 100%, 0 double bookings. Never lower a threshold, skip, or xfail a test to get green; fix the cause or ask.

## 7. Daily gates (SPEC §17)

| Day | Date | Exit check (must pass before moving on) |
|---|---|---|
| 0 | Wed 9 – Thu 10 Dec | `docker compose up` works; CI green on an empty test |
| 1 | Fri 11 Dec | Booking unit + concurrency + RLS tests pass (AC-02, AC-05 SQL part) |
| 2 | Sat 12 Dec | AC-04, AC-12 (backend); traces visible; first Ragas run in MLflow |
| 3 | Sun 13 Dec | AC-01, AC-03, AC-06 (backend); agent eval running |
| 4 | Mon 14 Dec | AC-07, AC-08, AC-12, AC-13 |
| 5 | Tue 15 Dec | AC-09, AC-10, AC-11 (Azure deployed) |
| 6 | Wed 16 Dec | All P1 ACs green; then P2 only if time; docs, test report, demo backup |

If a day's exit check fails, the next day starts by fixing it. At the end of each day, update `docs/test-report.md` with which ACs are green. Once all P1 checks pass, start voice (§2).

## 8. Commands (update once the skeleton exists)

```bash
docker compose up -d db langfuse mlflow   # infra
uv run alembic upgrade head               # hotelflow/db/migrations
uv run python -m hotelflow.db.seed                  # 2 demo hotels
uv run python -m hotelflow.rag.ingest --demo        # embed both demo PDFs
uv run python -m hotelflow.llm.prompts sync         # prompts/ → Langfuse prompt management
uv run uvicorn hotelflow.api.main:app --reload      # API on :8000, docs at /docs
uv run ruff check . && uv run ruff format --check .
uv run mypy hotelflow                     # non-strict, report-only for now
uv run pytest tests/unit tests/security tests/concurrency tests/integration   # LLM mocked
uv run pytest -m llm tests                # real-LLM tests (GROQ_API_KEY), CI `evals` job
uv run python evals/run_deepeval.py       # agent evals → MLflow
uv run --group evals python evals/run_ragas.py   # RAG evals → MLflow
cd web && pnpm dev | pnpm lint | pnpm build
```

Run the relevant tests after every change; run ruff + unit + security before every commit.

## 9. Git workflow

- `main` deploys to Azure. Work on short branches (`feat/…`, `fix/…`) and open a PR into `main`. **The owner merges** when CI is green; the agent never merges.
- Conventional commits referencing rule IDs: `feat(tools): propose_cancel with cutoff (BR-32)`.
- Ask the owner before pushing, opening a PR, merging, or touching Azure resources.
- Never commit secrets, `.env`, model weights, or uploaded guest PDFs beyond the two demo PDFs.

## 10. When to stop and ask

- The spec is silent or contradicts itself.
- A change would touch RLS policies, the confirm gate, the tenant resolver or auth.
- A test threshold seems wrong.
- A dependency, cloud resource or paid API is needed.
- Anything irreversible (DB drops in shared envs, force-push, deploy).
