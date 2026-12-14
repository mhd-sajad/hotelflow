# Code map

Every backend file → its job → what it calls → what calls it (SPEC §17.1 step 4). Updated in every
pull request that adds or changes a file. State: Day 2 (PR 4: RAG, coverage check, concierge, LLM
gateway, tracing).

"Calls" lists `hotelflow` modules only (libraries are named in the job column).

## Request flow (Day 2)

What runs today. The coordinator, reservation workflow, guardrails and API routes arrive on Days 4–5
(SPEC §5.2–§5.4, §8); until then `answer_question()` is the entry point (evals, notebooks, tests).

```mermaid
flowchart TD
    Q["guest question<br/>+ ToolContext (hotel_id, role)<br/>built by code, never by the model"] --> AQ["agents/concierge.py<br/>answer_question()"]
    AQ -->|"trace_turn: one Langfuse trace"| G["LangGraph: concierge_agent ⇄ concierge_tools"]
    G -->|"system prompt + messages + tool schemas"| GW["llm/gateway.py<br/>LLMGateway.chat()"]
    GW -->|"get_prompt('concierge')"| PR["llm/prompts.py<br/>Langfuse label → git fallback"]
    GW -->|"OpenAI-compatible HTTP<br/>retries, call budget"| LLM[("Groq / Ollama / Azure")]
    G -->|"tool calls"| TR["tools/rag.py<br/>run_concierge_tool()"]
    TR -->|search_hotel_docs| RT["rag/retrieve.py<br/>retrieve()"]
    TR -->|"get_hotel_rules, get_room_types"| BK["tools/booking.py"]
    RT -->|"query: … vector"| EM["rag/embed.py<br/>e5-small"]
    RT -->|"tenant_session(hotel_id)"| DB[("Postgres + pgvector<br/>RLS on every table")]
    BK -->|"tenant_session(hotel_id)"| DB
    TR -->|"tool_calls row (phones masked)"| DB
    GW -. "generation span" .-> LF[("Langfuse")]
    RT -. "retriever span" .-> LF
    TR -. "tool span" .-> LF
```

Ingestion and the coverage check (manager or system role):

```mermaid
flowchart LR
    PDF["policy PDF"] --> IN["rag/ingest.py<br/>ingest_pdf()"]
    IN --> CH["rag/chunking.py<br/>extract → sections → chunks"]
    IN --> EM["rag/embed.py<br/>passage: … vectors"]
    IN -->|"replace old version, one transaction"| DB[("documents, doc_chunks")]
    CC["rag/coverage.py<br/>run_coverage_check()"] -->|"each checklist question"| RT["rag/retrieve.py"]
    CC -->|"structured verdict"| GW["llm/gateway.py<br/>prompt coverage_judge"]
    CC -->|upsert| CDB[("coverage_checks")]
    MA["manager answers"] --> SA["rag/coverage.py<br/>save_manager_answers()"]
    SA -->|"manager FAQ chunks"| IN2["rag/ingest.py<br/>ingest_chunks()"]
    SA -->|"re-check"| CC
```

Booking tools and contracts (Day 3B). The reservation workflow (Day 4) calls tools through
`contracts.invoke`; the confirm gate's `execute` node calls the write functions with the stored args.

```mermaid
flowchart LR
    WF["Day 4 reservation workflow<br/>(code decides each step)"] -->|"invoke(name, ctx, raw_args)"| INV["tools/contracts.py<br/>validate → run → declared output or ToolError"]
    INV -->|"TOOL_CONTRACTS[name].impl"| BK["tools/booking.py<br/>get_extras, check_availability,<br/>get_price_quote, find_booking, quote_*"]
    EX["execute node (after 'yes')"] -->|"create/change/extend/cancel_booking"| BK
    BK -->|"extra_units, extra_total, price_total"| BR["tools/booking_rules.py"]
    BK -->|"tenant_session(hotel_id)"| DB[("extras, booking_extras,<br/>bookings … (RLS)")]
    TC["tests/unit/test_contracts.py"] -->|"parses §5.9"| SPEC["SPEC.md"]
    TC --> INV
```

## Files

### `hotelflow/llm/` — model calls, tracing, prompts

| File | Job | Calls | Called by |
|---|---|---|---|
| `gateway.py` | The only place that calls a model. One OpenAI-compatible client per `LLM_PROVIDER` (groq / ollama / azure), `LLM_MODEL` from env; retries with backoff on per-minute rate limits, stops at once with `QuotaExhausted` on a per-day limit; `take_failures()` lists failed calls for evals; `CallBudget` per conversation; `structured()` for JSON-schema output; every call is a Langfuse generation. `make_async_client()` gives eval libraries the same provider settings. | `llm/tracing.py`, `llm/prompts.py` (the `Prompt` type) | `agents/concierge.py`, `rag/coverage.py`, `evals/run_ragas.py`, `evals/eval_guard.py`, `tests/conftest.py` |
| `tracing.py` | Langfuse client and helpers: `trace_turn()` (root observation, `conversation_id` = session), `observe()` (child span with `hotel_id`/`conversation_id` metadata). No-op without keys. Masks phone numbers in everything sent. | `guards/pii.py` | `llm/gateway.py`, `llm/prompts.py`, `rag/ingest.py`, `rag/retrieve.py`, `rag/coverage.py`, `tools/rag.py`, `agents/concierge.py`, `evals/run_ragas.py` |
| `prompts.py` | `get_prompt(name)`: Langfuse prompt by label (cached), else `prompts/<name>.yaml`; `Prompt.compile()` fills `{{vars}}`; `sync` CLI uploads git prompts to Langfuse. | `llm/tracing.py` | `llm/gateway.py`, `agents/concierge.py`, `rag/coverage.py`, `evals/run_ragas.py` |

### `hotelflow/rag/` — documents in, passages out

| File | Job | Calls | Called by |
|---|---|---|---|
| `chunking.py` | Pure functions: `extract_pdf_text` (pypdf), `split_sections` (heading first), `chunk_sections` (~400 tokens, ~60 overlap, keeps `section_title`). | — | `rag/ingest.py`, `rag/coverage.py` (`Chunk` type), `evals/run_ragas.py` (settings) |
| `embed.py` | `E5Embedder`: multilingual-e5-small on CPU, `passage:`/`query:` prefixes, normalised 384-d vectors; `passage_text()` = title + text. | `db/models.py` (`EMBEDDING_DIM`) | `rag/ingest.py`, `rag/retrieve.py`, `tools/rag.py`, `agents/concierge.py` (type), `evals/run_ragas.py` |
| `ingest.py` | `ingest_pdf` / `ingest_chunks`: embed, then in one tenant transaction replace the previous version of the same document and insert its chunks. CLI `--demo` ingests both demo PDFs. Manager or system role only. | `rag/chunking.py`, `rag/embed.py`, `db/session.py`, `db/models.py`, `llm/tracing.py`, `db/seed` (demo ids) | `rag/coverage.py`, CLI, tests, notebooks |
| `retrieve.py` | `retrieve(ctx, query)`: this hotel's ready chunks first (materialized CTE), then cosine top-k, then the similarity floor. `document_block()` formats a chunk as escaped `<document>` data for prompts. | `rag/embed.py`, `db/session.py`, `llm/tracing.py` | `tools/rag.py`, `rag/coverage.py`, `evals/run_ragas.py` (settings) |
| `coverage.py` | BR-61/62: `run_coverage_check` (retrieve + LLM judge per checklist question → `coverage_checks`), `save_manager_answers` (store → rebuild manager FAQ → re-ingest → re-check), `missing_items`. | `rag/retrieve.py`, `rag/ingest.py`, `llm/gateway.py`, `llm/prompts.py`, `llm/tracing.py`, `db/session.py`, `db/models.py` | tests, notebooks; Day 6 API (`/documents/coverage`) |
| `coverage_questions.yaml` | The fixed checklist: key, title, question. | — | `rag/coverage.py` |

### `hotelflow/tools/` — the only code that touches data for agents

| File | Job | Calls | Called by |
|---|---|---|---|
| `context.py` | `ToolContext` (hotel_id, role, conversation_id, channel), built by code. | — | every tool, `rag/*`, `agents/concierge.py` |
| `rag.py` | Concierge tools: `CONCIERGE_TOOLS` (LLM-visible schemas, no hotel/role), `search_hotel_docs`, `get_hotel_rules`, `get_room_types`, dispatcher `run_concierge_tool` (typed errors, Langfuse tool span, `tool_calls` row). | `rag/retrieve.py`, `tools/booking.py`, `guards/pii.py`, `db/session.py`, `llm/tracing.py` | `agents/concierge.py` |
| `contracts.py` | Day 3B. Every tool's contract (SPEC §5.9): input models (LLM-visible fields only, `extra="forbid"`), output models, `ToolError` with the closed `ErrorCode` list, `TOOL_CONTRACTS` registry (users, kind, LLM-callable, errors, rules, implementing function), `invoke()` (validate → run → only declared outputs/errors; Langfuse tool span). | `tools/booking_rules.py`, `tools/context.py`, `llm/tracing.py`; `tools/booking.py` (looked up by name in `invoke`) | `tools/booking.py` (all its models), `tests/unit/test_contracts.py`, notebook 04; Day 4 reservation workflow (`invoke`, `PendingAction`) |
| `booking.py` | Booking engine: read tools (`get_hotel_rules`, `get_room_types`, `get_extras`, `check_availability`, `get_price_quote`, `find_booking`), read-backs (`quote_booking`, `quote_change`, `quote_extend`, `quote_cancel`) and the writes only the confirm gate may call. Day 3B: prices extras (BR-70..BR-73) and stores them in `booking_extras`, total = room + extras. | `tools/contracts.py`, `tools/booking_rules.py`, `db/session.py`, `db/models.py` | `tools/rag.py` (`get_hotel_rules`, `get_room_types`, `BookingError`); `tools/contracts.py` (`invoke`); Day 4 reservation workflow |
| `booking_rules.py` | Pure booking rules: dates, nights, prices, cutoffs, phone normalising/masking; Day 3B `extra_units` / `extra_total`. | — | `tools/booking.py`, `tools/contracts.py`, `db/seed` |

### `hotelflow/agents/`

| File | Job | Calls | Called by |
|---|---|---|---|
| `concierge.py` | Concierge LangGraph: `concierge_agent` (LLM with tools) ⇄ `concierge_tools` (runs them), at most 3 tool rounds; deps (`ConciergeDeps`: ToolContext, gateway, embedder, budget) in the runtime context, not the state; `answer_question()` runs one traced turn. | `llm/gateway.py`, `llm/prompts.py`, `llm/tracing.py`, `tools/rag.py`, `db/session.py`, `db/models.py` | `evals/run_ragas.py`, tests, notebooks; Day 4–5 guest graph |

### `hotelflow/guards/`

| File | Job | Calls | Called by |
|---|---|---|---|
| `pii.py` | `mask_phone_numbers` (≥ 10 digits → `***` + last 4; dates/UUIDs kept) and the Langfuse `mask` hook (SEC-08). | — | `llm/tracing.py`, `tools/rag.py` |

### `hotelflow/db/` (Day 1)

| File | Job | Calls | Called by |
|---|---|---|---|
| `config.py` | `DATABASE_URL` (app role) and `MIGRATION_DATABASE_URL` (owner). | — | `db/session.py`, migrations, seed, tests |
| `session.py` | `tenant_session(hotel_id)`: transaction as the app role with `app.hotel_id` set (RLS). | `db/config.py` | every module that reads or writes tenant data |
| `models.py` | SQLAlchemy models of the P1 tables (Day 3B: `Extra`, `BookingExtra`). | — | tools, rag, agents, seed, tests |
| `migrations/versions/0001_p1_schema.py` | Schema, RLS policies, app role and grants. | — | Alembic |
| `migrations/versions/0002_extras.py` | Day 3B: `extras` and `booking_extras` tables, composite FKs, `total_price = unit_price × quantity` check, forced RLS, grants (no DELETE on `extras`). | — | Alembic |
| `seed/` | Two demo hotels, rooms, bookings and extras (some bookings with breakfast); adds missing extras to existing demo hotels; the demo PDFs and their answer key. | `db/*`, `tools/booking_rules.py` | CLI, `rag/ingest.py` (`demo_hotel_id`), evals, notebooks |

### `hotelflow/api/`

| File | Job | Calls | Called by |
|---|---|---|---|
| `main.py` | FastAPI app with `/health` (routes arrive Day 5). | — | Uvicorn |

### Outside the package

| File | Job | Calls |
|---|---|---|
| `prompts/concierge.yaml`, `prompts/coverage_judge.yaml` | Git copies of the Langfuse prompts, with version numbers. | read by `llm/prompts.py` |
| `evals/run_ragas.py` + `evals/rag_qa.yaml` | Ragas baseline: concierge answers → faithfulness, context precision/recall, answer relevancy → MLflow. | `agents/concierge.py`, `llm/gateway.py`, `rag/*` |
| `evals/eval_guard.py` | Stops an eval run on the first failed LLM call (never scores a fallback reply); exit code 75 = Groq daily quota exhausted; `python evals/eval_guard.py skipped-quota` logs that run to MLflow as `status=skipped_quota` (no metrics). | `llm/gateway.py` (`take_failures`, `QuotaExhausted`) |
| `notebooks/01_rag.ipynb` | Walkthrough of the RAG component and the coverage check. | `rag/*`, `llm/*`, `db/*` |
| `notebooks/02_concierge.ipynb` | Walkthrough of the concierge tools, prompt, graph, budget and traces. | `agents/concierge.py`, `tools/rag.py`, `llm/*` |
| `notebooks/04_extras_contracts.ipynb` | Walkthrough of the extras tables, pricing, quotes, contracts and `invoke`; writes run in a scratch hotel. No LLM. | `tools/booking.py`, `tools/contracts.py`, `db/*`, `tests/unit/test_contracts.py` (spec parser) |
| `tests/unit/test_extras.py` | Extras engine tests (BR-70..BR-74, AC-16). | `tools/booking.py`, `tools/contracts.py` |
| `tests/unit/test_contracts.py` | Contract tests (AC-18): parses SPEC §5.9 and compares it with `TOOL_CONTRACTS`; signatures; `invoke` behaviour; SEC-02 schemas. | `tools/contracts.py`, `tools/rag.py` |
| `tests/security/test_extras_isolation.py` | Extras cross-tenant checks through the engine (AC-05). | `tools/booking.py` |
| `notebooks/smoke.py` | CI smoke run of the review notebooks on `OfflineLLM` + `HashEmbedder` (no real model calls). | the notebooks, `tests/fakes.py` |
| `tests/fakes.py` | Test doubles: `ScriptedLLM` (fake model client), `OfflineLLM` (answers anything offline, for the notebook smoke run), `HashEmbedder` (offline embeddings). | — |
| `.github/workflows/ci.yml` | `backend` (LLM mocked), `web`, `evals` (real LLM, `GROQ_API_KEY`; 30-min cap; quota stop = MLflow `skipped_quota`, warning on PRs, failure on main/manual AC-11 runs). New PR pushes cancel older PR runs. | — |
