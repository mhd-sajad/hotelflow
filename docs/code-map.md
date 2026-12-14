# Code map

Every backend file → its job → what it calls → what calls it (SPEC §17.1 step 4). Updated in every
pull request that adds or changes a file. State: Day 3A (RAG upgrade: §7.1 ingestion stages, document
versions, §7.2 metadata, topic filter, manager-FAQ precedence, Level 1–2 evals) on top of Day 2
(PR 4: RAG, coverage check, concierge, LLM gateway, tracing).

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

Ingestion (SPEC §7.1, manager or system role). Every stage is an `ingest.<stage>` span and moves
`documents.status`:

```mermaid
flowchart TD
    UP["1 upload<br/>rag/ingest.py register_upload()<br/>status = uploaded, version n+1"] --> VA["2 validate<br/>PDF type, ≤ 10 MB, ≤ 50 pages<br/>content_hash (sha256)"]
    VA -->|"same hash live or in flight"| SK(["skipped:<br/>new row removed"])
    VA -->|"status = processing"| EX["3 extract per page<br/>rag/chunking.py extract_pages()"]
    EX --> CL["4 clean<br/>clean_pages()"] --> SE["5 section<br/>split_page_sections()<br/>number + start page"] --> CK["6 chunk<br/>chunk_sections()"]
    CK --> EN["7 enrich<br/>rag/topics.py tag_chunk()<br/>title → text → LLM tagger?<br/>detect_language()"]
    EN --> EM["8 embed<br/>rag/embed.py passage:"]
    EM --> ST["9 store and switch<br/>insert chunks (still processing)<br/>then ONE transaction:<br/>new → ready, old → superseded"]
    ST --> CO["10 coverage (if a gateway is given)<br/>rag/coverage.py run_coverage_check()"]
    VA & EX & EM & ST -->|"any failure"| FA(["failed + error message<br/>its chunks removed<br/>previous version stays live"])
```

Retrieval (SPEC §7.2) and the coverage check / manager FAQ:

```mermaid
flowchart LR
    Q["question (+ topic?)"] --> RT["rag/retrieve.py retrieve()"]
    RT -->|"match_topics()"| TP["rag/topics.py"]
    RT -->|"1. hotel + ready chunks with the topic tag"| DB[("doc_chunks ⋈ documents")]
    RT -->|"2. nothing ≥ floor → all of the hotel's ready chunks"| DB
    RT --> FF["3. faq_first(): manager FAQ before a policy chunk on the same topic"]
    CC["rag/coverage.py<br/>run_coverage_check()"] -->|"each checklist question, topic = its key"| RT
    CC -->|"structured verdict"| GW["llm/gateway.py<br/>prompt coverage_judge"]
    CC -->|upsert| CDB[("coverage_checks")]
    MA["manager answers"] --> SA["rag/coverage.py<br/>save_manager_answers()"]
    SA -->|"FAQ chunks tagged with their key"| IN2["rag/ingest.py<br/>ingest_chunks()"]
    SA -->|"re-check"| CC
```

Evals (SPEC §9.4): `evals/run_retrieval.py` (Level 1, no LLM) and `evals/run_ragas.py` (Levels 1–2,
real LLM) score `evals/rag_qa.yaml` with `rag/metrics.py` and log to MLflow.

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
| `chunking.py` | Pure functions for §7.1 stages 3–6: `extract_pages` (pypdf, pdfplumber fallback), `clean_pages` (whitespace, page numbers, lines repeated on every page), `split_page_sections` (heading first; section number and start page; no headings → one section per page), `chunk_sections` (~400 tokens, ~60 overlap, keeps title, number and the page each chunk starts on). | — | `rag/ingest.py`, `rag/coverage.py` (`Chunk` type), `rag/metrics.py` tests, evals (settings), notebooks |
| `embed.py` | `E5Embedder`: multilingual-e5-small on CPU, `passage:`/`query:` prefixes, normalised 384-d vectors; `passage_text()` = title + text. | `db/models.py` (`EMBEDDING_DIM`) | `rag/ingest.py`, `rag/retrieve.py`, `tools/rag.py`, `agents/concierge.py` (type), `evals/run_ragas.py` |
| `ingest.py` | The 10-stage pipeline (§7.1): `register_upload` (stage 1, `uploaded`, version n+1), `process_pdf` (stages 2–10: validate + `content_hash` dedupe, extract → chunk, enrich, embed, store, one-transaction switch to `ready` with the old version `superseded`, optional coverage), `ingest_pdf` (both), `ingest_chunks` (manager FAQ). Failures set `failed` + `error` and never touch the live version. Each stage is a span. CLI `--demo`. Manager or system role only. | `rag/chunking.py`, `rag/topics.py`, `rag/embed.py`, `rag/coverage.py` (stage 10, lazy import), `db/session.py`, `db/models.py`, `llm/tracing.py`, `db/seed` (demo ids) | `rag/coverage.py`, CLI, tests, notebooks; Day 5 API upload route |
| `topics.py` | Topic keys (= checklist keys, `TOPIC_KEYS`/`TopicKey`), keyword rules, `tag_chunk` (title → text → optional LLM tagger, prompt `topic_tagger`), `match_topics` (question → topics), `detect_language` (Unicode script). | `llm/prompts.py`, `llm/gateway.py` (tagger), `llm/tracing.py` | `rag/ingest.py`, `rag/retrieve.py`, `tools/rag.py` (`TopicKey`); Day 3B `tools/contracts.py` |
| `retrieve.py` | `retrieve(ctx, query, topic=?, use_topic_filter=True)`: this hotel's `ready` chunks only (materialized CTE, before ranking); topic-tagged chunks first, fallback to all when none passes the floor; cosine top-k; floor; `faq_first()` (manager-FAQ precedence). Returns section number, page, version, tags, language. `document_block()` formats a chunk as escaped `<document section page source>` data. | `rag/embed.py`, `rag/topics.py`, `db/session.py`, `llm/tracing.py` | `tools/rag.py`, `rag/coverage.py`, evals, notebooks |
| `metrics.py` | Ground truth loader (`load_cases`, subsets) and pure Level 1–2 metrics: hit rate @k, MRR, section precision, no-answer (retrieval or honest reply), citation check, target checks. | — | `evals/run_retrieval.py`, `evals/run_ragas.py`, notebooks, tests |
| `coverage.py` | BR-61/62: `run_coverage_check` (retrieve with `topic` = the question's key, + LLM judge per checklist question → `coverage_checks`), `save_manager_answers` (store → rebuild manager FAQ, chunks tagged with their key → re-ingest → re-check), `missing_items`. | `rag/retrieve.py`, `rag/ingest.py`, `llm/gateway.py`, `llm/prompts.py`, `llm/tracing.py`, `db/session.py`, `db/models.py` | tests, notebooks; Day 6 API (`/documents/coverage`) |
| `coverage_questions.yaml` | The fixed checklist: key, title, question. | — | `rag/coverage.py` |

### `hotelflow/tools/` — the only code that touches data for agents

| File | Job | Calls | Called by |
|---|---|---|---|
| `context.py` | `ToolContext` (hotel_id, role, conversation_id, channel), built by code. | — | every tool, `rag/*`, `agents/concierge.py` |
| `rag.py` | Concierge tools: `CONCIERGE_TOOLS` (LLM-visible schemas, no hotel/role), `search_hotel_docs` (query, optional checklist `topic`), `get_hotel_rules`, `get_room_types`, dispatcher `run_concierge_tool` (typed errors, Langfuse tool span, `tool_calls` row). | `rag/retrieve.py`, `rag/topics.py`, `tools/booking.py`, `guards/pii.py`, `db/session.py`, `llm/tracing.py` | `agents/concierge.py` |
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
| `migrations/versions/0003_doc_versions.py` | Document versions (§7.1): `documents.content_hash`/`error`/`page_count`, `superseded` status, live-hash unique index, unique version per document; `doc_chunks` §7.2 metadata (`document_version`, `section_number`, `page`, `topic_tags` + GIN index, `language`). | — | Alembic |
| `seed/` | Two demo hotels, rooms, bookings and extras (some bookings with breakfast); adds missing extras to existing demo hotels; the demo PDFs and their answer key. | `db/*`, `tools/booking_rules.py` | CLI, `rag/ingest.py` (`demo_hotel_id`), evals, notebooks |

### `hotelflow/api/`

| File | Job | Calls | Called by |
|---|---|---|---|
| `main.py` | FastAPI app with `/health` (routes arrive Day 5). | — | Uvicorn |

### Outside the package

| File | Job | Calls |
|---|---|---|
| `prompts/concierge.yaml`, `prompts/coverage_judge.yaml`, `prompts/topic_tagger.yaml` | Git copies of the Langfuse prompts, with version numbers. | read by `llm/prompts.py` |
| `evals/rag_qa.yaml` | RAG ground truth: 64 hand-written questions over both demo hotels (expected sections or `not_covered`, reference answer, `core` subset flag). | read by `rag/metrics.py` |
| `evals/run_retrieval.py` | Level 1 without an LLM: every question through `retrieve()`, topic filter on and off → hit@5, MRR, section precision → MLflow; `--gate`. | `rag/retrieve.py`, `rag/metrics.py`, `rag/embed.py`, `db/seed` |
| `evals/run_ragas.py` | Levels 1–2 with the real concierge: context recall, faithfulness, answer relevancy, answer correctness (Ragas), citation check, no-answer accuracy → MLflow; `--subset core|all`, `--gate`. | `agents/concierge.py`, `llm/gateway.py`, `rag/*` |
| `evals/eval_guard.py` | Stops an eval run on the first failed LLM call (never scores a fallback reply); exit code 75 = Groq daily quota exhausted; `python evals/eval_guard.py skipped-quota` logs that run to MLflow as `status=skipped_quota` (no metrics). | `llm/gateway.py` (`take_failures`, `QuotaExhausted`) |
| `notebooks/01_rag.ipynb` | Walkthrough of the RAG component and the coverage check. | `rag/*`, `llm/*`, `db/*` |
| `notebooks/02_concierge.ipynb` | Walkthrough of the concierge tools, prompt, graph, budget and traces. | `agents/concierge.py`, `tools/rag.py`, `llm/*` |
| `notebooks/03_rag_upgrade.ipynb` | Walkthrough of the §7.1 stages, statuses, dedupe, version switch, failed upload, topic filter, FAQ precedence and Level 1 metrics (scratch hotel). | `rag/*`, `db/*`, `llm/tracing.py` |
| `notebooks/04_extras_contracts.ipynb` | Walkthrough of the extras tables, pricing, quotes, contracts and `invoke`; writes run in a scratch hotel. No LLM. | `tools/booking.py`, `tools/contracts.py`, `db/*`, `tests/unit/test_contracts.py` (spec parser) |
| `tests/unit/test_extras.py` | Extras engine tests (BR-70..BR-74, AC-16). | `tools/booking.py`, `tools/contracts.py` |
| `tests/unit/test_contracts.py` | Contract tests (AC-18): parses SPEC §5.9 and compares it with `TOOL_CONTRACTS`; signatures; `invoke` behaviour; SEC-02 schemas. | `tools/contracts.py`, `tools/rag.py` |
| `tests/security/test_extras_isolation.py` | Extras cross-tenant checks through the engine (AC-05). | `tools/booking.py` |
| `notebooks/smoke.py` | CI smoke run of the review notebooks on `OfflineLLM` + `HashEmbedder` (no real model calls). | the notebooks, `tests/fakes.py` |
| `tests/fakes.py` | Test doubles: `ScriptedLLM` (fake model client), `OfflineLLM` (answers anything offline, for the notebook smoke run), `HashEmbedder` (offline embeddings). | — |
| `.github/workflows/ci.yml` | `backend` (LLM mocked), `web`, `evals` (Level 1 retrieval gate with real e5; real LLM with `GROQ_API_KEY`: AC-12 judge, Ragas core subset gated on runs that count for AC-11; 30-min cap; quota stop = MLflow `skipped_quota`, warning on PRs, failure on main/manual AC-11 runs). New PR pushes cancel older PR runs. | — |
