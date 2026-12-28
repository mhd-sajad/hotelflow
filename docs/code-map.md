# Code map

Every backend file → its job → what it calls → what calls it (SPEC §17.1 step 4). Updated in every
pull request that adds or changes a file. State: Day 5 API (tenant resolver, sign-up, login, guest chat, manager portal, documents, housekeeping view, live WebSocket; see "API request (Day 5)") on top of Day 4 (reservation workflow, guest graph, state,
sessions, confirm gate and idempotency, hand-off, guards; see "Guest turn (Day 4)") on top of Day 3A (RAG upgrade: §7.1 ingestion stages, document
versions, §7.2 metadata, topic filter, manager-FAQ precedence, Level 1–2 evals) on top of Day 2
(PR 4: RAG, coverage check, concierge, LLM gateway, tracing).

"Calls" lists `hotelflow` modules only (libraries are named in the job column).

## Request flow (Day 2)

The concierge on its own. The reservation workflow, guards and sessions (Day 4) are under "Guest
turn (Day 4)"; the coordinator that sends policy questions to the concierge, and the API routes,
arrive on Day 5 (SPEC §5.2–§5.3, §8). Until then `answer_question()` is the concierge's entry point.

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

## Guest turn (Day 5: coordinator)

`agents/session.py handle_message()` is the entry point (the chat API calls it). Code picks
the hotel (`ToolContext`), opens or links the conversation, takes the per-conversation lock and loads
the checkpoint; the graph then runs until it replies, or replies and pauses at `confirm_gate`.
The coordinator splits the message into 1-3 tasks; `execute_plan` runs them in order and every
specialist returns to it; the responder builds one reply.

```mermaid
flowchart TD
    M["guest message<br/>+ hotel from URL slug (code)<br/>+ client_message_id"] --> HM["agents/session.py<br/>handle_message()"]
    HM -->|"repeat client_message_id"| DUP(["stored reply, nothing runs (AC-15)"])
    HM -->|"advisory lock per conversation<br/>PostgresSaver(thread_id = conversation id)"| LC["load_context<br/>local date/time"]
    HM -->|"paused at the gate"| CG
    LC --> IG["input_guard<br/>guards/input.py"]
    IG -->|"refused"| RP
    IG -->|"human / frustrated / unsupported"| HO
    IG -->|"waiting for a phone"| TP["take_phone"] --> RP
    IG --> CO["coordinator (LLM, structured)<br/>plan of 1-3 tasks, no tools<br/>invalid twice → handoff"]
    CO --> EP{{"execute_plan (code)<br/>next task, condition check (LLM),<br/>smalltalk = no node"}}
    EP -->|"concierge"| CC["concierge<br/>ReAct subgraph, 4 read tools"] --> EP
    EP -->|"handoff"| HO["handoff<br/>create_alert, apology"] --> EP
    EP -->|"reservation, new task"| CT["classify_task (LLM)"]
    EP -->|"reservation, answering our question"| ED
    CT --> ED["extract_details (LLM)<br/>+ code: dates.py, apply_details"]
    ED --> CM["check_missing (code)"]
    CM -->|"missing"| AD["ask_for_details"] --> EP
    CM -->|"change / cancel / extend / lookup"| VI["verify_identity<br/>reference + phone (BR-21)"]
    CM -->|"book"| CQ
    VI -->|"3 failures"| HO
    VI --> CQ["check_and_quote<br/>check_availability, get_price_quote"]
    CQ -->|"hotel full / after cutoff"| HO
    CQ --> PP["propose<br/>propose_* → pending action<br/>key + 10-min expiry, read-back"]
    PP --> EP
    EP -->|"every task done"| RP["responder<br/>one result: as is; several / smalltalk: LLM,<br/>facts checked, else code join"]
    RP --> OG["output_guard<br/>guards/output.py<br/>PII + claims vs tool log"]
    OG -->|"read-back waiting"| CG{{"confirm_gate<br/>interrupt() first"}}
    OG --> R(["reply (stored with the message)"])
    CG -->|"yes"| EX["execute<br/>write tool with stored args + key"]
    CG -->|"change"| ED
    CG -->|"expired"| CQ
    CG -->|"no"| RS["result"]
    CG -->|"unclear"| RA["reask"] --> EP
    CG -->|"something else"| LC
    EX --> RS --> EP
```

## API request (Day 5)

`hotelflow/api/` is the only door from the browser. The hotel comes from the URL slug (guest) or the
JWT (staff), never from a body (SEC-01). Guest chat calls the same `handle_message()` as the evals.

```mermaid
flowchart TD
    B["browser"] -->|"GET /api/hotels"| PU["api/routes/public.py"]
    PU -->|"hotelflow_listed_hotels()"| LK[("SECURITY DEFINER lookups<br/>migration 0005, owner hotelflow_lookup")]
    B -->|"/api/{hotel}/…"| GH["api/deps.py guest_hotel()<br/>slug → hotelflow_hotel_by_slug()"]
    GH --> LK
    B -->|"POST /api/signup, /api/login"| AU["api/routes/auth.py<br/>rate limit per IP"]
    AU -->|"hotelflow_user_for_login()"| LK
    AU -->|"argon2, JWT {sub, hid, slug, role, exp}"| SEC["api/security.py"]
    AU -->|"signup: tenant_session(new id)<br/>hotel + manager in one transaction"| DB[("Postgres (RLS)")]
    GH --> CH["api/routes/chat.py<br/>rate limit per IP + conversation"]
    CH -->|"GuestDeps(ToolContext(hotel_id, guest))"| HM["agents/session.py handle_message()"]
    HM -->|"TurnResult (reply, path, state)"| CV["api/chat_view.py<br/>read-back, Yes/No, confirmation,<br/>hand-off, room cards"]
    CV -->|"summary_by_reference (this turn's write)"| BK["tools/booking.py"]
    CV --> R(["ChatResponse (SPEC §8.1)"])
    ST["api/routes/manager.py, documents.py,<br/>housekeeping.py"] -->|"api/deps.py manager()/any_staff():<br/>JWT hid + slug must match → else 404"| SEC
    ST -->|"tenant_session(hid) + audit_log (manager)"| DB
    ST -->|"rows → shapes, phones masked"| VW["api/views.py"]
    ST -->|"upload: background job"| ING["rag/ingest.py process_pdf()<br/>rag/coverage.py"]
    ST -->|"photos"| MD["api/media.py (Pillow → media/)"]
    ST -->|"manager chat: run_manager_turn(hid, message, history)"| MA["agents/manager.py<br/>ReAct + grounding check"]
    MA -->|"contracts.invoke(role=manager)"| AN["tools/analytics.py<br/>6 read-only reports"]
    AN -->|"tenant_session(hid)"| DB
    DB -. "trigger: pg_notify('hotelflow_live', ids)" .-> HUB["api/live.py LiveHub<br/>LISTEN, re-read under RLS"]
    HUB -->|"only sockets of that hotel"| WS["api/routes/live.py<br/>WS /api/{hotel}/live (bearer subprotocol)"]
```

## Files

### `hotelflow/llm/` — model calls, tracing, prompts

| File | Job | Calls | Called by |
|---|---|---|---|
| `gateway.py` | The only place that calls a model. An ordered provider list (`LLM_PROVIDERS`: groq / nim / ollama / azure, else one `LLM_PROVIDER` + `LLM_MODEL`); `Route` = provider + model + client. A 429 or `QuotaExhausted` moves the call to the next provider (that one rests until its reset); so does a wait of more than 2 s for its throttle or token window (it doesn't rest); a wrong answer never does. `Throttle` per provider (Groq 10/min, NIM 38/min), shared with the Ragas judge; Groq `x-ratelimit-*` headers read after every call (no requests left → rest; few tokens left → wait). Retries with backoff when no fallback is left; `take_failures()` for evals; `CallBudget`; `structured()` for JSON-schema output (`json_validate_failed` = one repair, then `LLMError`); every call is a Langfuse generation tagged with the provider that answered. `eval_gateway()` = one provider + model from `EVAL_PROVIDER`/`EVAL_MODEL`, no fallback; `make_async_client()` = the judge (`JUDGE_PROVIDER`), optionally throttled. No answer caching. | `llm/tracing.py`, `llm/prompts.py` (the `Prompt` type) | `agents/concierge.py`, `agents/reservation.py`, `agents/state.py`, `rag/coverage.py`, `evals/run_ragas.py`, `evals/run_agent_evals.py`, `evals/eval_guard.py`, `tests/conftest.py` |
| `tracing.py` | Langfuse client and helpers: `trace_turn()` (root observation, `conversation_id` = session), `observe()` (child span with `hotel_id`/`conversation_id` metadata), `tag_trace()` (adds trace tags from a child span, e.g. `provider:nim`). No-op without keys. Masks phone numbers in everything sent. | `guards/pii.py` | `llm/gateway.py`, `llm/prompts.py`, `rag/ingest.py`, `rag/retrieve.py`, `rag/coverage.py`, `tools/rag.py`, `agents/concierge.py`, `evals/run_ragas.py` |
| `prompts.py` | `get_prompt(name)`: Langfuse prompt by label (cached), else `prompts/<name>.yaml`; `Prompt.compile()` fills `{{vars}}`; `sync` CLI uploads git prompts to Langfuse. | `llm/tracing.py` | `llm/gateway.py`, `agents/concierge.py`, `rag/coverage.py`, `evals/run_ragas.py` |

### `hotelflow/rag/` — documents in, passages out

| File | Job | Calls | Called by |
|---|---|---|---|
| `chunking.py` | Pure functions for §7.1 stages 3–6: `extract_pages` (pypdf, pdfplumber fallback), `clean_pages` (whitespace, page numbers, lines repeated on every page), `split_page_sections` (heading first; section number and start page; no headings → one section per page), `chunk_sections` (~400 tokens, ~60 overlap, keeps title, number and the page each chunk starts on). | — | `rag/ingest.py`, `rag/coverage.py` (`Chunk` type), `rag/metrics.py` tests, evals (settings), notebooks |
| `embed.py` | `E5Embedder`: multilingual-e5-small on CPU at the pinned `DEFAULT_REVISION` (`EMBEDDING_REVISION` overrides), loaded once under a lock (`default_embedder()`), `passage:`/`query:` prefixes, normalised 384-d vectors; `passage_text()` = title + text. | `db/models.py` (`EMBEDDING_DIM`) | `rag/ingest.py`, `rag/retrieve.py`, `tools/rag.py`, `agents/concierge.py` (type), `evals/run_ragas.py` |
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
| `rag.py` | Concierge tools: `CONCIERGE_TOOLS` (LLM-visible schemas, no hotel/role), `search_hotel_docs` (query, optional checklist `topic`), `get_hotel_rules`, `get_room_types`, `get_extras` (Day 4), dispatcher `run_concierge_tool` (typed errors, Langfuse tool span, `tool_calls` row). | `rag/retrieve.py`, `rag/topics.py`, `tools/booking.py`, `guards/pii.py`, `db/session.py`, `llm/tracing.py` | `agents/concierge.py` |
| `contracts.py` | Day 3B. Every tool's contract (SPEC §5.9): input models (LLM-visible fields only, `extra="forbid"`), output models, `ToolError` with the closed `ErrorCode` list, `TOOL_CONTRACTS` registry (users, kind, LLM-callable, errors, rules, implementing function), `invoke()` (validate → run → only declared outputs/errors; Langfuse tool span). Day 5: the six manager report contracts (`DateRangeArgs` ≤ 62 days, `OccupancyArgs`, `BookingsArgs` and their report models). | `tools/booking_rules.py`, `tools/context.py`, `llm/tracing.py`; `tools/booking.py` (looked up by name in `invoke`) | `tools/booking.py` (all its models), `tests/unit/test_contracts.py`, notebook 04; Day 4 reservation workflow (`invoke`, `PendingAction`) |
| `booking.py` | Booking engine: read tools (`get_hotel_rules`, `get_room_types`, `get_extras`, `check_availability`, `get_price_quote`, `find_booking`), read-backs (`quote_booking`, `quote_change`, `quote_extend`, `quote_cancel`) and the writes only the confirm gate may call. Day 3B: prices extras (BR-70..BR-73) and stores them in `booking_extras`, total = room + extras. Day 4: writes take `idempotency_key` + `expires_at`; a repeat key returns the first result (booking row or the audit row's stored result), checked before expiry. Day 5: `summary_by_reference` (code only, not a tool) for the chat confirmation card. | `tools/contracts.py`, `tools/booking_rules.py`, `db/session.py`, `db/models.py` | `tools/rag.py` (`get_hotel_rules`, `get_room_types`, `get_extras`, `BookingError`); `tools/contracts.py` (`invoke`); `tools/proposals.py`; `agents/reservation.py` (`execute`); `api/chat_view.py` |
| `proposals.py` | Day 4. `propose_booking/change/extend/cancel`: quote via `booking.quote_*`, then a `PendingAction` with a fresh `idempotency_key`, `expires_at` = now + 10 min and the read-back text. Writes nothing. | `tools/booking.py`, `tools/readback.py`, `tools/contracts.py` | `tools/contracts.py` (`invoke`), `agents/reservation.py` (`propose`) |
| `readback.py` | Day 4. Code-built guest texts: read-backs (each extra with its price, old vs new total, `dropped_extras` note; BR-72–74), confirmations, lookup text, `fact_tokens()` (₹ amounts, references, dates) for the phrasing check. | `tools/contracts.py` (models) | `tools/proposals.py`, `agents/reservation.py` |
| `alerts.py` | Day 4. `create_alert` (BR-41): one open alert per conversation and reason (lock + partial unique index), summary with phones masked, `audit_log` + `tool_calls` rows. | `tools/contracts.py`, `db/session.py`, `db/models.py`, `guards/pii.py` | `tools/contracts.py` (`invoke`), `agents/handoff.py` |
| `analytics.py` | Day 5 (manager agent). The six read-only report tools of SPEC §5.10 / §5.9: `occupancy` (per night booked/free/%, out-of-service rooms not counted), `bookings` (filters, up to 50, phones masked to the last 4 digits), `revenue` (room vs extras, stays counted by check-in date), `open_alerts` (open + taken, hotel time), `conversation_outcomes` (ended chats per BR-42 outcome), `extras_sales` (units + revenue per extra). Cancelled / no-show never counted. `_run` refuses any role but `manager` (SEC-05), one tenant transaction per call. | `tools/booking_rules.py`, `tools/contracts.py` (models), `db/session.py`, `db/models.py` | `tools/contracts.py` (`invoke`), `agents/manager.py`, tests, notebook 10 |
| `booking_rules.py` | Pure booking rules: dates, nights, prices, cutoffs, phone normalising/masking; Day 3B `extra_units` / `extra_total`. | — | `tools/booking.py`, `tools/contracts.py`, `db/seed` |

### `hotelflow/agents/`

| File | Job | Calls | Called by |
|---|---|---|---|
| `concierge.py` | Concierge LangGraph: `concierge_agent` (LLM with tools) ⇄ `concierge_tools` (runs them), at most 3 tool rounds; deps (`ConciergeDeps`: ToolContext, gateway, embedder, budget) in the runtime context, not the state; `answer_question()` runs one traced turn; the final answer goes through `citations.with_sources()` (16 Dec). Day 5: `concierge_task` node runs it for one plan task in the guest graph (the guest's own words for a one-task plan, else the task goal; shared budget; tools to `tool_log`). | `llm/gateway.py`, `llm/prompts.py`, `llm/tracing.py`, `tools/rag.py`, `db/session.py`, `db/models.py` | `evals/run_ragas.py`, `agents/guest_graph.py`, tests, notebooks |
| `state.py` | Day 4. `GuestState` (exactly the SPEC §5.6 fields, with reducers) and `GuestDeps` (runtime context: ToolContext, gateway, engine, clock, budget; Day 5: embedder for the concierge). | `llm/gateway.py`, `tools/context.py` | every node, `agents/session.py`, evals, tests |
| `dates.py` | Day 4. Guest date words → exact dates against the hotel's today (BR-51): weekends, weekdays, "tomorrow", "in N days", "N nights". Pure code. | — | `agents/reservation.py`, `evals/run_agent_evals.py` |
| `reservation.py` | Day 4. The fixed reservation workflow (SPEC §5.4): nodes `classify_task` → `extract_details` → `check_missing` → `ask_for_details` / `verify_identity` → `check_and_quote` → `propose` → `confirm_gate` → `execute` → `result`, routers (code decides every transition), `call_tool` (contracts + `tool_log`), `say()` (optional LLM phrasing, fact-checked; not used for the English confirmation after "yes", SPEC v2.25), `add_workflow(end, gate, replan)`. Only `execute` calls write tools; `confirm_gate` calls `interrupt()` first. Day 5: every reply (read-back and re-ask included) is the task's result for the responder; `confirm_gate` starts a one-task plan on resume and sends an unrelated answer (`other`) back to the coordinator; after yes/no it adds the deferred request and any "yes, and …" request as later tasks (`_follow_on_tasks`); `task_message()` = a task's own words; BR-17: `rooms` > 1 → room 1's read-back explains, the rest is deferred (`_more_rooms`). Day 5 evals: `apply_details(said=…)` keeps draft dates unless the guest wrote date words; phrasing that echoes a prompt variable is rejected. Day 6 (owner, 16 Dec): an acceptance may take a stay offered in the assistant's last message (`offered_stays`), same room type only. | `tools/contracts.py`, `tools/booking.py`, `tools/readback.py`, `agents/dates.py`, `agents/handoff.py`, `guards/*`, `llm/*`, `db/*` | `agents/guest_graph.py`, tests |
| `handoff.py` | Day 4. BR-40/41: `request_handoff(reason)`, `handoff` node (alert, apology, ask for a phone if none), `take_phone` node, code-built alert summary. Day 5: the summary lists the plan tasks the hand-off stopped (`tasks_not_run`). | `tools/contracts.py` (`create_alert`), `tools/booking_rules.py`, `db/*`, `llm/tracing.py` | `agents/guest_graph.py`, `agents/reservation.py` |
| `guest_graph.py` | Day 4, Day 5. The guest graph (SPEC §5.2): `load_context` → `input_guard` → `coordinator` → `execute_plan` ⇄ (`concierge` / reservation nodes / `handoff`) → `responder` → `output_guard` → `confirm_gate` when a read-back waits. Guard paths (refusal, hand-off signal, `take_phone`) skip the coordinator. Day 5: `input_guard` records the injection score/flag and tags flagged turns `injection_flagged`. | `agents/coordinator.py`, `agents/responder.py`, `agents/concierge.py`, `agents/reservation.py`, `agents/handoff.py`, `agents/state.py`, `guards/*` | `agents/session.py`, evals, notebooks 05, 08 |
| `coordinator.py` | Day 5. SPEC §5.3: `coordinator` node (LLM, structured `Plan` of 1-3 tasks: concierge / reservation / handoff / smalltalk, `depends_on` + `condition`; `plan_problems()` code rules; one retry, then hand-off; a second reservation task is `deferred`), `execute_plan` node (runs tasks in order, `condition_holds()` = small structured LLM call, skips after a hand-off), routers `route_plan`, `route_after_coordinator`. Never calls tools. Owner rules (15 Dec): condition yes/no/unknown, `skipped_reply()` (unknown offers to book anyway), run-time deferral of a second booking request (`task_results["deferred"]`), `replan` task for "yes, and …" (`plan_rows(first=)` appends after the finished tasks). Day 5 evals: a finished request is never redone by a bare "yes"; an answer to an open reservation question (`_answers_draft`) reads the guest's own words. | `agents/reservation.py` (helpers, `route_start`), `agents/handoff.py`, `llm/*` | `agents/guest_graph.py`, tests, notebook 08 |
| `summary.py` | Day 5 (BR-42, BR-43, AC-07). `summarize_conversation(hotel_id, conversation_id)`: outcome badge, actions and code open items from `tool_calls` + `alerts`; the model writes `wanted` + extra open items (prompt `summary`), kept only if `text_ok`; code-only fallback; written once. | `db/session.py`, `guards/output.py`, `guards/pii.py`, `llm/gateway.py`, `tools/readback.py` | `jobs/conversations.py` |
| `citations.py` | 16 Dec (owner QA). Citations by code: `with_sources()` removes the model's inline citations and adds `Source: <section>` for the document passages the answer used (shared content words/numbers, plus sections the model named; else the best-ranked passage; at most 2); nothing for database-only answers or the no-answer reply. `split_sources()` / `source_line()` for the responder. | `rag/metrics.py` (`DB_CONTEXTS`, `DONT_KNOW_MARKERS`, `norm_section`) | `agents/concierge.py`, `agents/responder.py`, tests |
| `responder.py` | Day 5. SPEC §5.2: one reply per turn from `task_results`. One result → as is (no LLM); several or smalltalk → `responder` prompt, kept only if `reply_keeps_facts()` (same ₹ amounts, references, dates; BR-22/BR-41 sentences word for word) and the output guard pass, else `code_reply()`; reminder when an earlier read-back still waits; source lines are taken out before the LLM combines results and put back after (16 Dec). Result in `task_results["responder"]`. | `agents/citations.py`, `agents/reservation.py` (helpers), `tools/readback.py`, `guards/output.py`, `llm/*` | `agents/guest_graph.py`, tests, notebook 08 |
| `manager.py` | Day 5. SPEC §5.10 manager agent: `manager_agent` (LLM with `MANAGER_TOOLS`, schemas from the contract inputs, no hotel/role) ⇄ `manager_tools` (`run_tool` → `contracts.invoke` with a `manager` ToolContext built by code), at most 4 tool rounds. `display()` shows money as ₹ and percentages with %. Grounding check `reply_grounded()`: every ₹ amount and `HF-` reference in the reply must be in a tool result of the turn (or the manager's question); else one retry, then `code_reply()` (the results as a list). `manager_turn()` (reply + tools, grounded, retried, calls; traced `manager.turn`), `run_manager_turn()` for the API (portal `history`, last 20 text turns). | `tools/contracts.py`, `tools/analytics.py` (via `invoke`), `tools/rag.py` (`_openai_tool`), `tools/readback.py` (`money`), `llm/*`, `db/session.py` | `api/routes/manager.py` (`POST /manager/chat`), `evals/run_manager_evals.py`, tests, notebook 10 |
| `session.py` | Day 4. SPEC §5.7: `handle_message()` (open or link the conversation, per-conversation advisory lock, Postgres checkpointer, `client_message_id` dedupe, store the turn, trace), `end_conversation`, `end_idle_conversations` (30 min). | `agents/guest_graph.py`, `db/*`, `llm/tracing.py` | `evals/run_agent_evals.py`, tests, notebook 05; Day 5 chat API |

### `hotelflow/guards/`

| File | Job | Calls | Called by |
|---|---|---|---|
| `input.py` | Day 4. SPEC §9.5 input checks (length, abuse, jailbreak incl. SQL and spoofed roles, off-topic) → refusal text; hand-off signals (asked for human, frustrated, unsupported request). Rule-based. Day 5: then the injection classifier (`injection.classify`; monitor by default: `injection_score` / `injection_flagged` on the result, message goes on; block mode: category `injection` refusal); four more jailbreak rules. | `guards/injection.py` | `agents/guest_graph.py`, `agents/reservation.py` (confirm reply) |
| `injection.py` | Day 5. SPEC §9.5 local prompt-injection classifier: `DebertaClassifier` (ProtectAI DeBERTa-v3, pinned revision, CPU pipeline), `default_classifier()` (loaded once under a lock; off or unloadable → `None`, rules only), `prepare()` (phones → `[phone]`), `is_repeat_request()`, `classify()` → `Verdict`, `mode()` (default `monitor`), `threshold()`, `FLAG_TAG`; `--check` CLI downloads and tests the model. | `transformers` | `guards/input.py`, `evals/run_injection_eval.py`, notebook 11 |
| `output.py` | Day 4. Output checks: other people's phone numbers/emails; "booked/changed/cancelled/extended" claims without that write in the tool log → safe reply. | — | `agents/guest_graph.py`, `agents/reservation.py` (`say`) |
| `pii.py` | `mask_phone_numbers` (≥ 10 digits → `***` + last 4; dates/UUIDs kept) and the Langfuse `mask` hook (SEC-08). | — | `llm/tracing.py`, `tools/rag.py` |

### `hotelflow/jobs/` (Day 5)

| File | Job | Calls | Called by |
|---|---|---|---|
| `conversations.py` | BR-42 job: `run_once()` (advisory lock → `hotelflow_hotel_ids()` → per hotel `end_idle_conversations` + `summarize_conversation` for ended chats without a summary), `start()` (APScheduler, every `SUMMARY_JOB_INTERVAL_SECONDS`), CLI `python -m hotelflow.jobs [--once]`. | `agents/session.py`, `agents/summary.py`, `db/session.py` | `__main__.py`; the API startup / Day 6 local run |

### `hotelflow/` package root (deployment step 2)

| File | Job | Calls | Called by |
|---|---|---|---|
| `runtime.py` | `HOTELFLOW_ENV` (`local` default, `production`): `environment()`, `is_production()`; unknown values refused. | — | `db/config.py`, `api/settings.py`, `db/seed` |
| `model_files.py` | The two local models at pinned revisions: `download` (only the files the app loads, into `HF_HOME`; the API image runs it), `check` (load both offline, print peak RSS), `preload()` (API start). | `rag/embed.py`, `guards/injection.py`, `huggingface_hub` | `Dockerfile`, `api/main.py`, `docker.yml` |

### `hotelflow/db/` (Day 1)

| File | Job | Calls | Called by |
|---|---|---|---|
| `config.py` | `DATABASE_URL` (app role) and `MIGRATION_DATABASE_URL` (owner); `with_tls()` (production: `sslmode=require`, plain-text modes refused); `pool_settings()` (`DB_POOL_SIZE` / `DB_MAX_OVERFLOW`). | `runtime.py` | `db/session.py`, migrations, seed, tests |
| `roles.py` | Deployment step 2 (SEC-04). SQL helpers for migrations 0001/0005/0006 that also work for a managed server's non-superuser admin: `ensure_safe_role_sql` (set or check no superuser/BYPASSRLS/…), `give_to_role_sql` (`ALTER … OWNER TO` with SET-only membership + temporary `CREATE`). | — | `db/migrations/versions/0001`, `0005`, `0006` |
| `session.py` | `tenant_session(hotel_id)`: transaction as the app role with `app.hotel_id` set (RLS); the app engine's pool comes from `pool_settings()`. | `db/config.py` | every module that reads or writes tenant data |
| `models.py` | SQLAlchemy models of the P1 tables (Day 3B: `Extra`, `BookingExtra`; Day 4: conversation status/last_message_at/previous_conversation_id, `bookings.idempotency_key`, `messages.client_message_id`). | — | tools, rag, agents, seed, tests |
| `migrations/versions/0001_p1_schema.py` | Schema, RLS policies, app role and grants. | — | Alembic |
| `migrations/versions/0002_extras.py` | Day 3B: `extras` and `booking_extras` tables, composite FKs, `total_price = unit_price × quantity` check, forced RLS, grants (no DELETE on `extras`). | — | Alembic |
| `migrations/versions/0003_doc_versions.py` | Document versions (§7.1): `documents.content_hash`/`error`/`page_count`, `superseded` status, live-hash unique index, unique version per document; `doc_chunks` §7.2 metadata (`document_version`, `section_number`, `page`, `topic_tags` + GIN index, `language`). | — | Alembic |
| `migrations/versions/0004_sessions_idempotency.py` | Day 4: `bookings.idempotency_key` (unique per hotel), `messages.client_message_id` (unique per conversation), conversation fields, audit-log key index, one open alert per reason, the LangGraph checkpoint tables with RLS through `conversations`. | — | Alembic |
| `migrations/versions/0005_api_lookups.py` | Day 5: role `hotelflow_lookup` (NOLOGIN, column grants + read-only `lookup_read` policies), the three `SECURITY DEFINER` lookups (slug, login, listed hotels), `pg_notify` live triggers on bookings, alerts, documents, conversations. | — | Alembic |
| `migrations/versions/0006_job_hotel_ids.py` | Day 5 (owner card, 15 Dec): `hotelflow_hotel_ids()`, a fourth `SECURITY DEFINER` lookup returning hotel ids only, for the BR-42 job (SEC-04). | — | Alembic |
| `seed/` | Two demo hotels, rooms, bookings and extras (some bookings with breakfast); adds missing extras to existing demo hotels; the demo PDFs and their answer key. Staff logins use `staff_password()` (`STAFF_PASSWORD`; production: required, 12+ characters, not `demo-password`) and are re-hashed when it changes; `ensure_local_reset()` refuses resets in production or on a non-local database; `seed_bookings()` generates the demo bookings for existing rooms (also used by `demo_data`); `SEED_DEMO_HOTELS=false` skips seeding. | `db/*`, `tools/booking_rules.py` | CLI, `rag/ingest.py` (`demo_hotel_id`), evals, notebooks |
| `seed/demo_data.py` | Production-safe demo data commands (owner, 22 Dec). `clean-demo-activity`: per demo hotel, in its tenant session, deletes checkpoint rows, bookings (+ extras), alerts, tool calls and conversations (+ messages), then `seed_bookings()` again for today; `remove-demo-hotels`: deletes both demo hotels (cascade) and then their uploaded photos (current + replaced, from `audit_log`) with `api/media.delete_room_photo`. Targets are only the two fixed demo ids whose row has the demo slug. Needs `--confirm "CLEAN DEMO"` / `"REMOVE DEMO"`, or `DEMO_DATA_ACTION` + `DEMO_DATA_CONFIRM` from the job. | `db/seed` (`seed_bookings`, `demo_hotel_id`), `db/session.py`, `api/media.py` | `.github/workflows/demo-data.yml` (job `caj-hotelflow-demo-data`), tests |
| `seed/demo.py` | Day 6 QA. `reset` (refused outside the local demo): deletes non-demo hotels (and every hotel's checkpoint rows first), re-seeds the demo hotels, frees the rooms `docs/demo-script.md` books (`needs()`); `check`: free/total rooms per need, `OK` or `BLOCKED` (exit 1). | `db/seed`, `db/session.py`, `agents/dates.py` (`weekend`), `tools/booking_rules.py` | `scripts/demo.sh reset` / `start` |

### `hotelflow/api/`

| File | Job | Calls | Called by |
|---|---|---|---|
| `main.py` | `create_app()`: error shape, CORS, upload size limit, `/health`, `/ready` (DB + migration 0005), routers, `/media` (static folder, or `GET /media/rooms/<name>` from Blob with `MEDIA_STORAGE=azure_blob`); lifespan loads both models first with `PRELOAD_MODELS=true` (`model_files.preload`), then starts the live hub (`LIVE_UPDATES`). | `api/errors.py`, `api/deps.py`, `api/routes/*`, `api/settings.py` | Uvicorn, tests, notebook 06 |
| `settings.py` | Day 5. `ApiSettings` from env: `JWT_SECRET` (random per process if unset; production: required, 32+ characters), `JWT_TTL_MINUTES`, `CORS_ORIGINS` (production default: the public URL), `PUBLIC_BASE_URL` (production: https), rate limits, `TRUSTED_PROXY`, reserved slugs. | `runtime.py` | `api/deps.py`, `api/routes/auth.py`, `api/main.py` |
| `security.py` | Day 5. SEC-06: argon2id `hash_password`/`verify_password` (dummy hash for unknown users), HS256 `create_token`/`decode_token` (`StaffClaims`). | `api/settings.py` | `api/routes/auth.py`, `api/deps.py` |
| `errors.py` | Day 5. `ApiError` → `{code, message}`; unexpected errors → plain 500. | — | every route, `api/main.py` |
| `ratelimit.py` | Day 5. SEC-07: in-process sliding one-minute window per key. | — | `api/deps.py` |
| `deps.py` | Day 5. Tenant resolver (`guest_hotel`: slug → `hotelflow_hotel_by_slug`), staff auth (`manager`, `any_staff`: JWT, slug must be the token's hotel, role), engine/gateway/settings providers, `limit()`, `client_ip()` (behind our nginx: `X-HotelFlow-Client-IP`, else the rightmost `X-Forwarded-For`, only with `TRUSTED_PROXY`). | `api/security.py`, `api/settings.py`, `api/ratelimit.py`, `db/session.py`, `llm/gateway.py` | `api/routes/*` |
| `schemas.py` | Day 5. Request/response models (names as `web/src/api/types.ts`): public, auth, chat (§8.1 cards). Money as decimal strings; request bodies forbid unknown fields (no `hotel_id`). | `api/deps.py`, `api/security.py` | `api/routes/*`, `api/chat_view.py` |
| `chat_view.py` | Day 5. `build_response()`: turn state → `ChatResponse` (read-back + Yes/No while paused at `confirm_gate`, confirmation card from this turn's write in `tool_log`, hand-off, room types named in the reply, reply message id). | `agents/session.py` (`TurnResult`), `tools/booking.py` (`summary_by_reference`), `db/*` | `api/routes/chat.py` |
| `routes/public.py` | Day 5. `GET /api/hotels` (listed-hotels lookup), `GET /api/{hotel}/public` (room cards). | `api/deps.py`, `db/*` | `api/main.py` |
| `routes/auth.py` | Day 5. `POST /api/signup` (hotel + manager in one tenant transaction, 409 on taken slug/email), `POST /api/login` (login lookup + argon2, one 401 for every failure). | `api/deps.py`, `api/security.py`, `db/*` | `api/main.py` |
| `schemas_manager.py` | Day 5. Staff request/response models (settings, inventory, grid, bookings with `phone_masked`, conversations, alerts, dashboard, documents, coverage, manager chat, housekeeping). | `api/schemas.py` | `api/routes/manager.py`, `documents.py`, `housekeeping.py`, `api/views.py` |
| `views.py` | Day 5. Rows → staff shapes inside a tenant session: hotel rules/today, night range, `bookings_out` (local dates, masked phone, extras lines), `room_grid` (AC-13), conversation/alert/document views, `tool_call_view` (one-line actions from `tool_calls`, BR-43). | `tools/booking.py`, `tools/booking_rules.py`, `db/models.py` | staff routes, `api/live.py` |
| `bodylimit.py` | Day 5. ASGI middleware: refuses an oversized document or photo upload (413) from its `Content-Length` before the body is read. | `api/media.py`, `rag/ingest.py` (limits) | `api/main.py` |
| `media.py` | Day 5. Room-type photo: decode with Pillow, JPEG/PNG/WebP ≤ 5 MB, ≤ 40 MP checked from the header before decoding, resize ≤ 1600 px, WebP under `MEDIA_DIR` or (`MEDIA_STORAGE=azure_blob`) as blob `rooms/<name>` in the private container `AZURE_STORAGE_CONTAINER` (`BlobPhotos`), URL `/media/rooms/<random>.webp` either way; `delete_room_photo(url)` deletes one of those (Blob or file) and ignores any other URL. | `api/errors.py`, `azure-storage-blob` | `api/routes/manager.py`, `api/main.py` (static mount), `db/seed/demo_data.py` |
| `live.py` | Day 5. `LiveHub`: one `LISTEN hotelflow_live` connection, re-reads each notified row under the hotel's RLS (`build_event`) and sends it to that hotel's sockets only. | `api/views.py`, `db/*` | `api/main.py` (lifespan), `api/routes/live.py` |
| `routes/manager.py` | Day 5. Settings, room types (+ photo), rooms, extras, room grid, bookings (filters, check-in/out, cancel), conversations (+ actions and transcript), alerts (status moves), dashboard, manager chat; `audit()` helper. | `api/views.py`, `api/media.py`, `api/deps.py`, `agents/manager.py` (lazy) | `api/main.py`, `api/routes/documents.py` (`audit`) |
| `routes/documents.py` | Day 5. Upload (duplicate check, register, background `process_pdf`), archive (`ready` → `superseded`, coverage re-run), coverage GET/PUT (`save_manager_answers`). | `rag/ingest.py`, `rag/coverage.py`, `rag/embed.py`, `api/views.py` | `api/main.py` |
| `routes/housekeeping.py` | Day 5. `GET …/housekeeping/today`: rooms tonight, departures, arrivals by room number; any staff role; no guest details. | `api/views.py` | `api/main.py` |
| `routes/live.py` | Day 5. `WS /api/{hotel}/live`: token from the `bearer` subprotocol, manager of that hotel only (else close 1008), registers the socket with the hub. | `api/deps.py`, `api/live.py` | `api/main.py` |
| `routes/chat.py` | Day 5. `POST /api/{hotel}/chat` → `handle_message()` → `build_response()`; `POST …/chat/{id}/end` → `end_conversation()`. | `agents/session.py`, `api/chat_view.py`, `api/deps.py` | `api/main.py` |

### Outside the package

| File | Job | Calls |
|---|---|---|
| `scripts/demo.sh` | Day 6 local demo (AC-10 local part). `start`: `docker compose up -d`, waits for a healthy DB, `alembic upgrade head`, seed (hotels + staff logins), `rag.ingest --demo`, `guards.injection --check`, prompt sync once Langfuse answers, then the API (`uvicorn` with `--env-file .env`), the BR-42 job (`python -m hotelflow.jobs`) and Vite, each in its own session with pid + log in `.run/`; `stop` ends them and `docker compose stop`; `mode nim|groq` rewrites `LLM_PROVIDERS` in `.env` and restarts API + job; `reset` (`db/seed/demo.py` reset, re-ingest, pre-flight; `start` also runs the pre-flight); `status`, `logs`. `INFRA=none` uses your own Postgres. | `db/seed`, `rag/ingest.py`, `guards/injection.py`, `llm/prompts.py`, `api/main.py`, `jobs/`, `web/` |
| `Dockerfile`, `web/Dockerfile`, `.dockerignore` | Images for the Azure deployment (`docs/deployment.md`). API: uv venv + package, a `models` stage that bakes both models at pinned revisions (`python -m hotelflow.model_files download`), runtime offline (`HF_HUB_OFFLINE=1`) with `PRELOAD_MODELS=true`, non-root, `/health` healthcheck; the same image runs `python -m hotelflow.jobs [--once]`, migrations and the `setup` one-off. Web: Vite build served by nginx; `/api`, WebSocket and `/media` proxied to `API_URL` with `API_HOST` (Host for Azure's internal ingress) and the guest IP in `X-HotelFlow-Client-IP` (`REAL_IP_FROM_XFF`). Compose profile `app` runs them; `.github/workflows/docker.yml` builds them and checks the models load with no network. | `api/main.py`, `model_files.py`, `jobs/`, `db/migrations`, `db/seed`, `rag/ingest.py`, `web/` |
| `scripts/check_contrast.py` | UI refinement PR 1. WCAG contrast check of every text/border token pair in `web/src/index.css`, light and dark (text ≥ 4.5, borders ≥ 3); exits 1 on a failure. | `web/src/index.css` | by hand (hotelflow-ui skill) |
| `scripts/mlflow_runs.py`, `docs/mlflow/final-runs.json` | Day 6 QA (AC-09). `import` copies the final eval runs (JSON in git) into the local MLflow (`MLFLOW_TRACKING_URI`, default :5000), idempotent via the `imported_from_run_id` tag; `--all` adds the older cited runs. `export` rebuilds the JSON from an MLflow store. | `mlflow` client (`evals` group) | by hand (README, demo script step 0) |
| `scripts/demo.sh` | Day 6 local demo (AC-10 local part). `start`: `docker compose up -d`, waits for a healthy DB, `alembic upgrade head`, seed (hotels + staff logins), `rag.ingest --demo`, `guards.injection --check`, prompt sync once Langfuse answers, then the API (`uvicorn` with `--env-file .env`), the BR-42 job (`python -m hotelflow.jobs`) and Vite, each in its own session with pid + log in `.run/`; `stop` ends them and `docker compose stop`; `mode nim|groq` rewrites `LLM_PROVIDERS` in `.env` and restarts API + job; `status`, `logs`. `INFRA=none` uses your own Postgres. | `db/seed`, `rag/ingest.py`, `guards/injection.py`, `llm/prompts.py`, `api/main.py`, `jobs/`, `web/` |
| `prompts/concierge.yaml` (v2: `get_extras`), `prompts/coverage_judge.yaml`, `prompts/topic_tagger.yaml`, `prompts/reservation_{classify,extract,confirm,phrase}.yaml` (Day 4; confirm v2 adds `other`), `prompts/{coordinator,plan_condition,responder,summary}.yaml` (Day 5), `prompts/manager.yaml` (Day 5, manager agent) | Git copies of the Langfuse prompts, with version numbers. | read by `llm/prompts.py` |
| `evals/rag_qa.yaml` | RAG ground truth: 64 hand-written questions over both demo hotels (expected sections or `not_covered`, reference answer, `core` subset flag). | read by `rag/metrics.py` |
| `evals/run_retrieval.py` | Level 1 without an LLM: every question through `retrieve()`, topic filter on and off → hit@5, MRR, section precision → MLflow; `--gate`. | `rag/retrieve.py`, `rag/metrics.py`, `rag/embed.py`, `db/seed` |
| `evals/run_ragas.py` | Levels 1–2 with the real concierge: context recall, faithfulness, answer relevancy, answer correctness (Ragas), citation check, no-answer accuracy → MLflow; `--subset core|all`, `--gate`. Agent on `eval_gateway()` (one provider, no fallback), judge on `JUDGE_PROVIDER`/`JUDGE_MODEL`, both throttled. Citation rule: `rag.metrics.citation_score` (DB-only answers left out, `n_db_only`); `--recompute FILE` re-applies the code checks to saved results without an LLM. Resumable: `RunState` saves one JSON per question (answer + contexts, then each score) under `evals/results/ragas_state/<run key>/`; a re-run skips finished work; `--fresh` starts over. | `agents/concierge.py`, `llm/gateway.py`, `rag/*` |
| `evals/agent_cases.yaml` | Day 4. 24 reservation cases: turns, expected workflow path per turn (AC-18), reply checks, final DB state (bookings, alerts, other hotel), `core` flag, kind. Day 5: Day 4 paths go through the coordinator; 11 `multi_*` cases with a `plan` per turn (AC-14) and `before` bookings (BR-17 room 2 sold out). | read by `evals/run_agent_evals.py` |
| `evals/run_agent_evals.py` | Day 4. Level 3 (the agent-eval gate, SPEC v2.0 §9.4): each case in scratch hotels on a pinned clock through `handle_message` with the real model; task success, tool-call correctness, hand-off, plan accuracy (Day 5, turn-level `plan` check), safety, idempotency → MLflow `hotelflow-agents`; saves each case's transcript (turns, paths, tool calls, final DB; phones masked) to `evals/results/transcripts/<case>.json` for optional DeepEval scoring in an isolated env; `--subset`, `--case`, `--gate`, `--dry-run`. | `agents/session.py`, `agents/dates.py`, `tools/booking.py`, `db/*`, `evals/eval_guard.py` |
| `evals/manager_cases.yaml`, `evals/run_manager_evals.py` | Day 5. Manager agent Level 3: 14 cases (9 task, 5 safety) on one scratch Sunrise Inn with known bookings, alerts and ended chats, plus a scratch Lakeview whose data must never appear; checks tools called, figures in the reply, grounding, no full phone (SEC-08), no other hotel (SEC-01), refusals to change anything. One provider (`EVAL_*`), MLflow experiment `hotelflow-manager`, `--gate`. | `agents/manager.py`, `tools/booking.py`, `db/scratch.py`, `evals/eval_guard.py` | by hand |
| `evals/eval_guard.py` | Stops an eval run on the first failed LLM call (never scores a fallback reply); exit code 75 = Groq daily quota exhausted; `python evals/eval_guard.py skipped-quota` logs that run to MLflow as `status=skipped_quota` (no metrics). | `llm/gateway.py` (`take_failures`, `QuotaExhausted`) |
| `notebooks/01_rag.ipynb` | Walkthrough of the RAG component and the coverage check. | `rag/*`, `llm/*`, `db/*` |
| `notebooks/02_concierge.ipynb` | Walkthrough of the concierge tools, prompt, graph, budget and traces. | `agents/concierge.py`, `tools/rag.py`, `llm/*` |
| `notebooks/03_rag_upgrade.ipynb` | Walkthrough of the §7.1 stages, statuses, dedupe, version switch, failed upload, topic filter, FAQ precedence and Level 1 metrics (scratch hotel). | `rag/*`, `db/*`, `llm/tracing.py` |
| `notebooks/04_extras_contracts.ipynb` | Walkthrough of the extras tables, pricing, quotes, contracts and `invoke`; writes run in a scratch hotel. No LLM. | `tools/booking.py`, `tools/contracts.py`, `db/*`, `tests/unit/test_contracts.py` (spec parser) |
| `tests/unit/test_extras.py` | Extras engine tests (BR-70..BR-74, AC-16). | `tools/booking.py`, `tools/contracts.py` |
| `tests/unit/test_contracts.py` | Contract tests (AC-18): parses SPEC §5.9 and compares it with `TOOL_CONTRACTS`; signatures; `invoke` behaviour; SEC-02 schemas. | `tools/contracts.py`, `tools/rag.py` |
| `tests/security/test_extras_isolation.py` | Extras cross-tenant checks through the engine (AC-05). | `tools/booking.py` |
| `notebooks/05_reservation.ipynb` | Day 4. One booking end to end in a scratch hotel: state after each node, the pause at `confirm_gate`, the resume, the booking row, a repeated "yes", the Langfuse trace. | `agents/*`, `tools/*`, `db/*`, `llm/*` |
| `notebooks/08_coordinator.ipynb` | Day 5. The plan model and its code rules, the graph, a two-intent message with a condition, a question while a read-back waits, a condition that does not hold, smalltalk, the responder's fact check. | `agents/*`, `db/*`, `llm/*` |
| `tests/unit/test_reservation_nodes.py`, `test_state.py`, `test_dates.py`, `test_readback.py`, `test_guards.py`, `test_idempotent_writes.py`, `test_alerts.py`, `test_agent_cases.py` | Day 4 unit tests: routers and transitions, SPEC §5.6 fields, dates, read-back wording, guards, idempotent writes, alerts, the eval case file. | the matching modules |
| `tests/integration/test_reservation_flows.py`, `test_ac15_idempotency.py`, `test_sessions.py`, `test_agent_case_setup.py`; `tests/security/test_session_isolation.py`; `tests/concurrency/test_ac15_same_key.py` | Day 4: every flow through the real graph and DB on a scripted LLM, AC-15 repeats, sessions, checkpoint isolation, concurrent same-key writes. | `agents/session.py`, `tools/*` |
| `notebooks/07_manager_api.ipynb` | Day 5. Manager portal through `TestClient` in a scratch hotel: token, settings, inventory, room grid before/after a booking, bookings with masked phones, front-desk actions + audit rows, alerts, dashboard, documents (upload, duplicate, archive), housekeeping view, live WebSocket event. No model calls. | `api/*`, `db/scratch.py` |
| `tests/integration/test_api_manager.py`, `tests/security/test_api_manager_isolation.py` | Day 5: every staff route; photos; background ingestion (offline models); housekeeping without guest details; other hotels' ids are 404 on every route; live feed only sends own-hotel events, refuses bad tokens. | `api/*` |
| `notebooks/06_api.ipynb` | Day 5. The API through `TestClient` in a scratch hotel: lookups, public routes, sign-up + JWT, login failures, token on another hotel's URL, chat read-back → yes → repeated id, end, rate limits. | `api/*`, `db/scratch.py` |
| `tests/unit/test_api_security.py`, `tests/integration/test_api_guest.py`, `tests/security/test_api_isolation.py` | Day 5: passwords, tokens, limits, schemas; public, sign-up, login, chat cards (handle_message stubbed with real-tool state), end; lookups' privileges and cross-hotel API checks (AC-05 API part). | `api/*`, `tools/*` |
| `tests/unit/test_coordinator.py`, `tests/integration/test_coordinator_flows.py` | Day 5: plan rules, routing, responder fact check; two-task turns with and without the condition, smalltalk, hand-off task, invalid plan, deferred second reservation, a question at the confirm gate (AC-14, AC-18). | `agents/coordinator.py`, `agents/responder.py`, `agents/session.py` |
| `notebooks/09_summary_job.ipynb` | Day 5. The BR-42 job in a scratch hotel with the real model: code outcome/actions, four chats (booking, greeting, hand-off, closed), the job before and after 30 minutes, written once, the model-text check, the id-only lookup. | `jobs/conversations.py`, `agents/summary.py`, `agents/session.py` |
| `tests/unit/test_summary.py`, `tests/integration/test_summary_job.py`, `tests/security/test_job_isolation.py` | Day 5: outcome/actions from the log, model-text check, idle end and summaries (AC-07), written once, closed chats, hand-off, LLM down, unconfirmed read-back, run lock; the id-only lookup and per-hotel isolation (SEC-04, AC-05). | `agents/summary.py`, `jobs/conversations.py` |
| `notebooks/10_manager_agent.ipynb` | Day 5. Manager agent in a scratch hotel: the report tools called by code, role refusal and schemas, real questions (tools, grounding), a follow-up with history, refusals to change data, the grounding check. | `agents/manager.py`, `tools/analytics.py`, `db/scratch.py` |
| `tests/integration/test_manager_tools.py`, `tests/integration/test_manager_agent.py`, `tests/unit/test_manager_grounding.py`, `tests/security/test_manager_isolation.py` | Day 5: every report figure against engine-made bookings; role refusal; tool loop, retry, fallback, history, cap, tracing with a scripted LLM; grounding helpers; own-hotel data only, no manager tools on the guest side, no hotel/role in schemas. | `tools/analytics.py`, `agents/manager.py` |
| `evals/injection_set.yaml`, `evals/run_injection_eval.py` | Day 5. Input-guard eval, no LLM: 146 benign guest messages + 38 attacks (calibration) and 20 + 15 held out; attack refusal and false refusal rates for rules alone and rules + classifier (a flagged message counts as caught in either mode), latency; MLflow `hotelflow-guards`, `--gate`. | `guards/input.py`, `guards/injection.py` | by hand |
| `notebooks/11_injection_guard.ipynb` | Day 5. Rules vs classifier on samples, the phone placeholder, repeat requests, a refusal in the guest graph, the held-out numbers. | `guards/*`, `agents/session.py` |
| `tests/unit/test_injection_guard.py`, `tests/integration/test_injection_flows.py` | Day 5: classifier input, repeat requests, threshold, rule order, fail-open loading, block/monitor; in the guest graph: refused before any LLM call, two in a row hand off, a flagged answer at the confirm gate writes nothing. | `guards/*`, `agents/*` |
| `notebooks/smoke.py` | CI smoke run of the review notebooks on `OfflineLLM` + `HashEmbedder` (no real model calls). | the notebooks, `tests/fakes.py` |
| `tests/fakes.py` | Test doubles: `ScriptedLLM` (fake model client), `OfflineLLM` (answers anything offline, for the notebook smoke run), `HashEmbedder` (offline embeddings). | — |
| `.github/workflows/ci.yml` | `backend` (LLM mocked), `web`, `evals` (Level 1 retrieval gate with real e5; real LLM with `GROQ_API_KEY`: AC-12 judge, Ragas core subset and reservation agent core cases, gated on runs that count for AC-11; 30-min cap; quota stop = MLflow `skipped_quota`, warning on PRs, failure on main/manual AC-11 runs). New PR pushes cancel older PR runs. | — |
| `.github/workflows/demo-data.yml` | Manual only, environment `production` (owner, 22 Dec). Inputs: action (`clean-demo-activity` / `remove-demo-hotels`) and the typed confirmation (`CLEAN DEMO` / `REMOVE DEMO`), checked before Azure login. OIDC login (`azure/login`), sets `DEMO_DATA_ACTION` + `DEMO_DATA_CONFIRM` on `caj-hotelflow-demo-data`, starts one execution, waits for it, prints its logs, removes the two variables again. No schedule. | `db/seed/demo_data.py` (in the API image) | — |
| `infra/azure/main.bicep` | Step 3. Every Azure resource of `docs/deployment.md` §3: Log Analytics (30 days, daily cap), Container Apps environment (Consumption), PostgreSQL B1MS (PG 16, `azure.extensions` VECTOR,BTREE_GIST, TLS required, Azure-services firewall rule), private Blob container `media`, app `ca-hotelflow-api` (internal ingress, probes, 1.5 vCPU / 3 GiB, min 0 max 1), the web module, the managed certificate (only with `customDomain`), jobs `summary` (cron), `migrate` and `demo-data` (manual). Builds the DB URLs (`sslmode=require`) and the storage connection string inside Azure. Outputs `webUrl`, `defaultUrl`, `customDomainVerificationId`, `postgresHost`, `storageAccount`. | `infra/azure/web.bicep` | `deploy.yml` (step 4), `what-if.sh`, `docker.yml` (`bicep` job) |
| `infra/azure/web.bicep` | The public web app (nginx image, `API_URL`/`API_HOST`/`REAL_IP_FROM_XFF`, scale 0..1) with the custom hostname unbound or bound to its managed certificate. | — | `main.bicep` |
| `infra/azure/main.bicepparam` | Parameter values. Secrets, images (`API_IMAGE`, `WEB_IMAGE`, `JOB_IMAGE`) and switches (`SEED_DEMO_HOTELS`, `CUSTOM_DOMAIN`, `CUSTOM_DOMAIN_VALIDATION`, `CUSTOM_DOMAIN_BOUND`, `OWNER_IP`) come from environment variables. | `main.bicep` | `deploy.yml`, `what-if.sh` |
| `infra/azure/what-if.sh` | `az deployment group what-if` on `rg-hotelflow-prod` with placeholder secrets; for Cloud Shell. Changes nothing. | `main.bicep`, `main.bicepparam` | the owner |
| `.github/workflows/deploy.yml` | Step 4 (AC-10 deploy part). On push to `main`: backend + web tests → images to GHCR (SHA + `main` tags, baked models checked offline) → `deploy to Azure` (environment `production`, OIDC): images pullable anonymously → decide (first deploy / `infra/azure` changed / custom domain not bound / `infra=true`) → Bicep what-if + create with the apps' current images and the new job image, or `job update` → migrate job → apps to the new image (min 0) → smoke test. Manual: `image_tag` (rollback, no tests/build), `skip_migrate`, `infra`. | `infra/azure/main.bicep`, `main.bicepparam`, `run-job.sh`, `smoke.sh`, `Dockerfile`, `web/Dockerfile` | — |
| `infra/azure/run-job.sh` | Start one Container Apps Job execution, poll it (10 s, `JOB_TIMEOUT_SECONDS`), print its logs, exit 1 unless `Succeeded`. | `az containerapp job` | `deploy.yml` (migrate), by hand |
| `infra/azure/smoke.sh` | Public-URL smoke test with cold-start retries: SPA, `/api/hotels` with both demo slugs, `/api/<slug>/public`, guest pages; no chat message (no LLM quota). | `curl` | `deploy.yml`, by hand |

## Web app (`web/`)

React + Vite + TypeScript, Tailwind v4, shadcn/ui-style components (SPEC §11). Every page talks
to one typed interface, `HotelFlowApi`; `src/api/index.ts` picks the implementation with one
switch, `VITE_API_MODE` (`http`, the default since Day 5, or `mock`). Pages never import `http.ts`
or `mock/` directly. The housekeeping page is `pages/housekeeping/HousekeepingPage.tsx`
(`/{hotel}/housekeeping`, `getHousekeepingToday`); the Vite dev server proxies `/api` (with
WebSocket) and `/media` (uploaded room photos) to :8000.

```mermaid
flowchart LR
    P["pages/*<br/>guest, manager, signup"] -->|"api.* calls"| IDX["api/index.ts<br/>VITE_API_MODE switch"]
    IDX -->|http| HTTP["api/http.ts<br/>fetch + JWT, WS /live"]
    IDX -->|"mock (default)"| MOCK["api/mock/index.ts"]
    HTTP --> API[("FastAPI, SPEC §8<br/>(Day 5/6)")]
    MOCK --> DB[("api/mock/db.ts<br/>localStorage + BroadcastChannel")]
    MOCK --> GA["api/mock/guestAgent.ts<br/>scripted guest graph stand-in"]
    DB -. "live events across tabs" .-> P
```

### `web/src/api/` — the one door to data

| File | Job | Calls | Called by |
|---|---|---|---|
| `types.ts` | Every request/response shape (SPEC §8), field names from SPEC §6 and §5.9 (extras, quotes). Money = decimal string, dates = `YYYY-MM-DD`, no `hotel_id` anywhere (SEC-01). `ChatResponse` adds UI hints (quick replies, room cards, read-back, confirmation) proposed for the Day 5 API. | — | everything below |
| `client.ts` | `HotelFlowApi` interface (one method per §8 route + `subscribeLive`), `ApiError` and `ConnectionError`. | `types.ts` | `http.ts`, `mock/index.ts`, `index.ts` |
| `http.ts` | Real implementation: one `request()` per route, WebSocket `/live` through `live.ts`. | `client.ts`, `request.ts`, `live.ts` | `index.ts` |
| `request.ts` | One HTTP call: `Authorization: Bearer`, JSON in and out, `ApiError` when the API answered with an error, `ConnectionError` when there was no complete answer. Repeats reads (GET, manager chat) after 0.5 s and 2 s, never writes. `request.test.ts`. | `client.ts` | `http.ts` |
| `live.ts` | Deployment step 2. `connectLive()`: reconnect with backoff, stop on 1008 (login expired), close after 15 minutes in a hidden tab and reconnect when visible, `onResync` after every reconnect (pages reload). Browser parts injected; `live.test.ts`. | `types.ts` | `http.ts` |
| `index.ts` | The switch (`API_MODE`, `api`), re-exports types; `resetMockData`. | `http.ts`, `mock/` | all pages and components |
| `mock/index.ts` | Mock implementation: same signatures, same failures (401/403/404/409/422), 250 ms latency, chat dedupe by `client_message_id`, document processing after 2.5 s. | `mock/*`, `lib/*` | `index.ts`, tests |
| `lib/markdown.ts`, `components/Markdown.tsx` | Day 6 QA: safe Markdown subset for agent replies (parsed to data, rendered as React elements; no HTML). | — | `pages/guest/ChatPanel.tsx`, `pages/manager/AgentPage.tsx` |
| `mock/db.ts` | Mock DB in localStorage (reseeded daily), live events over BroadcastChannel so the guest tab updates the manager tab. | — | `mock/*`, `MockBanner` |
| `mock/seed.ts` | Demo data shaped like `hotelflow/db/seed` (same hotels, rooms, prices, times, cutoffs, Sunrise 205 out of service), plus invented extras, conversations, alerts, coverage (Lakeview missing pets, airport transfer, quiet hours). | `mock/pricing.ts`, `lib/*`; room photos in `web/public/rooms/` | `mock/index.ts` |
| `mock/guestAgent.ts` | Keyword-based stand-in for the guest graph: booking steps, read-back + yes/no, idempotent execute, identity check with the BR-22 wording, cutoff, hand-off, policy answers with section. | `mock/pricing.ts`, `mock/policies.ts`, `mock/views.ts`, `mock/phone.ts` | `mock/index.ts` |
| `mock/pricing.ts` | Mock quote: nights × price + each extra by unit, in paise (BR-13, BR-70, BR-73). | `lib/money.ts`, `lib/dates.ts` | `mock/seed.ts`, `mock/guestAgent.ts` |
| `mock/views.ts` | Mock rows → API shapes: booking (masked phone), room grid (BR-11), dashboard, conversations. | `mock/phone.ts`, `lib/dates.ts` | `mock/index.ts`, `mock/guestAgent.ts` |
| `mock/policies.ts`, `mock/phone.ts` | Demo PDF excerpts by topic; copies of the server's phone normalise/mask rules. | — | mock only |

### `web/src/pages/`

| File | Job | Calls | Called by |
|---|---|---|---|
| `Home.tsx` | `/`, all on one page: hero with a live, not-saved demo of Sunrise Inn's guest chat; "What the desk does" (photo with credit + three points); listed hotels as cards; then `home/sections.tsx` and the footer. Loads on demand; scrolls to the `#section` in the address after it loads. | `content/home.ts`, `home/*`, `api.listHotels`, `api.getHotelPublic`, `guest/ChatPanel.tsx`, `components/Logo.tsx`, `ui/sticky-header`, `ui/skeleton`, `ui/card-variants` (`cardInteractive`) | `router.tsx` |
| `home/sections.tsx` | The five "how it is built" sections (how it works, architecture, agents, documents, tech stack) and their shared pieces (`Section`, `Steps`, `Notes`, `Rich` for backticks as code). | `content/home.ts`, `home/ArchitectureDiagram.tsx`, `home/reveal.ts` | `Home.tsx` |
| `home/ArchitectureDiagram.tsx` | The architecture as SVG: a wide and a tall layout of the same boxes (1024 px switch), described for screen readers by the text under it. | `content/home.ts` | `home/sections.tsx` |
| `home/SectionNav.tsx` | Sticky "On this page" menu: a row from 1024 px, a button with the current section's name + list below that; Esc or a tap outside closes it. | `content/home.ts` (`SECTIONS`) | `Home.tsx` |
| `home/SiteFooter.tsx`, `home/reveal.ts` | Footer (logo, GitHub, "Read the docs", author); CSS entrances and the fail-open `useReveal` scroll reveal. | `components/Logo.tsx`, `content/home.ts` | `Home.tsx`, `home/sections.tsx` |
| `../content/home.ts` | **All homepage text** and the section list. Facts must match SPEC.md, the code and `docs/test-report.md`; a comment above each block names its source. | — | `Home.tsx`, `home/*` |
| `guest/GuestPage.tsx` | `/{hotel}`: desktop split (front-desk column with monogram, check-in/out times and room photos / chat), mobile full-screen chat with a collapsible room strip. | `api.getHotelPublic`, `guest/ChatPanel.tsx`, `components/RoomCard.tsx` | `router.tsx` |
| `guest/ChatPanel.tsx` | The chat: greeting, starter buttons, bubbles, room cards in chat, quick-reply chips, read-back and confirmation cards, retry with the same `client_message_id`, "New chat" ends the conversation (BR-42). One message at a time. PR 35: typing dots while a reply is pending, Sending / failed + Retry states, connection line, new-message entrance (`fadeUp`). | `api.sendChat`, `api.endChat`, `guest/chatStore.ts`, `guest/ChatCards.tsx`, `guest/connection.ts`, `ui/use-scrolled`, `ui/motion-presets` | `GuestPage.tsx`, `Home.tsx` (hero demo), `signup/SignupWizard.tsx` (test chat) |
| `guest/ChatCards.tsx` | Read-back card (BR-20) and confirmation styled as the hotel key card (large HF reference, each extra, room + extras total, BR-73). | `lib/money.ts`, `lib/dates.ts`, `components/Monogram.tsx` | `ChatPanel.tsx` |
| `guest/connection.ts` (+ `connection.test.ts`) | PR 35: connection state and failed-message text from a `sendChat` error (`connectionAfterError`, `sendErrorText`): "Connection problem" only on a fetch failure or a bare 502/504; busy 503 / 429 stay "Connected". | `ApiError` from `@/api` | `ChatPanel.tsx` |
| `guest/chatStore.ts` | Conversation id + on-screen messages per hotel in localStorage (SPEC §5.7 refresh keeps the chat). | — | `ChatPanel.tsx` |
| `manager/ManagerLayout.tsx` | `/{hotel}/manager`: sign-in, tab navigation (sidebar from 1024 px, else sticky top bar + menu in a side panel; PR 37), one live connection fanned out to tabs, live events as shared toasts, open-alert badge. | `api.login`, `api.subscribeLive`, `manager/context.ts`, `lib/auth.ts`, `lib/labels.ts`, `ui/sheet`, `ui/sticky-header`, `ui/toast-store` | `router.tsx` |
| `manager/context.ts` | `useManager`, `useManagerData` (signs out on 401/403), `useLive`. | `lib/useAsync.ts` | every manager tab |
| `manager/Dashboard.tsx` | Arrivals/departures, occupancy, open alerts, today's numbers, recent conversations, "Missing info" banner, link + QR. | `api.getDashboard` | `router.tsx` |
| `manager/RoomGridPage.tsx` | Room grid as a reception key rack for any night: one key tag per room with its state in words (Free, Booked + guest, Out of service), live flip on a new booking (AC-13), booking detail in a side panel (PR 37, was a dialog), mark out of service / ready. | `api.getRoomGrid`, `api.listBookings`, `manager/toggles.ts`, `ui/sheet`, `ui/toast-store` | `router.tsx` |
| `manager/BookingsPage.tsx` | Filter, check-in, check-out, cancel (confirm dialog). | `api.listBookings`, `api.bookingAction` | `router.tsx` |
| `manager/ConversationsPage.tsx` | Summary, outcome, actions from the tool log (BR-43), transcript. | `api.listConversations`, `api.getConversation` | `router.tsx` |
| `manager/AlertsPage.tsx` | Open / taken / resolved alerts (BR-41). | `api.listAlerts`, `api.updateAlert` | `router.tsx` |
| `manager/RoomsPricesPage.tsx` | Room types (+ photo), "+ Add room type" with its rooms, rooms, extras with on/off (BR-70). | `components/forms/inventory.tsx`, `manager/saveRoomType.ts`, `manager/toggles.ts` | `router.tsx` |
| `manager/toggles.ts` (+ `toggles.test.ts`) | One-click changes: `setRoomStatus` (out of service / ready), `setExtraActive` (extra on/off). They send only the fields the API accepts; tested against the strict mock. | `api.listRooms`, `api.updateRoom`, `api.updateExtra` | `RoomGridPage.tsx`, `RoomsPricesPage.tsx`, `signup/SignupWizard.tsx` |
| `manager/DocumentsPage.tsx`, `SettingsPage.tsx`, `AgentPage.tsx` | Documents + coverage; times, cutoff, max advance; read-only manager agent chat (SPEC §5.10). | `components/forms/*`, `api.managerChat` | `router.tsx` |
| `signup/SignupWizard.tsx` | `/signup`: 9 steps + go live (AC-08), step in the URL, JWT in sessionStorage. PR 36: "Step N of 10" + progress bar, CSS step entrance, skeleton, success tick on go live. | `api.signup`, forms, `guest/ChatPanel.tsx`, `components/QrCode.tsx`, `ui/sticky-header`, `ui/skeleton` | `router.tsx` |

### `web/src/components/` and `web/src/lib/`

| File | Job | Called by |
|---|---|---|
| `components/ui/*` | shadcn/ui-style primitives (button, card, badge, form fields, switch, dialog on `<dialog>`, table, loading/error). UI base PR (16 Dec): `sticky-header.tsx` + `use-scrolled.ts`, `tabs.tsx` + `tabs-a11y.ts`, `dropdown.tsx`, `sheet.tsx` (side panel) + `use-return-focus.ts`, `toast.tsx` (`<Toaster/>`) + `toast-store.ts` (`toast()`), `skeleton.tsx`, `card-variants.ts`, `motion.tsx` (`MotionProvider`: LazyMotion with `domAnimation` + MotionConfig) + `motion-presets.ts`. Rules: hotelflow-ui skill. | all pages; `main.tsx` mounts `MotionProvider` + `Toaster` |
| `components/forms/inventory.tsx`, `SettingsForm.tsx`, `DocumentsPanel.tsx` | Forms shared by the portal and the wizard; `DocumentsPanel` uploads PDFs and saves "Missing info" answers (BR-61, BR-62). | manager tabs, wizard |
| `components/Monogram.tsx`, `ThemeToggle.tsx` | The hotel's initials in a double ring (receptionist avatar, key card, nav); light/dark switch in every header. | guest, home, manager, wizard |
| `components/Logo.tsx`, `lib/logo.ts` (+ `logo.test.ts`) | HotelFlow's own H as SVG shapes: `Logo`, and `LogoLink` (logo + "HotelFlow", to `/`). The test keeps it equal to `public/favicon.svg`. | home, signup, `ManagerLayout`, footer |
| `components/RoomCard.tsx`, `QrCode.tsx`, `badges.tsx`, `PageHeader.tsx`, `MockBanner.tsx` | Room type as a brochure entry or a small chat tile (photo, price, capacity, features), QR code + download, status/outcome badges and `AlertLevelBadge` (icon + word + colour, PR 37), page title, mock-mode banner. | pages |
| `lib/money.ts` | Decimal strings ↔ paise, INR formatting; the web app never sums prices itself. | cards, tables, mock |
| `lib/dates.ts` | Hotel-local today (BR-51), plain-date maths, `[check_in, check_out)` helpers, formatting in hotel time (BR-04). | pages, mock |
| `lib/auth.ts`, `lib/AuthProvider.tsx` | Manager session (JWT) in sessionStorage. | `main.tsx`, manager, wizard |
| `lib/theme.ts`, `lib/initials.ts`, `index.css`, `index.html` | Theme: `useTheme` (system setting until chosen, then localStorage `hotelflow-theme`); all colours as CSS variables per theme (deep green + ivory light, deep green + brass dark, 16 Dec; dialog backdrop is the `backdrop` token); an inline script sets `data-theme` before first paint. `index.html` also links the tab icon (`public/favicon.svg`), the phone icon (`public/apple-touch-icon.png`) and sets `theme-color` #183b35. Design rules: `.claude/skills/hotelflow-ui/SKILL.md`. | everything |
| `lib/useAsync.ts`, `inventory.ts`, `slug.ts`, `links.ts`, `labels.ts`, `utils.ts` | Data loading hook; form parsing (prices, room ranges, extra keys); slug suggestion; guest URL; labels (PR 37: `alertLevel` → urgent / action / info, unknown = action; `ALERT_LEVEL_TEXT`, `ALERT_LEVEL_ORDER`; `bookingStatusText`, `completed` = "Checked out"; tested in `labels.test.ts`); `cn`, ids. | pages; `labels.ts` by `badges.tsx`, `Dashboard`, `AlertsPage`, `BookingsPage`, `ManagerLayout` |
| `router.tsx`, `main.tsx` | Routes (`/`, `/signup`, `/:hotel`, `/:hotel/manager/*`, homepage, manager and wizard loaded on demand). | — |
| `*.test.ts` | Vitest: money/dates/form helpers; mock API contract (confirm-before-write, one booking per yes and per `client_message_id`, room + extras total, BR-22 wording, token isolation, coverage answers, 422 for unknown fields). | CI `web` job |
