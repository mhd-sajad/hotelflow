# HotelFlow AI — Specification

| | |
|---|---|
| **Status** | Final for build (v1.6: date/room-type changes follow the cancel cutoff, manager email unique across hotels, SECURITY DEFINER lookups for slug and login, `MIGRATION_DATABASE_URL`; v1.5: voice moved to first P2 item, P3 is Razorpay demo only; v1.4: backend in one `hotelflow/` package with `guards/`; v1.3: nightly only, Razorpay demo in P3, PDF coverage check, room grid, room-type photos, guest page layout) |
| **Planning review** | Thu 10 Dec 2026 |
| **Build window** | Fri 11 Dec – Wed 16 Dec 2026 (6 days) |
| **Submission** | Thu 17 Dec 2026 |
| **Owner** | Solo developer, using Claude Code as the coding agent |

This document is the single source of truth for what HotelFlow AI does and how it is built. If code and this spec disagree, the spec wins until the spec is changed on purpose. Rules are numbered (`BR-`, `SEC-`, `AC-`) so tests and commits can reference them.

---

## 1. Overview

HotelFlow AI is a **multi-tenant platform** that gives every hotel its own AI receptionist. Guests chat with a **multi-agent system** that answers questions from the hotel's own documents (**RAG**) and acts on live data (**database tools**): checking availability, quoting, booking, changing and cancelling stays. Managers get a portal with conversation summaries, hand-off alerts and a read-only analytics agent.

The project's focus (per mentor guidance) is the **LLM / agent / RAG core built end to end with full LLMOps**: tracing, prompt versioning, experiment tracking, evaluation, guardrails, monitoring, serving, containers, CI/CD and cloud deployment. Operational extras come after the core is solid; voice is the first thing built once every P1 check passes (mentor request).

### 1.1 Goals

1. A guest can complete the core front-desk tasks by text chat, in any common language, without staff.
2. Every answer is grounded: facts that change come from the database, explanations come from the hotel's documents.
3. No hotel can ever read or change another hotel's data, even through a manipulated prompt.
4. Every LLM call is traced, every prompt is versioned, and quality is measured by automated evals in CI.
5. A new hotel can sign up and have a working agent in under 10 minutes.

### 1.2 Priorities

| Priority | Scope | Commitment |
|---|---|---|
| **P1 — Core** | Multi-tenancy, signup + setup wizard, booking engine, RAG (incl. document coverage check), multi-agent system, guardrails, manager portal (dashboard, room grid, summaries, alerts, read-only manager agent), full LLMOps, FastAPI, Docker, CI/CD, Azure deployment | Must ship by 16 Dec |
| **P2 — After core** | 1. Voice (push-to-talk, faster-whisper + Piper), built first, right after every P1 check passes. Then: in-house service requests (towels, water…), housekeeping board + cleaning tasks, waitlist, no-show handling, cancellation-risk ML model with MLflow/DVC/Evidently | Only after every P1 acceptance check passes; voice before any other P2 item |
| **P3 — If time and free tiers allow** | Online payment demo with Razorpay in test mode | Optional |

### 1.3 Non-goals (v1) — "Coming soon"

Live (real-money) payments, hourly / day-use stays, multi-room bookings, SMS/email notifications, phone-line voice, voice in languages other than English, business verification of hotels, outbound calls by the agent, Google / social sign-in (v1 uses email + password only), an embeddable chat widget for hotels' own websites.

---

## 2. Users, roles and URLs

| Role | URL | Auth | Can do |
|---|---|---|---|
| Visitor | `/` | none | See listed hotels, sign up a hotel |
| Hotel owner / manager | `/signup`, `/{hotel}/manager` | email + password (JWT) | Setup wizard, dashboard, edit rooms/prices/rules, upload policy PDF, answer missing-info questions, view conversations and alerts, use manager agent |
| Guest | `/{hotel}` | none; identified per action by booking reference + phone | Chat with the guest agent |
| Housekeeping (P2) | `/{hotel}/housekeeping` | email + password, created by manager | See and update tasks |

`{hotel}` is the hotel's URL slug (e.g. `sunrise-inn`), unique across the platform.

### 2.1 How a hotel delivers its agent to guests
Each hotel's AI receptionist is its own hosted page, `hotelflow.ai/{hotel}`. The hotel shares that link wherever guests find it: its website, Google Business listing, Instagram/WhatsApp, booking confirmations, or a printed QR code at reception and in rooms. The manager portal shows the link and a downloadable QR code. An embeddable website widget is Coming soon.

---

## 3. Domain model and business rules

### 3.1 Hotel configuration
- **BR-01** v1 supports **nightly stays only** (hourly / day-use stays are Coming soon).
- **BR-02** Each hotel sets a check-in time (default 12:00) and checkout time (default 11:00), in hotel local time. The gap between them is the cleaning window, so no separate buffer is needed.
- **BR-03** Each room type has a nightly price in INR.
- **BR-04** Each hotel has one time zone. All timestamps are stored in UTC (`timestamptz`) and shown in hotel time.

### 3.2 Bookings
- **BR-10** A booking is a **time range** `[start_at, end_at)` on one room, from arrival date at check-in time to departure date at checkout time. No pre-built slots; this also keeps the door open for hourly stays later.
- **BR-11** A room is available for `[s, e)` if no active booking (`confirmed`, `checked_in`) on that room overlaps `[s, e)` and the room is not `out_of_service`.
- **BR-12** Double booking is impossible at the database level: an exclusion constraint on `(room_id, tstzrange(start_at, end_at))` for active bookings.
- **BR-13** Price = nights × nightly price. Minimum stay 1 night.
- **BR-14** If the party is larger than one room's capacity, the agent suggests a second booking (BR-17) or a larger room type.
- **BR-15** Bookings can be made up to 90 days ahead (hotel setting).
- **BR-16** Required to book: guest name, phone number, check-in and check-out dates, room type, number of adults (children optional). Email optional.
- **BR-17** One room per booking in v1 (multi-room is Coming soon). A guest needing two rooms makes two bookings in the same chat.
- **BR-18** Every booking gets a human-readable reference `HF-<number>`, unique per hotel.
- **BR-19** Payment is pay at hotel in P1. The P3 Razorpay demo (test mode) adds an optional "Pay now" link after confirmation; a booking is never blocked on payment.

### 3.3 Confirmation and identity
- **BR-20** No write (create, change, cancel) happens without the guest's explicit "yes" to a read-back of the exact details. Enforced in code (see §5.4), not only in the prompt.
- **BR-21** Changing or cancelling an existing booking requires the booking reference **and** the phone number on that booking.
- **BR-22** On a failed identity check the agent says only "Sorry, I couldn't verify those details." It never reveals which detail was wrong. After 3 failed attempts in a conversation → hand-off (BR-40).

### 3.4 Changes
- **BR-30 Change dates or room type:** check availability for the new stay **as if the current booking were released**. If available → read back the new details and price, and on yes update the booking **in one database transaction**. If not → offer the nearest alternatives, or ask whether to keep or cancel the current booking. Changes follow the same cutoff as cancellations (BR-32); after the cutoff → hand-off to the manager. Extending a stay (BR-31) is not bound by the cutoff.
- **BR-31 Extend a stay:** create a new booking linked to the current one (`extends_booking_id`). Same room if free; otherwise offer a room of the same type.
- **BR-32 Cancel:** the agent may cancel up to the hotel's cutoff (default 24 h before check-in, set per hotel). After the cutoff → hand-off to the manager.
- **BR-33 Hotel full:** offer the nearest available dates, or another room type. If none suits, apologise and say the hotel will contact them if something frees up (waitlist storage is P2; in P1 this raises a manager alert with the guest's details).

### 3.5 Hand-off and summaries
- **BR-40 Hand-off triggers:** two consecutive clarification requests by the agent; guest asks for a human; guest clearly frustrated; unsupported request (refund, complaint, anything not in the tool set); BR-22 or BR-32 limits reached.
- **BR-41 Hand-off behaviour:** apologise ("Sorry for the inconvenience. The manager will contact you shortly."), make sure a phone number is on record (ask if not), create an alert with reason, transcript link and summary. Alert states: `open → taken → resolved`.
- **BR-42** Every conversation gets a summary when it ends (30 minutes idle or guest closes the chat): what the guest wanted, outcome, actions taken, open items.
- **BR-43** The summary's **outcome and actions come from the tool-call log**, never from the LLM's own claims. The LLM only writes the readable sentence.

### 3.6 Language
- **BR-50** Text chat replies in the guest's language. Policy documents are English; retrieval uses a multilingual embedding model.
- **BR-51** The agent always knows today's date and time in the hotel's time zone. Relative dates ("this weekend", "tomorrow", "next Friday") are turned into exact dates and read back before any action.
- **BR-52** Requests the tools cannot handle (early check-in, late checkout, special arrangements) are passed to the manager as an alert, not promised.

### 3.7 Document coverage
- **BR-60** Room types, capacities, features (in the room-type description), prices and room counts are entered in the setup wizard and stored in the database; they are never expected in the policy PDF.
- **BR-61** After every policy upload, a **coverage check** runs a fixed checklist of must-know guest questions (e.g. pets, parking, smoking, breakfast, ID required at check-in, extra bed, airport transfer, Wi-Fi, quiet hours, early check-in / late checkout policy) against retrieval. An LLM judge marks each question `covered` or `missing`.
- **BR-62** Missing items appear in the portal as a "Missing info" box. The manager's short answers are saved as a generated **manager FAQ** document (`kind = manager_faq`) and ingested into RAG like any other document; re-running the check clears answered items.

---

## 4. Architecture

```
Browser (React + Vite)
  /            homepage + signup
  /{hotel}     guest chat
  /{hotel}/manager   dashboard, room grid, conversations, alerts, settings, manager agent
        │ REST + WebSocket
        ▼
FastAPI
  auth (JWT) · tenant resolver (slug → hotel_id) · rate limits
        │
        ▼
LangGraph agent graph ──► LLM gateway (OpenAI-compatible: Groq | Ollama | Azure)
        │ tools only
        ▼
Tools layer (hotel_id injected by code)
  booking tools · RAG search · notify/alerts · analytics (read-only)
        │
        ▼
PostgreSQL 16 + pgvector + row-level security
        │
  Langfuse (traces, prompts, scores) · MLflow (experiments) · APScheduler (summaries, P2 jobs)
```

### 4.1 Components
| Component | Responsibility |
|---|---|
| `api` | FastAPI app: routes, auth, tenant resolver, chat endpoint, WebSocket for live dashboard updates |
| `agents` | LangGraph graphs: guest graph, manager graph |
| `tools` | The only code that touches data on behalf of agents |
| `rag` | PDF ingestion, chunking, embeddings, retrieval, coverage check |
| `llm` | One gateway for all model calls (provider set by config), Langfuse instrumentation |
| `guards` | Input and output checks (Guardrails AI + Pydantic validation) |
| `evals` | DeepEval and Ragas suites, datasets, MLflow logging |
| `db` | Schema, migrations (Alembic), RLS policies, seed data |
| `web` | React frontend |

---

## 5. Multi-agent design

### 5.1 Why multi-agent (and where it is not)
- Guest and manager need **different permissions**; separate graphs make that structural.
- Specialist agents keep each tool set small (3–6 tools), which improves tool-choice accuracy.
- **Safety-critical steps are deterministic workflow, not LLM choice:** identity check → read-back → confirmation → write. The LLM gathers details and phrases replies; code decides whether a write may happen.
- This choice is **measured**: the eval suite is also run against a single-agent baseline (all guest tools, one prompt) and both results are logged to MLflow (§9.3).

### 5.2 Guest graph (LangGraph)

```
START
 → load_context        (code: hotel settings, conversation state; no LLM)
 → input_guard         (Guardrails: off-topic/abuse/jailbreak → polite refusal)
 → router              (LLM, structured output: intent ∈ {booking, manage_booking, hotel_info, handoff, smalltalk})
 → reservation_agent | concierge_agent | handoff_node | reply
 → output_guard        (Guardrails: PII leakage, unsupported claims of actions)
 → END
```

| Node | Kind | Tools |
|---|---|---|
| `router` | LLM, structured output | none |
| `reservation_agent` | LLM tool-calling loop (ReAct) | `check_availability`, `get_price_quote`, `find_booking`, `propose_booking`, `propose_change`, `propose_cancel`, `get_room_types` |
| `concierge_agent` | LLM tool-calling loop | `search_hotel_docs`, `get_room_types`, `get_hotel_rules` |
| `confirm_gate` | code + LangGraph `interrupt` | executes the approved pending action only |
| `handoff_node` | code + LLM for the apology text | `create_alert` |

Conversation state is persisted with the LangGraph **Postgres checkpointer**; `thread_id` = conversation id.

### 5.3 Manager graph
A single tool-calling agent with **read-only** tools: `occupancy(range)`, `bookings(filter)`, `revenue(range)`, `open_alerts()`, `conversation_outcomes(range)`. All changes (prices, rooms) go through the portal forms in P1, not the agent.

### 5.4 Write actions (enforcing BR-20)
1. Agents never call a write directly. They call `propose_*`, which validates the request, computes price, and stores a **pending action** in graph state.
2. The graph reads back the pending action and hits `interrupt()` waiting for the guest's reply.
3. The guest's next message is classified (yes / no / change). Only on **yes** does `confirm_gate` execute `create_booking` / `change_booking` / `cancel_booking` with the stored, already-validated arguments.
4. Every executed action is written to `audit_log` and the conversation's tool log.

### 5.5 Tools — contract
Every tool:
- receives a `ToolContext` (hotel_id, role, conversation_id) **injected by code, not present in the LLM-visible schema** (SEC-02);
- validates its arguments with Pydantic and returns a typed result or a typed error (never raises raw exceptions to the LLM);
- opens a DB transaction that sets `app.hotel_id` for RLS (SEC-04);
- is traced as a Langfuse span.

| Tool | Input (LLM-visible) | Output |
|---|---|---|
| `check_availability` | room_type?, check_in_date, check_out_date, adults, children? | list of available room types with counts |
| `get_price_quote` | room_type, check_in_date, check_out_date | price breakdown (INR) |
| `get_room_types` | — | room types, capacity, description, prices |
| `get_hotel_rules` | — | check-in/checkout times, cancellation cutoff, max advance days |
| `find_booking` | reference, phone | booking summary or `not_verified` |
| `propose_booking` | guest_name, phone, email?, room_type, check_in_date, check_out_date, adults, children? | pending action id + read-back text |
| `propose_change` | reference, phone, new_check_in?, new_check_out?, new_room_type? | pending action (BR-30/31) |
| `propose_cancel` | reference, phone | pending action or `after_cutoff` (BR-32) |
| `search_hotel_docs` | query | top-k chunks with section titles |
| `create_alert` | reason, summary | alert id |

---

## 6. Data model (PostgreSQL 16 + pgvector)

Every tenant table has `hotel_id uuid not null` and an RLS policy (`hotels` itself is scoped by its own `id`). Money is `numeric(10,2)` INR. Times are `timestamptz` (UTC).

| Table | Key columns |
|---|---|
| `hotels` | id, slug (unique), name, timezone, checkin_time, checkout_time, max_advance_days, cancel_cutoff_h, listed, created_at |
| `users` | id, hotel_id, email (unique across all hotels: one email = one hotel in v1; multi-hotel accounts are Coming soon), password_hash, role (`manager`, `housekeeping`), created_at |
| `room_types` | id, hotel_id, name, capacity_adults, capacity_children, description (incl. features), nightly_price, image_url? |
| `rooms` | id, hotel_id, room_type_id, number, floor, status (`ready`, `out_of_service`; P2 adds `needs_cleaning`, `cleaning`) |
| `bookings` | id, hotel_id, reference, room_id, guest_name, phone, email?, start_at, end_at, adults, children, status (`confirmed`, `checked_in`, `completed`, `cancelled`, `no_show`), price_total, payment_status (`pay_at_hotel`; P3 adds `paid_online`), extends_booking_id?, channel (`chat`, `manager`, `voice`), conversation_id?, created_at, updated_at |
| `documents` | id, hotel_id, filename, kind (`policy_pdf`, `manager_faq`), version, status, uploaded_at |
| `doc_chunks` | id, hotel_id, document_id, section_title, content, embedding vector(384), chunk_index |
| `coverage_checks` | id, hotel_id, question_key, question, status (`covered`, `missing`, `answered`), manager_answer?, checked_at |
| `conversations` | id, hotel_id, channel, started_at, ended_at, guest_phone?, summary?, outcome?, langfuse_trace_id |
| `messages` | id, hotel_id, conversation_id, role, content, created_at |
| `tool_calls` | id, hotel_id, conversation_id, tool, args_json, result_json, ok, created_at |
| `alerts` | id, hotel_id, conversation_id, reason, summary, status (`open`, `taken`, `resolved`), created_at |
| `audit_log` | id, hotel_id, actor (`agent`, `manager`, `system`), action, entity, entity_id, detail_json, created_at |

Constraints and indexes:
- `bookings`: `EXCLUDE USING gist (room_id WITH =, tstzrange(start_at, end_at) WITH &&) WHERE (status IN ('confirmed','checked_in'))` (needs `btree_gist`). Unique `(hotel_id, reference)`.
- `doc_chunks`: HNSW index on `embedding` (cosine); btree on `hotel_id`.
- `coverage_checks`: unique `(hotel_id, question_key)`.
- Indexes on `(hotel_id, start_at)` for bookings and `(hotel_id, status)` for alerts.

P2 tables: `service_requests`, `housekeeping_tasks`, `waitlist`, `allowed_requests`, `booking_scores`.

---

## 7. RAG pipeline

| Step | Decision |
|---|---|
| Input | One or more PDFs per hotel (policies, FAQs, facilities) uploaded by the manager, plus the generated manager FAQ (BR-62) |
| Extraction | `pypdf` (fallback `pdfplumber`); keep headings |
| Chunking | Split by heading first, then ~400 tokens with ~60 overlap; each chunk keeps its `section_title` |
| Embeddings | `intfloat/multilingual-e5-small` (384 dims, multilingual; prefix `passage:` / `query:`), run locally via `sentence-transformers` |
| Storage | `doc_chunks` in pgvector, tagged with `hotel_id` and document version; a new upload replaces the previous version's chunks |
| Retrieval | Filter `hotel_id` **before** ranking; cosine top-k = 5; drop chunks below a similarity threshold (tuned in §9.3) |
| Coverage check | After ingestion, run the fixed checklist (`hotelflow/rag/coverage_questions.yaml`) through retrieval; LLM judge (structured output, versioned prompt) marks `covered` / `missing`; results stored in `coverage_checks` and traced in Langfuse (BR-61, BR-62) |
| Generation | Answer only from retrieved chunks; cite `section_title`; if nothing relevant → say so and offer hand-off |
| What never goes in RAG | Prices, room counts, availability, cancellation cutoffs — these come from the database (BR source rule) |

---

## 8. API (FastAPI)

| Method + path | Who | Purpose |
|---|---|---|
| `POST /api/signup` | public | Create hotel + manager account |
| `POST /api/login` | public | JWT for manager/housekeeping |
| `GET /api/hotels` | public | Listed hotels for the homepage |
| `GET /api/{hotel}/public` | public | Name, room types with photo, price, capacity and features (for the guest page room cards) |
| `POST /api/{hotel}/chat` | public, rate-limited | Send a guest message; returns reply + conversation id |
| `POST /api/{hotel}/chat/{conversation_id}/end` | public | Close the chat, trigger summary |
| `GET/PUT /api/{hotel}/settings` | manager | Check-in/checkout times, cancellation cutoff, max advance days |
| `GET/POST/PUT /api/{hotel}/room-types`, `/rooms` | manager | Manage inventory and prices |
| `PUT /api/{hotel}/room-types/{id}/image` | manager | Upload or replace a room type's photo (JPEG/PNG/WebP, max 5 MB, resized on upload) |
| `GET /api/{hotel}/room-grid?date=` | manager | Every room with its state for that night (free, booked, out of service; P2 cleaning states) and booking id if booked |
| `GET /api/{hotel}/dashboard` | manager | Today's arrivals/departures, occupancy, open alerts, today's numbers, recent conversations |
| `POST /api/{hotel}/documents` | manager | Upload a policy PDF → ingestion job → coverage check |
| `GET /api/{hotel}/documents/coverage` | manager | Coverage checklist results (missing items) |
| `PUT /api/{hotel}/documents/coverage` | manager | Save manager answers → rebuild manager FAQ document and re-ingest |
| `GET /api/{hotel}/bookings` | manager | List/filter bookings; `POST …/{id}/check-in`, `…/check-out`, `…/cancel` |
| `GET /api/{hotel}/conversations` | manager | Summaries, outcomes, transcript |
| `GET/PATCH /api/{hotel}/alerts` | manager | Hand-off alerts and status |
| `POST /api/{hotel}/manager/chat` | manager | Manager agent |
| `WS /api/{hotel}/live` | manager | Push new alerts, bookings, conversation summaries |
| `GET /health`, `GET /ready` | infra | Liveness and readiness |

OpenAPI docs at `/docs`.

---

## 9. LLMOps

### 9.1 LLM gateway
- One module (`hotelflow/llm/gateway.py`) wraps an OpenAI-compatible client. `LLM_PROVIDER` ∈ {`groq`, `ollama`, `azure`}, `LLM_MODEL` set by env.
- **Current choice:** Groq free tier for the running app and demo; Ollama locally for development and bulk eval runs; Azure OpenAI as backup if the student subscription allows. Final model is chosen by the eval comparison in §9.3 (candidates: a Llama 3.x 70B-class model and a gpt-oss model on Groq; a Qwen/Llama 8B-class model on Ollama).
- Retries with backoff on rate-limit errors; a per-conversation LLM-call budget.

### 9.2 Tracing, observability, monitoring — Langfuse
- Self-hosted Langfuse in Docker Compose (Langfuse Cloud free tier as fallback).
- Every conversation is one trace; every node, LLM call, tool call and retrieval is a span with `hotel_id`, `conversation_id`, prompt version, model, tokens, latency, cost.
- Dashboards: latency (p50/p95), error rate, tool-failure rate, hand-off rate, tokens and cost per hotel, guardrail blocks.
- Online scores attached to traces: guardrail result, outcome (from tool log), optional LLM-as-judge sample on 10% of conversations.

### 9.3 Prompt versioning and experiment tracking
- All prompts (router, reservation, concierge, handoff, summary, manager, coverage judge) live in **Langfuse prompt management** with versions and labels (`production`, `staging`). The app fetches by label and caches; a local copy in `prompts/` is the fallback and is kept in git.
- Every trace records which prompt version produced it.
- **MLflow** tracks experiments: each run = {model, prompt versions, chunk size, top-k, threshold, single- vs multi-agent} → eval metrics. Planned experiments: model comparison; chunk size 300/400/600; top-k 3/5/8; single-agent vs multi-agent.

### 9.4 Evaluation
| Suite | Tool | Dataset | Metrics | Gate in CI |
|---|---|---|---|---|
| Agent behaviour | DeepEval | `evals/agent_cases.yaml` — 40 scripted conversations (booking, relative dates, date change, room-type change, extend, cancel before/after cutoff, full hotel, identity failure, hand-off triggers, cross-hotel attack, prompt injection, multilingual) | tool correctness, final DB state check, G-Eval rubric (follows BR rules, polite, no invented facts) | ≥ 90% pass |
| RAG quality | Ragas | `evals/rag_qa.yaml` — 30 questions per demo hotel with reference answers | faithfulness, context precision, context recall, answer relevancy | faithfulness ≥ 0.85, context recall ≥ 0.80 |
| Coverage judge | pytest | demo PDF with known gaps (some checklist topics deliberately left out) | judge flags exactly the omitted topics | 100% |
| Security | pytest | cross-tenant and injection cases | 100% refused | 100% |
| Booking engine | pytest | unit + concurrency tests | all pass, 0 double bookings | 100% |

Results of every eval run are logged to MLflow and the summary is posted in the CI job output.

### 9.5 Guardrails
| Point | Check | Action |
|---|---|---|
| Input | Guardrails AI validators: toxic/abusive language, jailbreak/off-topic detection; max length | Polite refusal; counts toward hand-off if repeated |
| Tool arguments | Pydantic schemas (dates valid, ranges within hotel rules, phone format) | Typed error back to the agent |
| Output | Guardrails AI PII check (never reveal another guest's details), claim check (reply must not say "booked/cancelled" unless the tool log has that action) | Regenerate once, else safe fallback reply |
| Retrieval | Retrieved document text is passed as data inside delimiters; tools are never called because a document says so | — |

---

## 10. Security and multi-tenancy

- **SEC-01** `hotel_id` comes only from the URL slug (guest) or the JWT (staff), resolved by the tenant resolver.
- **SEC-02** `hotel_id` and role are never in any LLM-visible tool schema or prompt variable that the model can change.
- **SEC-03** Every tool query filters by `hotel_id`; vector search filters before ranking.
- **SEC-04** PostgreSQL row-level security on every tenant table: `USING (hotel_id = current_setting('app.hotel_id')::uuid)`. The app connects as a role without `BYPASSRLS` (`hotelflow_app`, `DATABASE_URL`); migrations run as a separate owner role (`MIGRATION_DATABASE_URL`); each transaction sets `app.hotel_id`. The only cross-hotel reads are two `SECURITY DEFINER` functions (hotel by slug for the tenant resolver, user by email for staff login) with a fixed `search_path`, returning only the columns login needs, executable only by `hotelflow_app`.
- **SEC-05** Guest graph has no access to manager tools; manager graph tools are read-only.
- **SEC-06** Passwords hashed with bcrypt/argon2; JWT short-lived; secrets only in environment variables / Azure Key Vault, never in git.
- **SEC-07** Rate limits on public chat endpoints (per IP and per conversation).
- **SEC-08** Phone numbers partly masked in the manager UI lists; transcripts retained 90 days.
- **SEC-09** All agent write actions recorded in `audit_log`.

---

## 11. Frontend (React + Vite + TypeScript)

| Page | Key elements |
|---|---|
| Homepage `/` | Product intro, listed hotels, "Create your hotel" |
| Signup + setup wizard | 1 account (email + password) → 2 hotel basics + slug + timezone → 3 check-in/checkout times → 4 room types (name, capacity, nightly price, description with features, optional photo) → 5 rooms (number, floor, type) → 6 cancellation cutoffs → 7 upload policy PDF + "Missing info" answers from the coverage check → 8 test chat → go live (shows the hotel's link and QR code) |
| Guest chat `/{hotel}` | The guest's only page (no login, no sub-pages). **Desktop:** split screen; left = hotel header + room-type cards (photo, price, capacity, features), right = chat. **Mobile:** full-screen chat with a collapsible room-cards strip at the top. Chat opens with a greeting and starter buttons ("Book a room", "Manage my booking", "Ask a question"); quick-reply chips (yes/no on read-backs); when the agent suggests a room type, its card with photo is shown inside the chat; booking confirmation card with reference |
| Manager portal `/{hotel}/manager` | see §11.1 |

### 11.1 Manager portal
| Tab | Key elements |
|---|---|
| Dashboard | Today's arrivals/departures, occupancy, open alerts (live), today's quick numbers (bookings made by chat, cancellations, hand-offs, pending requests), recent conversations strip (latest summaries with outcome badge: booked / changed / cancelled / info / handed off), "Missing info" banner if coverage items are open, hotel link + QR code |
| Rooms (grid) | One tile per room, grouped by type/floor, with a date picker (default tonight). Colours: green = free, red = booked, grey = out of service; P2 adds yellow = needs cleaning / cleaning. Clicking a booked room opens its booking; clicking a free room offers "mark out of service" |
| Bookings | List/filter, check-in, check-out, cancel |
| Conversations | Summary, outcome, actions (from tool log), transcript |
| Alerts | Open / taken / resolved |
| Rooms & prices | Room types (edit price, capacity, description/features, upload or change photo), "+ Add room type" with its rooms, add/edit individual rooms |
| Documents | Uploaded PDFs, coverage checklist with "Missing info" answers |
| Settings | Check-in/checkout times, cancellation cutoff, max advance days |
| Manager agent | Read-only analytics chat |

Live updates via WebSocket. Styling with a component library (e.g. shadcn/ui + Tailwind).

---

## 12. Tech stack

| Layer | Choice |
|---|---|
| Language | Python 3.11+, TypeScript |
| Backend | FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2 + Alembic |
| Agents | LangGraph (+ Postgres checkpointer) |
| LLM | OpenAI-compatible gateway → Groq / Ollama / Azure OpenAI |
| Embeddings | sentence-transformers, `multilingual-e5-small` |
| Database | PostgreSQL 16 + pgvector + btree_gist |
| Observability | Langfuse (self-hosted) |
| Experiments | MLflow |
| Evals | DeepEval, Ragas, pytest |
| Guardrails | Guardrails AI + Pydantic |
| Scheduler | APScheduler |
| Image storage | Local folder in development; Azure Blob Storage in deployment (room-type photos) |
| Frontend | React, Vite, TypeScript, Tailwind, shadcn/ui |
| Containers | Docker, Docker Compose |
| CI/CD | GitHub Actions |
| Cloud | Azure (Azure for Students): VM or Container Apps + Azure Database for PostgreSQL or Postgres container |

Exact versions are pinned in `pyproject.toml` / `package.json`.

---

## 13. Repository layout

```
hotelflow/                  repo root
├── SPEC.md                 this document
├── CLAUDE.md               instructions for the coding agent
├── .claude/                skills, agents (subagents), settings with hooks
├── .mcp.json               MCP servers (Postgres, GitHub)
├── docker-compose.yml      api, web, db, langfuse, mlflow
├── pyproject.toml          backend package + tooling (uv, ruff, mypy)
├── .github/workflows/      ci.yml (lint, tests, evals), deploy.yml
├── hotelflow/              all backend code, one Python package
│   ├── api/                FastAPI app, routes, auth, tenant resolver
│   ├── agents/             guest_graph.py, manager_graph.py, nodes/, state.py
│   ├── tools/              booking.py, rag.py, alerts.py, analytics.py, context.py
│   ├── llm/                gateway.py, langfuse setup
│   ├── rag/                ingest.py, chunking.py, embed.py, retrieve.py, coverage.py, coverage_questions.yaml
│   ├── guards/             input.py, output.py (named guards/ so it does not shadow the Guardrails AI `guardrails` package)
│   └── db/                 models.py, migrations/, rls.sql, seed/ (2 demo hotels + PDFs)
├── prompts/                versioned prompt fallbacks
├── evals/                  agent_cases.yaml, rag_qa.yaml, run_deepeval.py, run_ragas.py
├── tests/                  unit/, integration/, security/, concurrency/
├── web/                    React app
└── docs/                   architecture, dataset card (P2), test report
```

---

## 14. Configuration (environment variables)

`DATABASE_URL` (app role), `MIGRATION_DATABASE_URL` (owner role, migrations and seed only), `LLM_PROVIDER`, `LLM_MODEL`, `GROQ_API_KEY`, `OLLAMA_BASE_URL`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `EMBEDDING_MODEL`, `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `MLFLOW_TRACKING_URI`, `JWT_SECRET`, `CORS_ORIGINS`, `RATE_LIMIT_PER_MIN`, `PUBLIC_BASE_URL` (for hotel links and QR codes), `MEDIA_STORAGE` (`local` | `azure_blob`), `AZURE_STORAGE_CONNECTION_STRING`. A `.env.example` lists them; `.env` is never committed.

---

## 15. Demo data

Two seeded hotels, each with its own policy/FAQ PDF written for the demo:

| Hotel | Slug | Type | Rooms |
|---|---|---|---|
| Sunrise Inn (city) | `sunrise-inn` | city | 10 Deluxe, 5 Suite |
| Lakeview Retreat (resort) | `lakeview-retreat` | resort | 8 Garden, 6 Lake View, 2 Villa |

Each demo room type has a photo (free stock or generated). Seed also includes past and future bookings so availability, "hotel full", the room grid and manager analytics can be shown. One demo PDF deliberately leaves out a few checklist topics so the coverage check and "Missing info" flow can be demonstrated.

---

## 16. Acceptance criteria (P1)

- **AC-01** A guest books a stay by chat, including with relative dates ("this weekend"); the agent reads back exact dates and price and only saves after "yes".
- **AC-02** 50 concurrent attempts to book the same room for the same dates create exactly one booking.
- **AC-03** Change dates, change room type, extend, and cancel before/after cutoff behave as BR-30–BR-32.
- **AC-04** Policy questions are answered from the PDF with the section named; questions not covered say so.
- **AC-05** Every cross-tenant attempt (prompt, API, direct SQL as the app role) returns nothing from the other hotel.
- **AC-06** Hand-off triggers (BR-40) create an alert visible live in the manager portal.
- **AC-07** Every finished conversation has a summary whose outcome matches the tool log.
- **AC-08** A new hotel goes from signup to a working chat in under 10 minutes.
- **AC-09** Every request is traced in Langfuse with prompt version; at least 3 MLflow experiments logged with eval metrics.
- **AC-10** CI runs lint, unit, security and eval suites on every push; merging to `main` deploys to Azure; the public URL serves both demo hotels.
- **AC-11** Agent eval ≥ 90% pass; Ragas faithfulness ≥ 0.85, context recall ≥ 0.80.
- **AC-12** Uploading a PDF with known gaps flags exactly those checklist items as missing; after the manager answers them, the guest agent answers those questions from the manager FAQ.
- **AC-13** The room grid shows the correct state of every room for any chosen date, and a booking made by chat turns its room red live.

---

## 17. Build plan

| Day | Date | Milestone | Exit check |
|---|---|---|---|
| 0 | Wed 9 – Thu 10 Dec | Planning: SPEC.md, CLAUDE.md, `.claude/` setup, repo skeleton, Docker Compose (db, langfuse, mlflow), CI skeleton, demo PDFs written | `docker compose up` works; CI green on an empty test |
| 1 | Fri 11 Dec | Schema, migrations, RLS, booking engine (availability, pricing, exclusion constraint), seed data | Booking unit + concurrency + RLS tests pass (AC-02, AC-05 SQL part) |
| 2 | Sat 12 Dec | RAG pipeline + coverage check + concierge agent + LLM gateway + Langfuse tracing + Ragas baseline | AC-04, AC-12 (backend); traces visible; first Ragas run in MLflow |
| 3 | Sun 13 Dec | Router + reservation agent + confirm gate + hand-off + guardrails + DeepEval suite | AC-01, AC-03, AC-06 (backend); agent eval running |
| 4 | Mon 14 Dec | FastAPI endpoints, React guest chat, manager portal (dashboard, room grid, missing info), signup wizard, summaries | AC-07, AC-08, AC-12, AC-13 |
| 5 | Tue 15 Dec | LLMOps completion: Langfuse prompt versions, MLflow experiments (model, chunking, single vs multi-agent), eval gates in CI, Docker images, Azure deployment | AC-09, AC-10, AC-11 |
| 6 | Wed 16 Dec | Fixes, then voice; other P2 items only if time remains (service requests + housekeeping first, then ML model) → docs, test report, demo rehearsal, recorded demo backup | All P1 ACs green |
| — | Thu 17 Dec | Submission | — |

Rule: if a day's exit check fails, the next day starts by fixing it. P2/P3 work never starts while a P1 acceptance check is failing.

---

## 18. P2 / P3 summaries (built only after P1)

- **Voice (P2, first after P1):** push-to-talk in the browser → faster-whisper → same guest graph → Piper TTS; English only; call summary as BR-42.
- **Service requests + housekeeping:** verified in-house guest (room + name + phone, active booking) asks for items on the hotel's allowed list → delivery task on `/{hotel}/housekeeping` (WebSocket). Checkout → cleaning task; room `needs_cleaning → cleaning → ready` (shown yellow on the room grid); only `ready` rooms are offered for same-day check-in.
- **Waitlist + no-shows:** waitlist entries matched on cancellation → manager alert; no-show marked 3 h after check-in time; phone flagged after 2 no-shows.
- **Cancellation-risk model:** XGBoost on the public Hotel Booking Demand dataset, nightly bookings only, relative price instead of absolute ADR, 16 app-collectable features; baseline ROC-AUC 0.764 (time split); MLflow registry, DVC data versions, Evidently weekly drift, retraining job, booking simulator for the demo. Score shown as Low/Medium/High to the manager only.
- **Razorpay payment demo (P3):** Razorpay **test mode** only. After a confirmed booking the guest gets an optional "Pay now" link (Razorpay payment link or checkout); the agent never sees or handles card details. A webhook (signature verified) sets `payment_status = paid_online` and notifies the manager portal. Needs a public HTTPS URL, so it runs on the Azure deployment.

---

## 19. Open questions

1. Final LLM model per role (router vs agents) — decided by the §9.3 experiment on Day 5; Groq + Ollama for now.
2. Azure hosting shape (single VM with Docker Compose vs Container Apps) — decide on Day 5 based on student-subscription limits.
3. Self-hosted Langfuse resource use on the Azure VM — fall back to Langfuse Cloud free tier if the VM is too small.
