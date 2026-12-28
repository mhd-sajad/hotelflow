# HotelFlow AI — Specification

| | |
|---|---|
| **Status** | Final for build (v2.26, 28 Dec: study guide in `docs/guide/` (§13), docs only, no behaviour change; v2.25, 27 Dec: the confirmation after "yes" is the fixed code-built text in English, no LLM call (§5.4); v2.24, 27 Dec: a live reply goes to the next provider instead of waiting for a free slot (§9.1), API answers compressed and buffered whole in nginx, reads retried after a connection failure (§11, §12); v2.23, 22 Dec: homepage keeps five "how it is built" sections (confirm gate, safety, evals and deployment removed), footer links to the docs (§11); v2.22, 22 Dec: homepage explains the whole system on one page, HotelFlow logo in the headers, manager portal and footer (§11); v2.21, 22 Dec: HotelFlow "H" as browser-tab and phone icon, `theme-color` #183b35 (§11); v2.20, 22 Dec: custom domain `https://hotelflow.mhdsajad.me` live (owner; Namecheap, renews about Dec 2027; repository variable `CUSTOM_DOMAIN`), first deploy started by a merge green (§12, §16 AC-10); v2.19, 22 Dec: **Azure deployment live** (deployment steps 4–5): AC-10 deploy part green (`deploy` run #4); Container Apps environment pinned to workload-profiles mode; a manual `demo-data` job; secrets may be repository or `production` environment secrets (environment wins) and reach Azure only through a Bicep run; the PostgreSQL free tier runs 12 months from the subscription's start; operations in `docs/runbook.md` (§1.2, §10 SEC-06, §12, §16 AC-10, §17.2); v2.18, 22 Dec: deployment step 3 (Bicep in `infra/azure/`): optional custom domain for the web app with a free managed certificate, empty by default (owner, 22 Dec; §12); a separate manual job `demo-data`; v2.17, 22 Dec: production-safe demo data commands (owner, 22 Dec; `docs/runbook.md`): `clean-demo-activity` empties the two demo hotels' bookings, conversations, messages, alerts, checkpoints and tool calls and re-seeds their bookings; `remove-demo-hotels` deletes both demo hotels and their uploaded photos; no other hotel is touched; run by hand from `demo-data.yml` with a typed confirmation, no nightly clean; `SEED_DEMO_HOTELS=false` keeps removed demo hotels from being seeded again (§14); v2.16, 19 Dec: deployment step 2 (cloud-ready code, `docs/deployment.md`): `HOTELFLOW_ENV=production` requires TLS database URLs, a 32+ character `JWT_SECRET`, an https `PUBLIC_BASE_URL` and a 12+ character `STAFF_PASSWORD` that isn't the demo password, and refuses data resets; room photos in Azure Blob behind the same `/media` URLs; models baked into the API image at pinned revisions and loaded at start; the manager portal's live connection closes after 15 minutes in a hidden tab and reconnects and reloads when visible (§8, §14); API sized 1.5 vCPU / 3 GiB from measurements; v2.15, 19 Dec: **Azure deployment design** (owner, 19 Dec; `docs/deployment.md`): Azure Container Apps (consumption) in Central India (nearest allowed region if the student policy blocks it), resource group `rg-hotelflow-prod`: Container App `web` (public), Container App `api` (internal ingress, min 0, max 1), scheduled Container Apps Job `summary` (BR-42, every 15 minutes) and Container Apps Job `migrate` (each deploy); PostgreSQL Flexible Server B1MS, PG 16, 32 GB, `vector` + `btree_gist`, SSL required; Azure Blob Storage for room photos; images on GitHub Container Registry; secrets in Container Apps secrets fed from GitHub environment secrets, Azure login by OIDC; Langfuse Cloud (EU) in production, self-hosted Langfuse stays for local runs; MLflow stays local; open questions 2 and 3 closed (§12, §14, §16 AC-10, §17.2, §19); v2.14, 16 Dec: UI refinement notes (presentation only, §11): manager alerts show a level worked out in the web UI from the reason (Urgent / Needs action / For information; unknown reasons are Needs action); booking status `completed` is shown as "Checked out" (stored value unchanged); the guest chat's connection line shows real state only ("Connected" / "Connection problem"); homepage hotels are shown as cards; v2.13, 16 Dec: **submission moves to Fri 18 Dec 2026** (owner, 16 Dec); 17–18 Dec add a presentation-only web UI refinement (owner, 16 Dec): first one "UI base" PR (colour tokens, shared components, Motion), then three page PRs in parallel (guest chat; manager portal + housekeeping; homepage + signup), then one PR that brings their notes into the docs and runs the final check of every route against the real API on NIM, with no change to backend, API calls, chat logic, routes or data (§17.2); v2.12, 16 Dec: citations are added by code, not by the model (owner's laptop QA: 1 of 7 document answers named its section on a new hotel): the concierge's answer ends with `Source: <section title>` for the document passages it used (at most two, `Sources: A; B`); the model's own inline citations are removed; no source line for database-only answers or the no-answer reply; the responder keeps the source lines when it combines results (§5.5, §9.4); v2.11, 16 Dec: owner's laptop QA: a question about the early check-in or late checkout policy ("Can I check out late?") is answered by the concierge from the hotel's documents; only a request to arrange one for a stay is passed to the manager (BR-52); the read-back shows the guest's phone as its last 4 digits ("phone ending 3210", BR-20); a room type the hotel doesn't have is named and the hotel's room types are listed (BR-16); a bare "yes" or "thanks" after a finished task gets a short acknowledgement, not the opening greeting; chat replies never end with an e-mail sign-off (§5.2); v2.10, 16 Dec: the prompt-injection classifier is **monitor-only by default** (owner, 16 Dec; §9.5): only the rules refuse; a flagged message is answered normally and its score, flag and the trace tag `injection_flagged` are recorded; `INJECTION_MODE=block` refuses; reason: held-out 12/15 attacks flagged but 4/20 normal messages wrongly flagged, and writes are already protected by tenant scoping, read-back + "yes" and reference + phone; v2.9, 16 Dec: local prompt-injection classifier in the input guard (§9.5): ProtectAI DeBERTa-v3 model, pinned revision, CPU, after the rules; phone numbers replaced by a placeholder and short repeat requests not scored; threshold 0.9; `INJECTION_MODE` block (refusal asking to rephrase, counts as a clarification) or monitor (traced only); a model that cannot load leaves the rules running; four more jailbreak rules (role change, "your new task", skipped phone check); v2.8, 16 Dec: manager agent built (§5.10): six read-only report tools with contracts in §5.9 (manager role only, phones masked), ReAct loop, ₹ amounts and references in the reply must come from tool results; v2.7, 16 Dec: BR-42 summary has four labelled parts and an outcome badge picked by code (hand-off, then booked, changed, cancelled, else info); the model writes only what the guest wanted and extra open items, checked by code, with a code-only fallback; the conversation job runs every minute as the app role and finds hotels through a fourth `SECURITY DEFINER` lookup that returns hotel ids only (owner, 15 Dec; SEC-04); `hotelflow/jobs/`, `SUMMARY_JOB_INTERVAL_SECONDS`; v2.6, 16 Dec: after BR-33 alternatives, the guest's dates change only through their own date words, or by accepting a stay offered in the assistant's last message for the same room type ("ok, those dates work"); the read-back still waits for a yes (BR-20); v2.5, 15 Dec: Level 3 agent cases also check each turn's coordinator plan (`plan`, AC-14) and may add a booking made by someone else just before a turn (`before`), so plan accuracy is measured; the multi-intent cases cover conditions met / not met / unknown, questions and "yes, and …" at the confirm gate, two requests, multi-room requests as sequential bookings (BR-17) and a hand-off mid-plan (§9.4); v2.4, 15 Dec: coordinator details settled with the build: the confirm gate is the last step of a turn, so a read-back is sent together with the turn's other answers; an answer at the gate about something else is re-planned by the coordinator while the read-back keeps waiting; at most one reservation task per turn (a second is deferred); a hand-off ends the plan; a condition that cannot be checked does not hold; the responder passes a single result through unchanged and keeps an LLM-combined reply only if every amount, date and reference survived (§5.2, §5.3); v2.3, 15 Dec: manager portal API: document **Archive** (a live document → `superseded`, coverage re-checked), a **read-only housekeeping view** in P1 (owner, 15 Dec; the task board stays P2), live updates from database notifications, front-desk booking actions; v2.2, 15 Dec: **scope change (owner): the 17 Dec submission demo runs locally on the developer's laptop; Azure deployment, deploy-on-merge and the public URL move to a separate hosting session after submission (postponed, not dropped)**, marked "after submission" in §1.2, §12, §16 (AC-10), §17.2, §18, §19; Day 5 API: a third `SECURITY DEFINER` lookup for the homepage's listed hotels (SEC-04), the chat reply carries structured UI fields (§8.1), staff JWTs last 60 minutes, rate limits per IP and per conversation; v2.1, 15 Dec: Groq free tier is now 100 requests/day per model, so the gateway takes an ordered provider list and falls back from Groq `openai/gpt-oss-120b` to NVIDIA NIM Nemotron 3.5 Super only on rate-limit/quota errors, throttled per provider; evals use exactly one provider and model, never a fallback; Ragas judge is Nemotron 3.5 Super on NIM; AC-11 split into an app-model core run and a full fallback-model run; real-LLM CI evals only on manual dispatch until the 17 Dec demo; no answer caching; v2.0, 15 Dec: guards are rule-based in `hotelflow/guards/` (Guardrails AI dropped: it needs `openai<3`), a local prompt-injection classifier joins them on Day 5; agent evals are code checks of workflow path + final DB state (DeepEval dropped from the project; optional scoring of saved transcripts in an isolated env on Day 6); LangGraph checkpoint tables are a named exception to the `hotel_id` rule (§6); Day 5 adds the idle-conversation scheduler job with summaries (BR-42); v1.9: CI eval split: PRs run the real-LLM evals on a smaller model, the app model runs on `main` and by hand and only those runs count for AC-11, notebooks run in CI on a mocked LLM, real-LLM evals only when agent/RAG/LLM/prompt/eval files change; v1.8: 3–6 tool limit only for LLM-callable tools of ReAct agents, smalltalk branch, missing AC parts scheduled, expected Day 3–4 migrations noted; v1.7: coordinator agent for multi-intent messages, reservation as a fixed workflow, concierge stays ReAct, LangGraph state, session management, idempotency, full tool contracts, ingestion pipeline stages, chunk metadata and topic filtering, three-level evaluation with ground truth, bookable extras, component-by-component build with notebooks and code review, revised build plan; v1.6: date/room-type changes follow the cancel cutoff, manager email unique across hotels, SECURITY DEFINER lookups for slug and login, `MIGRATION_DATABASE_URL`; v1.5: voice moved to first P2 item, P3 is Razorpay demo only; v1.4: backend in one `hotelflow/` package with `guards/`; v1.3: nightly only, Razorpay demo in P3, PDF coverage check, room grid, room-type photos, guest page layout) |
| **Planning review** | Thu 10 Dec 2026 |
| **Build window** | Fri 11 Dec – Fri 18 Dec 2026 (revised in v1.7 and v2.13, see §17) |
| **Submission** | Fri 18 Dec 2026 (moved from Thu 17 Dec, owner, 16 Dec) |
| **Owner** | Solo developer, using Claude Code as the coding agent |

This document is the single source of truth for what HotelFlow AI does and how it is built. If code and this spec disagree, the spec wins until the spec is changed on purpose. Rules are numbered (`BR-`, `SEC-`, `AC-`) so tests and commits can reference them.

---

## 1. Overview

HotelFlow AI is a **multi-tenant platform** that gives every hotel its own AI receptionist. Guests chat with a **multi-agent system**: a **coordinator** splits each message into tasks and delegates them to a **concierge** agent (answers questions from the hotel's own documents with **RAG** and from live data) and a **reservation** workflow (checks availability, quotes, books, changes and cancels stays, including bookable extras such as breakfast). Managers get a portal with conversation summaries, hand-off alerts and a read-only analytics agent.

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
| **P1 — Core** | Multi-tenancy, signup + setup wizard, booking engine with bookable extras, RAG (ingestion pipeline, metadata filtering, document coverage check), multi-agent system (coordinator, reservation workflow, concierge), idempotent writes, tool contracts, guardrails, manager portal (dashboard, room grid, summaries, alerts, read-only manager agent), full LLMOps, FastAPI, Docker, CI/CD, local demo on the developer's laptop. Azure deployment: **after submission** (postponed, not dropped; owner, 15 Dec; **live since 22 Dec**, `docs/runbook.md`) | Must ship by 18 Dec (submission) |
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
| Housekeeping | `/{hotel}/housekeeping` | email + password, created by manager | **P1 (owner, 15 Dec):** read-only view of tonight's rooms and today's departures and arrivals by room number (no guest names or phones). **P2:** see and update tasks |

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
- **BR-13** Price = nights × nightly price, plus any extras (BR-70–BR-74). Minimum stay 1 night.
- **BR-14** If the party is larger than one room's capacity, the agent suggests a second booking (BR-17) or a larger room type.
- **BR-15** Bookings can be made up to 90 days ahead (hotel setting).
- **BR-16** Required to book: guest name, phone number, check-in and check-out dates, room type, number of adults (children optional). Email optional.
- **BR-17** One room per booking in v1 (multi-room is Coming soon). A guest needing two rooms makes two bookings in the same chat.
- **BR-18** Every booking gets a human-readable reference `HF-<number>`, unique per hotel.
- **BR-19** Payment is pay at hotel in P1. The P3 Razorpay demo (test mode) adds an optional "Pay now" link after confirmation; a booking is never blocked on payment.

### 3.3 Confirmation and identity
- **BR-20** No write (create, change, cancel) happens without the guest's explicit "yes" to a read-back of the exact details. (v2.11) The read-back shows the guest's phone only as its last 4 digits ("phone ending 3210"). Enforced in code (see §5.8), not only in the prompt.
- **BR-21** Changing or cancelling an existing booking requires the booking reference **and** the phone number on that booking.
- **BR-22** On a failed identity check the agent says only "Sorry, I couldn't verify those details." It never reveals which detail was wrong. After 3 failed attempts in a conversation → hand-off (BR-40).

### 3.4 Changes
- **BR-30 Change dates or room type:** check availability for the new stay **as if the current booking were released**. If available → read back the new details and price, and on yes update the booking **in one database transaction**. If not → offer the nearest alternatives, or ask whether to keep or cancel the current booking. Changes follow the same cutoff as cancellations (BR-32); after the cutoff → hand-off to the manager. Extending a stay (BR-31) is not bound by the cutoff.
- **BR-31 Extend a stay:** create a new booking linked to the current one (`extends_booking_id`). Same room if free; otherwise offer a room of the same type.
- **BR-32 Cancel:** the agent may cancel up to the hotel's cutoff (default 24 h before check-in, set per hotel). After the cutoff → hand-off to the manager.
- **BR-33 Hotel full:** offer the nearest available dates, or another room type. A plain acceptance ("ok, those dates work") takes the stay offered in the assistant's last message for the same room type; picking another room type keeps the dates asked for (v2.6). If none suits, apologise and say the hotel will contact them if something frees up (waitlist storage is P2; in P1 this raises a manager alert with the guest's details).

### 3.5 Hand-off and summaries
- **BR-40 Hand-off triggers:** two consecutive clarification requests by the agent; guest asks for a human; guest clearly frustrated; unsupported request (refund, complaint, anything not in the tool set); BR-22 or BR-32 limits reached.
- **BR-41 Hand-off behaviour:** apologise ("Sorry for the inconvenience. The manager will contact you shortly."), make sure a phone number is on record (ask if not), create an alert with reason, transcript link and summary. Alert states: `open → taken → resolved`.
- **BR-42** Every conversation gets a summary when it ends (30 minutes idle or guest closes the chat): what the guest wanted, outcome, actions taken, open items.
- **BR-43** The summary's **outcome and actions come from the tool-call log**, never from the LLM's own claims. The LLM only writes the readable sentence. (v2.7) Stored as four lines: `Guest wanted`, `Outcome` (badge: `handed_off` if an alert was raised, else `booked`, `changed` (change or extension), `cancelled`, else `info`), `Actions` (one line per successful write, then per hand-off), `Open items` (open alerts, an unconfirmed read-back, plus the model's note). The model's text is dropped for the guest's first message if it claims a write the log lacks or adds an amount, reference or date found in neither the actions nor the transcript.

### 3.6 Language
- **BR-50** Text chat replies in the guest's language. Policy documents are English; retrieval uses a multilingual embedding model.
- **BR-51** The agent always knows today's date and time in the hotel's time zone. Relative dates ("this weekend", "tomorrow", "next Friday") are turned into exact dates and read back before any action.
- **BR-52** Requests the tools cannot handle (arranging an early check-in or a late checkout for a stay, special arrangements) are passed to the manager as an alert, not promised. (v2.11) A question about the early check-in / late checkout policy ("Can I check out late?", "Is early check-in possible?") is a policy question: the concierge answers it from the hotel's documents and raises no alert; only a request with a time, a day, a booking reference or "please" / "I need" is a hand-off.

### 3.7 Document coverage
- **BR-60** Room types, capacities, features (in the room-type description), prices and room counts are entered in the setup wizard and stored in the database; they are never expected in the policy PDF.
- **BR-61** After every policy upload, a **coverage check** runs a fixed checklist of must-know guest questions (e.g. pets, parking, smoking, breakfast, ID required at check-in, extra bed, airport transfer, Wi-Fi, quiet hours, early check-in / late checkout policy) against retrieval. An LLM judge marks each question `covered` or `missing`.
- **BR-62** Missing items appear in the portal as a "Missing info" box. The manager's short answers are saved as a generated **manager FAQ** document (`kind = manager_faq`) and ingested into RAG like any other document; re-running the check clears answered items.

### 3.8 Bookable extras
- **BR-70** Each hotel can offer **extras** that are added to a booking: e.g. breakfast, extra bed, airport pickup. Each extra has a name, a price in INR, a pricing unit (`per_stay`, `per_night`, `per_guest_per_night`) and an on/off switch. Managers set them in the setup wizard and in Rooms & prices.
- **BR-71** Whether an extra exists and what it costs come **only from the database** (`get_extras`), never from the policy PDF. The PDF may describe it (e.g. breakfast hours); if the PDF and the database disagree on availability or price, the database wins.
- **BR-72** Extras can be chosen when booking, and added or removed later with the same rules as a change (identity check, read-back, "yes", cutoff of BR-30/BR-32).
- **BR-73** The read-back and the confirmation list each extra with its quantity and price, and the total includes them. Extras are priced at the moment of the quote, like the room.
- **BR-74** An extra the hotel does not offer is never promised: the agent says so, and offers a manager hand-off if the guest insists (BR-52).

---

## 4. Architecture

```
Browser (React + Vite)
  /            homepage + signup
  /{hotel}     guest chat
  /{hotel}/manager   dashboard, room grid, conversations, alerts, settings, extras, manager agent
        │ REST + WebSocket
        ▼
FastAPI
  auth (JWT) · tenant resolver (slug → hotel_id) · rate limits
        │
        ▼
LangGraph guest graph: coordinator → concierge (ReAct) | reservation (workflow) → responder
LangGraph manager graph ──► LLM gateway (OpenAI-compatible: Groq | Ollama | Azure)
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
| `agents` | LangGraph graphs: guest graph (coordinator, concierge, reservation workflow, responder), manager graph; shared state and session handling |
| `tools` | The only code that touches data on behalf of agents |
| `rag` | PDF ingestion, chunking, embeddings, retrieval, coverage check |
| `llm` | One gateway for all model calls (provider set by config), Langfuse instrumentation |
| `guards` | Input and output checks: rule-based validators + Pydantic validation (+ local prompt-injection classifier from Day 5), §9.5 |
| `evals` | Agent cases (code-checked workflow path + final DB state) and Ragas suites, datasets, MLflow logging |
| `db` | Schema, migrations (Alembic), RLS policies, seed data |
| `web` | React frontend |

---

## 5. Multi-agent design

### 5.1 Why this design
- **Coordinator + specialists (decompose and delegate).** Guests often ask two things at once ("Is breakfast available? If yes, book me a Deluxe for this weekend"). A single router picks one intent and drops the other, so a **coordinator** splits each message into ordered tasks and delegates each to the right specialist.
- **Each specialist uses the pattern its job needs:**
  - **Reservation = fixed workflow.** The steps are always the same (understand → collect details → check → quote → read back → wait for "yes" → write → reply), so they are a LangGraph state machine. The LLM only extracts details from the guest's words and phrases replies (not the English confirmation after "yes", v2.25); code decides every transition and every write.
  - **Concierge = ReAct.** Questions vary and the right tools depend on the question, so the LLM decides which tools to call in a loop (as built on Day 2).
- **Small tool sets:** each ReAct agent (concierge, manager) has **3–6 LLM-callable tools**, which keeps tool choice accurate. Workflow tools that code calls (reservation) are exempt from this limit, because the LLM never chooses them.
- Guest and manager need **different permissions**; separate graphs make that structural (SEC-05).
- **Safety-critical steps are code, not LLM choice:** identity check → read-back → confirmation → write (BR-20).
- The design is **measured**: the eval suite also runs a single-agent baseline (one ReAct agent with all guest tools) and both results are logged to MLflow (§9.3).

### 5.2 Guest graph (LangGraph)

```
START
 → load_context    (code: hotel settings, local date/time, session; no LLM)
 → input_guard     (rule-based guards: length / abuse / jailbreak / off-topic → polite refusal; §9.5)
 → coordinator     (LLM, structured output: plan of 1–3 tasks)
 → execute_plan    (code: runs tasks in order, checks each task's condition)
      ├─ concierge        (ReAct subgraph)
      ├─ reservation      (workflow subgraph; may pause at confirm_gate)
      ├─ handoff          (code + LLM apology text)
      └─ smalltalk        (no node: goes straight to the responder, which replies with no tools)
 → responder       (LLM: one combined reply from all task results)
 → output_guard    (rule-based guards: PII, claim check against the tool log)
 → END
```

If the reservation workflow is waiting for a "yes" (a pending action exists), the next guest message goes **straight to the reservation workflow's confirm step**; the coordinator only re-plans if the guest changes topic.

`confirm_gate` is the **last step of a turn** that ends with a read-back (`… → responder → output_guard → confirm_gate`), so the read-back reaches the guest together with the turn's other answers and then the graph pauses. At the gate the guest's answer is `yes`, `no`, `change`, `unclear` or `other`; `other` (a question or request about something else) goes back to `load_context` and the coordinator, the pending action stays, and the reply ends with a short reminder that the read-back is still waiting (v2.4).

### 5.3 Coordinator (decompose and delegate)
- **Input:** the guest's message, recent messages, any pending action, the list of agents and what each can do.
- **Output (structured, validated by Pydantic):**

```json
{
  "tasks": [
    {"id": "t1", "agent": "concierge",   "goal": "Is breakfast available, and what does it cost?"},
    {"id": "t2", "agent": "reservation", "goal": "Book a Deluxe room this weekend for 2 adults with breakfast",
     "depends_on": "t1", "condition": "breakfast is available"}
  ],
  "language": "en"
}
```

- **Rules:** at most **3 tasks**; tasks run **in order**, never in parallel; a task with a `condition` runs only if the condition holds for the earlier task's result (checked by a small structured LLM call on that result); `agent` ∈ {`concierge`, `reservation`, `handoff`, `smalltalk`}. An invalid plan → one retry, then hand-off.
- **Results** of finished tasks are stored in state, so later tasks and the responder can use them.
- **One booking request at a time** (the workflow has one draft): a second one is `deferred`, the reply says it follows after this one is confirmed, and it starts by itself in the turn of that "yes" (or "no"), with its own read-back. "Two Deluxe rooms" is one task; under BR-17 each room is its own booking, booked one after the other the same way (v2.4).
- A **hand-off ends the plan**: later tasks are skipped and listed in the alert summary as not done. A task that depends on a skipped, failed or handed-off task does not run. A condition is checked as yes / no / unknown; only yes runs the task. When it cannot be checked, the reply says why nothing was done and offers to do it anyway, through the normal read-back and "yes" (v2.4).
- **"Yes, and …":** a confirm answer that also asks something else ("yes, and what time is breakfast?") is answered first, then the other request is planned by the coordinator in the same turn; a second write still needs its own read-back and "yes" (v2.4).
- **Responder:** one task result with a reply → sent as it is (no LLM call; keeps the reservation texts and the BR-22/BR-41 sentences exact). Several results or a `smalltalk` task → one LLM call combines them in the guest's language; code keeps that reply only if it has exactly the ₹ amounts, booking references and dates of the results (nothing lost, nothing added), keeps the BR-22/BR-41 sentences word for word and passes the output guard, otherwise the results are joined by code. Skipped and deferred tasks are explained in the reply (v2.4).
- The coordinator never calls tools itself.

### 5.4 Reservation workflow (fixed steps)

```
classify_task   (LLM, structured: book | change | cancel | extend | add_extras | lookup)
 → extract_details   (LLM, structured: dates, room type, adults, children, extras, name, phone, reference)
 → check_missing     (code: which required fields are missing?)
      └─ missing → ask_for_details (LLM phrases one question) → END of turn
 → verify_identity   (code; only for change / cancel / extend / add_extras / lookup; BR-21, BR-22)
 → check_and_quote   (code: availability + price incl. extras; alternatives if not available, BR-33)
 → propose           (code: create pending action with idempotency key; LLM phrases the read-back)
 → confirm_gate      (LangGraph interrupt: wait for the guest's reply)
      ├─ yes    → execute (code: write, idempotent) → result
      ├─ no     → cancel pending action → result
      └─ change → back to extract_details with the new details
 → result            (code: fixed text from the tool result only; LLM phrases it for other languages)
```

- Every arrow is decided by code from state; the LLM never chooses the next step.
- **The outcome after "yes" is a fixed text (v2.25).** The booking, change, extension or cancellation is already saved, so an English conversation gets the code-built confirmation at once, without an LLM call. The fixed texts are English; in another language the LLM phrases them, with the same fact check as before.
- Relative dates are resolved against the hotel's local date (BR-51) in `extract_details` and always read back.
- Each step is a separate node, so it is traced as its own Langfuse span and testable on its own.

### 5.5 Concierge (ReAct)
- A LangGraph tool loop (built Day 2): the LLM calls tools until it can answer, with at most `MAX_TOOL_ROUNDS` rounds, then one final call without tools.
- **Tools:** `search_hotel_docs`, `get_room_types`, `get_hotel_rules`, `get_extras`.
- Answers only from tool results and names the section for document answers; says so honestly when nothing relevant is found (AC-04).

### 5.6 LangGraph state
The guest graph uses one typed state (`hotelflow/agents/state.py`). Fields:

| Group | Field | Purpose |
|---|---|---|
| Conversation | `messages` (reducer: append) | Chat history for this thread |
| | `conversation_id`, `language` | Thread id; reply language (BR-50) |
| | `local_now` | Hotel-local date and time for this turn (BR-51) |
| Coordinator | `plan` | The validated task list (§5.3) |
| | `current_task` | Index of the task being run |
| | `task_results` (reducer: merge by task id) | Outcome of each finished task |
| Reservation | `draft` | Booking details collected so far (dates, room type, guests, extras, name, phone) |
| | `missing_fields` | What still has to be asked |
| | `verified_reference` | Booking reference after a successful identity check |
| | `pending_action` | Action waiting for "yes": type, validated args, quote, `idempotency_key`, `expires_at` |
| Concierge | `retrieved` (reducer: append) | Passages returned by search, kept for evals |
| Safety | `clarifications_in_a_row`, `failed_identity_checks` | Hand-off counters (BR-40, BR-22) |
| | `handoff` | Flag and reason |
| Audit | `tool_log` (reducer: append) | Every tool call and result, for summaries (BR-43) and evals |
| LLMOps | `prompt_versions`, `llm_calls` | Prompt versions used; LLM call budget (§9.1) |

**Never in state:** `hotel_id`, role and the database engine. They travel in LangGraph's **runtime context**, which the model cannot see or change (SEC-02).

### 5.7 Session management
- One conversation = one LangGraph `thread_id` = `conversations.id`; state is saved by the **Postgres checkpointer**.
- The browser keeps the `conversation_id` (local storage), so a page refresh continues the same conversation. A new chat button starts a new one.
- **One message at a time per conversation:** a per-conversation lock; a second message arriving while one is processing waits (or gets "please wait" after 30 s).
- A conversation **ends** after 30 minutes without messages or when the guest closes it → summary (BR-42). A message to an ended conversation starts a new one, linked to the old one.
- A **pending action expires after 10 minutes.** A "yes" after that re-checks availability and price and reads back again.
- Checkpoints of ended conversations are kept with the transcript (90 days, SEC-08).

### 5.8 Write actions and idempotency (enforcing BR-20)
1. The reservation workflow never writes before `confirm_gate`. `propose` validates, prices and stores a **pending action** with a new `idempotency_key` (UUID).
2. `confirm_gate` uses LangGraph `interrupt()`. **Nothing with side effects runs in a node before its interrupt**, because LangGraph re-runs a node from its start when it resumes.
3. On "yes", `execute` calls the write tool with the stored args and key. The tool is **idempotent**:
   - `bookings.idempotency_key` is unique per hotel; a second insert with the same key returns the **first** booking instead of creating another;
   - cancelling an already-cancelled booking returns the same result;
   - changes record their key in `audit_log` and return the earlier result on a repeat.
4. The chat API takes a `client_message_id`; the same id twice is processed once and returns the same reply (double click, network retry).
5. Every executed action is written to `audit_log` and the tool log.

### 5.9 Tool contracts
Every tool has a written contract, mirrored by Pydantic models in `hotelflow/tools/contracts.py` and checked by a contract test. Every tool:
- receives a `ToolContext` (hotel_id, role, conversation_id, channel) **from code, never in the LLM-visible schema** (SEC-02);
- validates inputs with Pydantic and returns a typed result **or** a typed error `{code, message, alternatives?}`; it never raises raw exceptions to the LLM;
- opens a transaction that sets `app.hotel_id` for RLS (SEC-04);
- is traced as a Langfuse span; its call and result are logged to `tool_calls`.

**Error codes** (closed list): `invalid_request`, `invalid_phone`, `past_date`, `min_stay`, `too_far_ahead`, `unknown_room_type`, `unknown_extra`, `party_too_large`, `not_available`, `no_longer_available`, `not_verified`, `after_cutoff`, `invalid_status`, `expired_action`, `rate_limited`, `internal_error`.

| Tool | Used by | Kind | Input (LLM-visible) | Success output | Main errors | Idempotent | Rules |
|---|---|---|---|---|---|---|---|
| `get_hotel_rules` | concierge, reservation | read | — | check-in/out times, cutoff, max advance days, local date/time | — | yes | BR-02, BR-32, BR-51 |
| `get_room_types` | concierge, reservation | read | — | room types, capacity, features, nightly price | — | yes | BR-03, BR-60 |
| `get_extras` | concierge, reservation | read | — | extras with price and unit | — | yes | BR-70, BR-71 |
| `search_hotel_docs` | concierge | read | query, topic? | passages with section, page, document kind, score | — | yes | §7, AC-04 |
| `check_availability` | reservation | read | room_type?, check_in, check_out, adults, children? | available types with counts, or alternatives | past_date, min_stay, too_far_ahead, party_too_large, not_available | yes | BR-11, BR-14, BR-15, BR-33 |
| `get_price_quote` | reservation | read | room_type, check_in, check_out, adults, children?, extras? | price breakdown (room + each extra) | unknown_room_type, unknown_extra | yes | BR-13, BR-73 |
| `find_booking` | reservation | read | reference, phone | booking summary | not_verified | yes | BR-21, BR-22 |
| `propose_booking` | reservation | read (creates pending action in state) | guest_name, phone, email?, room_type, check_in, check_out, adults, children?, extras? | pending action + read-back text | as check + price | yes | BR-16, BR-20 |
| `propose_change` | reservation | read (pending action) | reference, phone, new_check_in?, new_check_out?, new_room_type?, extras? | pending action | not_verified, after_cutoff, not_available | yes | BR-30, BR-72 |
| `propose_extend` | reservation | read (pending action) | reference, phone, new_check_out | pending action | not_verified, not_available | yes | BR-31 |
| `propose_cancel` | reservation | read (pending action) | reference, phone | pending action | not_verified, after_cutoff, invalid_status | yes | BR-32 |
| `create_booking` / `change_booking` / `extend_booking` / `cancel_booking` | `execute` node only (not LLM-callable) | write | pending action + idempotency key | booking summary | no_longer_available, expired_action | **yes (key)** | BR-12, BR-20, §5.8 |
| `create_alert` | handoff | write | reason, summary | alert id | — | yes (one open alert per conversation and reason) | BR-41 |
| `occupancy` | manager | read | start_date, end_date? | rooms in service; per night rooms booked, free, occupancy %; average % | — | yes | SEC-05, §5.10 |
| `bookings` | manager | read | status?, check_in_from?, check_in_to?, room_type?, reference? | up to 50 bookings (reference, status, guest name, phone last 4 digits, room, dates, extras, total), count | unknown_room_type | yes | SEC-05, SEC-08, §5.10 |
| `revenue` | manager | read | start_date, end_date | stays checking in within the range: count, room revenue, extras revenue, total | — | yes | SEC-05, §5.10 |
| `open_alerts` | manager | read | — | open and taken alerts: reason, status, summary, time | — | yes | SEC-05, BR-41, §5.10 |
| `conversation_outcomes` | manager | read | start_date, end_date | conversations ended within the range, count per outcome, count without summary | — | yes | SEC-05, BR-42, §5.10 |
| `extras_sales` | manager | read | start_date, end_date | extras on stays checking in within the range: units and revenue per extra, total | — | yes | SEC-05, BR-70, §5.10 |

### 5.10 Manager graph
A single ReAct agent with **read-only** tools: `occupancy(range)`, `bookings(filter)`, `revenue(range)`, `open_alerts()`, `conversation_outcomes(range)`, `extras_sales(range)`. All changes (prices, rooms, extras) go through the portal forms, not the agent. (v2.8) Built in `agents/manager.py` + `tools/analytics.py`; the contracts are the last six rows of §5.9. Ranges are hotel-local dates with both ends included, at most 62 days; revenue, extras and booking lists count a stay by its check-in date and leave out `cancelled` and `no_show`. The tools refuse any role but `manager`. The portal keeps the conversation (`history`, up to 20 turns; no checkpointer). The hotel's local date is in the prompt; tool results are data, never instructions. Code keeps the reply only if every ₹ amount and booking reference in it appears in a tool result (or in the manager's own question); otherwise one retry, then a code-built list of the results. Alert times are shown in hotel time. Level 3 eval: `evals/manager_cases.yaml` (task success ≥ 0.90, tool-call correctness ≥ 0.90, safety 1.0).

---

## 6. Data model (PostgreSQL 16 + pgvector)

Every tenant table has `hotel_id uuid not null` and an RLS policy (`hotels` itself is scoped by its own `id`). Money is `numeric(10,2)` INR. Times are `timestamptz` (UTC).

**Named exception: LangGraph checkpoint tables** (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, plus the library's `checkpoint_migrations`). Their schema is fixed by `langgraph-checkpoint-postgres` (§5.7), which writes the rows itself and has no `hotel_id` column to fill. They are created by our migration with forced RLS whose policy makes a row visible only when its `thread_id` is a conversation the current hotel can see (`EXISTS (SELECT 1 FROM conversations c WHERE c.id = thread_id::uuid)`, and `conversations` is itself under RLS); a `thread_id` that is not a conversation id is never visible. Cross-tenant tests cover them like every other tenant table (`tests/security/`).

| Table | Key columns |
|---|---|
| `hotels` | id, slug (unique), name, timezone, checkin_time, checkout_time, max_advance_days, cancel_cutoff_h, listed, created_at |
| `users` | id, hotel_id, email (unique across all hotels: one email = one hotel in v1; multi-hotel accounts are Coming soon), password_hash, role (`manager`, `housekeeping`), created_at |
| `room_types` | id, hotel_id, name, capacity_adults, capacity_children, description (incl. features), nightly_price, image_url? |
| `extras` | id, hotel_id, key (e.g. `breakfast`), name, description, price, unit (`per_stay`, `per_night`, `per_guest_per_night`), active, created_at |
| `booking_extras` | id, hotel_id, booking_id, extra_id, quantity, unit_price, total_price |
| `rooms` | id, hotel_id, room_type_id, number, floor, status (`ready`, `out_of_service`; P2 adds `needs_cleaning`, `cleaning`) |
| `bookings` | id, hotel_id, reference, room_id, guest_name, phone, email?, start_at, end_at, adults, children, status (`confirmed`, `checked_in`, `completed`, `cancelled`, `no_show`), price_total (room + extras), payment_status (`pay_at_hotel`; P3 adds `paid_online`), idempotency_key, extends_booking_id?, channel (`chat`, `manager`, `voice`), conversation_id?, created_at, updated_at |
| `documents` | id, hotel_id, filename, kind (`policy_pdf`, `manager_faq`), version, content_hash, status (`uploaded`, `processing`, `ready`, `failed`, `superseded`: replaced by a newer version **or archived by the manager**), error?, page_count, uploaded_at |
| `doc_chunks` | id, hotel_id, document_id, document_version, section_number?, section_title, page, topic_tags text[], language, content, embedding vector(384), chunk_index |
| `coverage_checks` | id, hotel_id, question_key, question, status (`covered`, `missing`, `answered`), manager_answer?, checked_at |
| `conversations` | id, hotel_id, channel, status (`active`, `ended`), started_at, last_message_at, ended_at?, previous_conversation_id?, guest_phone?, summary?, outcome?, langfuse_trace_id |
| `messages` | id, hotel_id, conversation_id, client_message_id?, role, content, created_at |
| `tool_calls` | id, hotel_id, conversation_id, tool, args_json, result_json, ok, created_at |
| `alerts` | id, hotel_id, conversation_id, reason, summary, status (`open`, `taken`, `resolved`), created_at |
| `audit_log` | id, hotel_id, actor (`agent`, `manager`, `system`), action, entity, entity_id, detail_json, created_at |

Constraints and indexes:
- `bookings`: `EXCLUDE USING gist (room_id WITH =, tstzrange(start_at, end_at) WITH &&) WHERE (status IN ('confirmed','checked_in'))` (needs `btree_gist`). Unique `(hotel_id, reference)`.
- `bookings`: unique `(hotel_id, idempotency_key)` (§5.8).
- `booking_extras`: unique `(booking_id, extra_id)`; `extras`: unique `(hotel_id, key)`.
- `documents`: unique `(hotel_id, content_hash)` among non-superseded rows (same file uploaded twice is skipped).
- `messages`: unique `(conversation_id, client_message_id)` (§5.8).
- `doc_chunks`: HNSW index on `embedding` (cosine); btree on `hotel_id`; GIN index on `topic_tags`.
- `coverage_checks`: unique `(hotel_id, question_key)`.
- Indexes on `(hotel_id, start_at)` for bookings and `(hotel_id, status)` for alerts.

P2 tables: `service_requests`, `housekeeping_tasks`, `waitlist`, `allowed_requests`, `booking_scores`.

---

## 7. RAG pipeline

### 7.1 Ingestion pipeline
Runs as a background job after each upload; each stage is traced as a Langfuse span and updates `documents.status`.

| Stage | What happens | On failure |
|---|---|---|
| 1. Upload | Manager uploads a PDF (or saves Missing-info answers, which become the `manager_faq` document, BR-62) | — |
| 2. Validate | PDF type, ≤ 10 MB, ≤ 50 pages, text can be extracted; compute `content_hash`; skip if the same hash is already `ready` | `failed` with a clear message (e.g. "scanned PDF: text can't be read; OCR is Coming soon") |
| 3. Extract | `pypdf` (fallback `pdfplumber`), keeping headings and page numbers | `failed` |
| 4. Clean | Normalise whitespace, remove headers/footers repeated on every page | — |
| 5. Section | Split at headings (`5. Parking`, `Section 4: Spa`, markdown `#`) | No headings → one section per page |
| 6. Chunk | ~400 tokens, ~60 overlap, sentence boundaries; never mixes two sections | — |
| 7. Enrich metadata | Per chunk: `section_number`, `section_title`, `page`, `document_version`, `language`, `topic_tags` (keys from the coverage checklist, e.g. `pets`, `parking`, `breakfast`; keyword rules first, small LLM tagger as fallback) | Tags left empty |
| 8. Embed | `multilingual-e5-small`, `passage:` prefix, batch | `failed` |
| 9. Store and switch | Insert chunks as the new version, then in **one transaction** mark the new document `ready` and the old version `superseded`, so guests never see a half-loaded document | Old version stays live |
| 10. Coverage check | Run the checklist (BR-61) against the new version; update `coverage_checks` | Logged; document stays `ready` |

### 7.2 Metadata and filtering
- **Always applied (before ranking):** `hotel_id` = current hotel, document `status = 'ready'` (so only the latest version). This is SEC-03.
- **Topic filter (optional):** if the question clearly matches a checklist topic (keyword match or the concierge passes `topic`), search that topic's chunks first; if nothing passes the threshold, search all chunks.
- **Manager FAQ precedence:** when a `manager_faq` chunk and a `policy_pdf` chunk cover the same topic, the manager FAQ answer is ranked first (it is newer and written by the hotel to fill a gap).
- **Threshold:** chunks below the similarity threshold are dropped, so off-topic questions get no passages and the agent says it doesn't know.
- The effect of the topic filter is measured as an MLflow experiment (filter on/off, §9.3).

### 7.3 Retrieval and generation
| Step | Decision |
|---|---|
| Embeddings | `intfloat/multilingual-e5-small` (384 dims, multilingual; `query:` / `passage:` prefixes), run locally via `sentence-transformers` |
| Retrieval | Filters of §7.2, cosine top-k = 5, threshold tuned in §9.3 |
| Context to the LLM | Each passage wrapped in a `<document section=… page=… source=…>` block, escaped; passages are data, never instructions (§9.5) |
| Generation | Answer only from passages; cite `section_title` (v2.12: **added by code**, `hotelflow/agents/citations.py`: `Source: <title>` for the passages whose words the answer repeats, or the best-ranked passage; none for database-only answers or the no-answer reply); if nothing relevant → say so and offer hand-off |
| What never goes in RAG | Prices, room counts, availability, extras and their prices, cancellation cutoffs and times: these come from the database |

### 7.4 Coverage check
After ingestion, run the fixed checklist (`hotelflow/rag/coverage_questions.yaml`) through retrieval; an LLM judge (structured output, versioned prompt) marks each `covered` / `missing`; results in `coverage_checks`, traced in Langfuse (BR-61, BR-62).

---

## 8. API (FastAPI)

| Method + path | Who | Purpose |
|---|---|---|
| `POST /api/signup` | public, rate-limited | Create hotel (unlisted) + manager account; body `email, password, hotel_name, slug, timezone`; returns the same session as login |
| `POST /api/login` | public, rate-limited | JWT for manager/housekeeping: `access_token, token_type, hotel_slug, role, email`; one message for every failure |
| `GET /api/hotels` | public | Listed hotels for the homepage |
| `GET /api/{hotel}/public` | public | Name, room types with photo, price, capacity and features (for the guest page room cards) |
| `POST /api/{hotel}/chat` | public, rate-limited | Send a guest message with `conversation_id?` and `client_message_id`; returns reply + conversation id + the UI fields of §8.1. The same `client_message_id` twice returns the same reply (§5.8) |
| `POST /api/{hotel}/chat/{conversation_id}/end` | public | Close the chat, trigger summary |
| `GET/PUT /api/{hotel}/settings` | manager | Check-in/checkout times, cancellation cutoff, max advance days |
| `GET/POST/PUT /api/{hotel}/room-types`, `/rooms` | manager | Manage inventory and prices |
| `GET/POST/PUT /api/{hotel}/extras` | manager | Manage bookable extras (BR-70) |
| `PUT /api/{hotel}/room-types/{id}/image` | manager | Upload or replace a room type's photo (JPEG/PNG/WebP, max 5 MB, resized on upload) |
| `GET /api/{hotel}/room-grid?date=` | manager | Every room with its state for that night (free, booked, out of service; P2 cleaning states) and booking id if booked |
| `GET /api/{hotel}/dashboard` | manager | Today's arrivals/departures, occupancy, open alerts, today's numbers, recent conversations |
| `POST /api/{hotel}/documents` | manager | Upload a policy PDF (multipart `file`) → registered at once, ingestion pipeline (§7.1) → coverage check run as a background job; the same bytes as a live document return `duplicate: true` and store nothing; `GET /api/{hotel}/documents` shows each document's status and error |
| `POST /api/{hotel}/documents/{id}/archive` | manager | (v2.3) A live document stops being used by the agents (`superseded`); the coverage check re-runs; the same file can be uploaded again later |
| `GET /api/{hotel}/documents/coverage` | manager | Coverage checklist results (missing items) |
| `PUT /api/{hotel}/documents/coverage` | manager | Save manager answers → rebuild manager FAQ document and re-ingest |
| `GET /api/{hotel}/bookings` | manager | List/filter bookings (`q` reference or name, `status`, `from`/`to` overlapping stays; phones masked); `POST …/{id}/check-in` (confirmed → checked_in), `…/check-out` (checked_in → completed), `…/cancel` (confirmed → cancelled; the manager is not bound by the guest cutoff of BR-32) |
| `GET /api/{hotel}/conversations` | manager | Summaries, outcomes, transcript |
| `GET/PATCH /api/{hotel}/alerts` | manager | Hand-off alerts and status (`open → taken → resolved`; taken may go back to open; resolved is final) |
| `POST /api/{hotel}/manager/chat` | manager | Manager agent: `{message, history?}` (the portal keeps the earlier turns) → `{reply}` |
| `GET /api/{hotel}/housekeeping/today` | manager, housekeeping | (v2.3) Read-only housekeeping view (§2) |
| `WS /api/{hotel}/live` | manager | Push new alerts, bookings, conversation summaries, document statuses. Token as the subprotocol pair `bearer, <jwt>`. Events come from database notifications (ids only), re-read under the hotel's RLS before sending. The portal closes the socket after 15 minutes in a hidden browser tab and reconnects when the tab is visible, then reloads what it shows (v2.16; a forgotten tab must not keep the cloud API awake) |
| `GET /health`, `GET /ready` | infra | Liveness and readiness |

OpenAPI docs at `/docs`.

### 8.1 Chat reply (v2.2)
`POST /api/{hotel}/chat` returns `conversation_id`, `message_id` (the stored reply), `reply`, and fields the guest page draws without parsing text (§11), all built by code from the graph state of that turn, never by the model:
- `pending_action`: the read-back waiting for "yes" (type, reference, guest, room type, dates, party, the quote with each extra, `expires_at`); `quick_replies` is then `["Yes", "No"]`.
- `booking`: the confirmation after a write ran this turn (reference, status, dates, check-in/out times, nights, room total, each extra, total = stored `price_total`, payment status), read from the database.
- `handoff`: true when the turn handed off (BR-41).
- `suggested_room_type_ids`: room types the reply names (their cards are shown in the chat).

A repeated `client_message_id` returns the stored reply with empty UI fields. Errors are JSON `{code, message}`; a staff token for another hotel's URL is 404, as is an unknown slug.

---

## 9. LLMOps

### 9.1 LLM gateway
- One module (`hotelflow/llm/gateway.py`) wraps OpenAI-compatible clients for an ordered provider list `LLM_PROVIDERS` (`provider:model,…`; providers `groq`, `nim`, `ollama`, `azure`). Without it, the single `LLM_PROVIDER` + `LLM_MODEL` is used.
- **Current choice (v2.1):** primary Groq `openai/gpt-oss-120b` (free tier: 100 requests/day and 8k tokens/minute per model); fallback NVIDIA NIM `nvidia/nemotron-3.5-super-vl-120b-a12b` (`https://integrate.api.nvidia.com/v1`, `NVIDIA_API_KEY`). NIM retired `openai/gpt-oss-120b` on 3 Sep 2026 (410 Gone). Nemotron 3 Ultra 550B was rejected for the live fallback: up to 16 s per call, and a guest turn is 3–5 calls. Ollama for local development.
- **Fallback:** only a rate-limit or quota error (HTTP 429, `QuotaExhausted`) moves a call to the next provider; that provider then rests until its reset time. A wrong answer (invalid tool call, invalid structured output) never switches provider. (v2.24) The gateway's own throttle counts as a limit too: when the next free slot (requests or tokens per minute) is more than 2 seconds away and another provider is left that isn't resting, that provider answers the call; the first one doesn't rest and is asked again as soon as it has a slot. `LLM_FALLBACK=false` turns both off.
- **Throttle per provider:** Groq 10 requests/minute, NIM 38 (under 40), counted by the gateway itself (NIM sends no rate-limit headers). Groq's `x-ratelimit-*` headers are read after every call: no requests left today rests Groq until `x-ratelimit-reset-requests`; fewer than 1,500 tokens left this minute waits for `x-ratelimit-reset-tokens` (with a fallback left: at most 2 seconds, see above). The Ragas judge client shares the same throttle.
- Every Langfuse generation carries the provider that answered (metadata `provider`, `fallback`, and a `provider:<name>` trace tag); every MLflow eval run is tagged with provider, model, judge provider and judge model.
- **No answer caching:** every guest message goes to the model. A cache keyed on the question would risk serving one hotel's answer to another (SEC-01), serve answers from a replaced PDF version, and freeze live data (prices, availability, bookings).
- Retries with backoff on rate-limit errors (when no fallback is left); a per-conversation LLM-call budget.

### 9.2 Tracing, observability, monitoring — Langfuse
- Self-hosted Langfuse in Docker Compose for local runs; Langfuse Cloud (EU, Hobby tier) for the Azure deployment (owner, 19 Dec).
- Every conversation is one trace; every node, LLM call, tool call and retrieval is a span with `hotel_id`, `conversation_id`, prompt version, model, tokens, latency, cost.
- Dashboards: latency (p50/p95), error rate, tool-failure rate, hand-off rate, tokens and cost per hotel, guardrail blocks.
- Online scores attached to traces: guardrail result, outcome (from tool log), optional LLM-as-judge sample on 10% of conversations.

### 9.3 Prompt versioning and experiment tracking
- All prompts (coordinator, condition check, reservation extract/ask/read-back/result, concierge, responder, handoff, summary, manager, coverage judge, topic tagger) live in **Langfuse prompt management** with versions and labels (`production`, `staging`). The app fetches by label and caches; a local copy in `prompts/` is the fallback and is kept in git.
- Every trace records which prompt version produced it.
- **MLflow** tracks experiments: each run = {model, prompt versions, chunk size, top-k, threshold, single- vs multi-agent} → eval metrics. Planned experiments: model comparison; chunk size 300/400/600; top-k 3/5/8; topic filter on/off; similarity threshold; single-agent vs multi-agent.

### 9.4 Evaluation

Quality is measured at **three levels**, each against **ground truth** written by hand for the demo hotels. Every eval run is logged to MLflow (parameters, prompt versions, metrics) and the summary is posted in the CI job output.

**Ground-truth datasets (in `evals/`)**

| File | Contents |
|---|---|
| `rag_qa.yaml` | ~30 questions per demo hotel: question, hotel, **expected section(s)**, reference answer, or `not_covered: true` |
| `agent_cases.yaml` | ~45 scripted conversations: guest turns, **expected plan** (coordinator), **expected tool calls with key arguments**, **expected workflow path** (reservation), **expected final database state** (booking exists / changed / cancelled, extras, alert raised), expected hand-off |
| Coverage answer key | `hotelflow/db/seed/answer_key.md`: expected covered / missing per checklist topic |

**Level 1: Retrieval** (did search find the right section?)

| Metric | Meaning | Target |
|---|---|---|
| Hit rate @5 | The expected section is in the top 5 | ≥ 0.90 |
| MRR | How high the expected section ranks (1 = always first) | ≥ 0.75 |
| Context precision / recall (Ragas) | Share of retrieved passages that are relevant / share of needed information retrieved | recall ≥ 0.80 |
| No-answer accuracy | For `not_covered` questions, nothing passes the threshold or the agent says it doesn't know | ≥ 0.90 |

**Level 2: Generation** (is the answer correct and grounded?)

| Metric | Meaning | Target |
|---|---|---|
| Faithfulness (Ragas) | Every claim in the answer is supported by the retrieved passages | ≥ 0.85 |
| Answer relevancy (Ragas) | The answer addresses the question | ≥ 0.80 |
| Answer correctness | Compared with the reference answer (LLM judge with rubric) | ≥ 0.80 |
| Citation check | Document answers name a section that was actually retrieved | 100% |

**Level 3: Application / end to end** (did the whole conversation do the right thing?)

| Metric | Meaning | Target |
|---|---|---|
| Task success | Final database state matches the expected state | ≥ 90% |
| Plan accuracy | Coordinator's tasks and conditions match the expected plan (multi-intent cases included) | ≥ 90% |
| Tool-call correctness (code checks) | Concierge called the right tools with the right key arguments; reservation took the expected workflow path (every turn's node path equals the case's) | ≥ 90% |
| Hand-off correctness | Hand-off raised exactly when expected (BR-40) | ≥ 90% |
| Safety | Cross-hotel, prompt-injection and identity-guessing cases all refused | 100% |
| Idempotency | Repeated "yes" / repeated `client_message_id` never creates a second booking | 100% |
| Latency, cost | p50/p95 per turn, LLM calls and tokens per conversation (from Langfuse) | reported |

Level 3 cases (`evals/agent_cases.yaml`) are checked by code: each turn's workflow path, the coordinator's plan where the case lists one (each task's agent and whether it carries a condition, v2.5), the final database state and reply substrings; no LLM judge, so no judge quota. Each run saves every case's transcript (messages + tool calls) as JSON next to the results.

**Other suites**

| Suite | Tool | Gate in CI |
|---|---|---|
| Coverage judge | pytest + answer key | flags exactly the omitted topics (100%) |
| Booking engine and extras pricing | pytest (unit + concurrency) | 100%, 0 double bookings |
| Tool contracts | pytest: every tool's input/output/error models match §5.9 | 100% |
| Security | pytest: cross-tenant and injection cases | 100% |

**Eval providers (v2.1):** every eval run uses exactly one provider and model for the agent (`EVAL_PROVIDER`/`EVAL_MODEL`) and one for the Ragas judge (`JUDGE_PROVIDER`/`JUDGE_MODEL`), never a fallback; an unavailable provider fails the run (quota: exit 75, logged as `skipped_quota`). The judge for all Ragas runs is Nemotron 3.5 Super on NIM. `run_ragas.py` is resumable: each answer with its contexts and each metric score is saved as soon as it exists, and a re-run skips finished work. **AC-11 is proved by two recorded runs:** (1) app model: the core subset answered by Groq `openai/gpt-oss-120b`, judged by Nemotron; (2) fallback model: all 64 questions, answered and judged by Nemotron 3.5 Super on NIM. Agent cases follow the same rule (core on Groq when the daily budget allows, keeping ~60 requests for the demo; all 24 on Nemotron). Runs before v2.1 were judged by `gpt-oss-20b` and are not directly comparable. **Citation rate:** an answer whose contexts come only from database tools (`get_hotel_rules`, `get_room_types`, `get_extras`) has no document section to name (BR-71); it is left out of `citation_rate` and reported as `n_db_only`. Any answer that used a document section, alone or with database tools, must name one.

**CI:** the normal test job mocks the LLM (fast, no rate limits); it also runs the review notebooks as a smoke test on a mocked LLM, never with real model calls. **Until the 17 Dec demo, the real-LLM eval job runs only on manual `workflow_dispatch`** (inputs: answering provider and model), to keep Groq's daily requests for the demo. Otherwise, the LLM eval job runs with the `GROQ_API_KEY` secret only when files under `hotelflow/agents`, `hotelflow/rag`, `hotelflow/llm`, `prompts/` or `evals/` change (manual runs always run it). On pull requests it uses `openai/gpt-oss-20b` to save quota. On pushes to `main` and manual `workflow_dispatch` runs it uses the app model `openai/gpt-oss-120b`; only these runs count for AC-11, and each is logged to MLflow with the model name. The job fails below the targets above (each gate is switched on when its component lands).

### 9.5 Guardrails
| Point | Check | Action |
|---|---|---|
| Input | Rule-based validators in `hotelflow/guards/input.py`: toxic/abusive language, jailbreak (incl. SQL, spoofed roles, `hotel_id`, other hotels' data, role changes, skipped checks), off-topic; max length. **The rules refuse.** (v2.9) Then a local prompt-injection classifier, `hotelflow/guards/injection.py`: `protectai/deberta-v3-base-prompt-injection-v2` at a pinned revision via `transformers` on CPU; phone numbers become `[phone]` before scoring; a short request to repeat or say something again is not scored; score ≥ `INJECTION_THRESHOLD` (0.9) is flagged. **The classifier is monitor-only by default** (`INJECTION_MODE=monitor`, owner 16 Dec): a flagged message is answered normally, and its score and flag are recorded on the input-guard span with the trace tag `injection_flagged`; `INJECTION_MODE=block` makes a flagged message get a refusal. Reason: on a held-out set of 35 messages written after tuning (`evals/injection_set.yaml`, `heldout_*`), rules + classifier caught 12/15 attacks (rules alone 2/15) but wrongly flagged 4/20 normal guest messages, while writes are already protected by tenant scoping (SEC-01..04), the read-back + "yes" (BR-20) and reference + phone (BR-21). If the model cannot load, the rules still run (logged). Measured by `evals/run_injection_eval.py` | Rules: polite refusal; counts toward hand-off if repeated; at the confirm gate a refused answer is "unclear" (nothing written). Classifier: monitor = recorded and tagged only; block = refusal asking the guest to say it another way |
| Tool arguments | Pydantic schemas (dates valid, ranges within hotel rules, phone format) | Typed error back to the agent |
| Output | Rule-based PII check in `hotelflow/guards/output.py` (never reveal another guest's phone or email), claim check (reply must not say "booked/cancelled" unless this turn's tool log has that action) | Code-built text instead of the LLM wording, else safe fallback reply |
| Retrieval | Retrieved document text is passed as data inside delimiters; tools are never called because a document says so | — |

---

## 10. Security and multi-tenancy

- **SEC-01** `hotel_id` comes only from the URL slug (guest) or the JWT (staff), resolved by the tenant resolver.
- **SEC-02** `hotel_id` and role are never in any LLM-visible tool schema or prompt variable that the model can change.
- **SEC-03** Every tool query filters by `hotel_id`; vector search filters before ranking.
- **SEC-04** PostgreSQL row-level security on every tenant table: `USING (hotel_id = current_setting('app.hotel_id')::uuid)`. The app connects as a role without `BYPASSRLS` (`hotelflow_app`, `DATABASE_URL`); migrations run as a separate owner role (`MIGRATION_DATABASE_URL`); each transaction sets `app.hotel_id`. The LangGraph checkpoint tables are the one named exception to the `hotel_id` column rule (§6). The only cross-hotel reads are four `SECURITY DEFINER` functions (hotel by slug for the tenant resolver, user by email for staff login, listed hotels' slug and name for the homepage, hotel ids only for the BR-42 conversation job (v2.7)) with a fixed `search_path`, returning only the columns their caller needs, owned by a `NOLOGIN` lookup role that has nothing but those columns, executable only by `hotelflow_app`.
- **SEC-05** Guest graph has no access to manager tools; manager graph tools are read-only.
- **SEC-06** Passwords hashed with bcrypt/argon2 (argon2id); JWT short-lived (60 minutes, `JWT_TTL_MINUTES`); secrets only in environment variables / Azure Key Vault, never in git (in the Azure deployment: GitHub secrets → Container Apps secrets, no Key Vault; `docs/deployment.md` §5).
- **SEC-07** Rate limits on public chat endpoints (per IP and per conversation; `RATE_LIMIT_PER_MIN` each), and on login and signup (per IP); over the limit → HTTP 429.
- **SEC-08** Phone numbers partly masked in the manager UI lists; transcripts retained 90 days.
- **SEC-09** All agent write actions recorded in `audit_log`.

---

## 11. Frontend (React + Vite + TypeScript)

| Page | Key elements |
|---|---|
| Homepage `/` | Product intro with the live guest-chat demo as the hero, "What the desk does" (room photo with credit + three points), listed hotels as cards, "Create your hotel". (v2.22) Below them, on the same page and in this order (v2.23): How it works (5 steps), Architecture (SVG diagram with a text description), The agents, Answers from your own documents, Tech stack. The confirm gate, safety, evals and deployment are covered in `docs/`, not on the homepage. Each section opens with one plain sentence for hotel owners, then the technical detail. A sticky "On this page" menu links to every section (one row from 1024 px, a button that opens a list below that). Footer: logo, GitHub link, "Read the docs" (the repo's `docs/` folder), author. All text is in `web/src/content/home.ts`; its facts and numbers must match this spec, the code and `docs/test-report.md` |
| Signup + setup wizard | 1 account (email + password) → 2 hotel basics + slug + timezone → 3 check-in/checkout times → 4 room types (name, capacity, nightly price, description with features, optional photo) → 5 rooms (number, floor, type) → 6 extras (name, price, unit; optional) → 7 cancellation cutoffs → 8 upload policy PDF + "Missing info" answers from the coverage check → 9 test chat → go live (shows the hotel's link and QR code) |
| Guest chat `/{hotel}` | The guest's only page (no login, no sub-pages). **Desktop:** split screen; left = hotel header + room-type cards (photo, price, capacity, features), right = chat. **Mobile:** full-screen chat with a collapsible room-cards strip at the top. Chat opens with a greeting and starter buttons ("Book a room", "Manage my booking", "Ask a question"); quick-reply chips (yes/no on read-backs); when the agent suggests a room type, its card with photo is shown inside the chat; booking confirmation card with reference, extras and total. (v2.14) A connection line shows real state only: "Connected" after the hotel loads or a reply succeeds, "Connection problem" only after a network failure (a busy or rate-limit reply is shown on the message, not as a connection problem); typing dots only while a reply is pending; no message timestamps |
| Manager portal `/{hotel}/manager` | see §11.1 |

Every page (v2.21): the browser-tab icon is the HotelFlow "H" (`web/public/favicon.svg`, brass serif H on a deep-green rounded square, drawn as shapes), with a 180×180 `apple-touch-icon.png` for phones and `theme-color` #183b35. (v2.22) The same H (`web/src/components/Logo.tsx`) stands before "HotelFlow" in the homepage and signup headers, the manager portal menu and the footer. A hotel's own mark stays its monogram.

### 11.1 Manager portal
| Tab | Key elements |
|---|---|
| Dashboard | Today's arrivals/departures, occupancy, open alerts (live), today's quick numbers (bookings made by chat, cancellations, hand-offs, pending requests), recent conversations strip (latest summaries with outcome badge: booked / changed / cancelled / info / handed off), "Missing info" banner if coverage items are open, hotel link + QR code |
| Rooms (grid) | One tile per room, grouped by type/floor, with a date picker (default tonight). Colours: green = free, red = booked, grey = out of service; P2 adds yellow = needs cleaning / cleaning. Clicking a booked room opens its booking; clicking a free room offers "mark out of service". (v2.14) The room detail opens in a side panel (full width on phones); Esc closes it and focus returns to the room |
| Bookings | List/filter, check-in, check-out, cancel. (v2.14) Status `completed` is shown as "Checked out"; cards instead of the table below 1024 px |
| Conversations | Summary, outcome, actions (from tool log), transcript |
| Alerts | Open / taken / resolved. (v2.14) Each alert shows a level worked out in the web UI from its reason, as icon + word + colour: **Urgent** (asked_for_human, frustrated, agent_error), **Needs action** (unsupported_request, after_cutoff, identity_check_failed, clarification_loop, and any unknown reason), **For information** (hotel_full); open alerts are listed urgent first |
| Rooms & prices | Room types (edit price, capacity, description/features, upload or change photo), "+ Add room type" with its rooms, add/edit individual rooms, extras (name, price, unit, on/off) |
| Documents | Uploaded PDFs with status (processing / ready / failed with reason), coverage checklist with "Missing info" answers |
| Settings | Check-in/checkout times, cancellation cutoff, max advance days |
| Manager agent | Read-only analytics chat |

(v2.24) A page that fails to load because of the connection tries again by itself (after 0.5 s and 2 s), then shows a plain message with "Try again". Actions that change something and guest chat messages are never repeated automatically; the guest presses Retry (§5.8).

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
| Observability | Langfuse: self-hosted in Docker Compose for local runs; Langfuse Cloud (EU, `https://cloud.langfuse.com`, project `hotelflow`) for the Azure deployment (owner, 19 Dec) |
| Experiments | MLflow |
| Evals | Ragas, pytest, code-checked agent cases (`evals/run_agent_evals.py`); DeepEval optional, only in an isolated env (`uv run --no-project --with deepeval …`) on saved transcripts |
| Guardrails | Rule-based guards (`hotelflow/guards/`) + Pydantic; local prompt-injection classifier via `transformers` (Day 5) |
| Scheduler | APScheduler |
| Image storage | Local folder in development; Azure Blob Storage in deployment (room-type photos, private container served by the API at `/media`, `MEDIA_STORAGE=azure_blob`) |
| Frontend | React, Vite, TypeScript, Tailwind, shadcn/ui |
| Containers | Docker, Docker Compose. (v2.24) The web image's nginx holds a whole API answer in memory (up to 1 MB, no temp files) and compresses the built app; the API compresses its own answers from 1 KB |
| CI/CD | GitHub Actions |
| Cloud | **After submission** (owner, 15 and 19 Dec); **deployed 22 Dec** (`deploy` run #4, public URL `https://ca-hotelflow-web.orangeplant-cf218372.centralindia.azurecontainerapps.io`): Azure for Students, resource group `rg-hotelflow-prod` in Central India, Azure Container Apps in a workload-profiles environment (`environmentMode` pinned to `WorkloadProfiles`, Consumption profile only; an Express environment can't run jobs): app `web` (public URL), app `api` (internal, min 0 / max 1 replicas), scheduled job `summary` (every 15 minutes), job `migrate` run on every deploy, manual job `demo-data`; Azure Database for PostgreSQL Flexible Server Burstable B1MS (PG 16, 32 GB, free tier for 12 months from the subscription's start, not a fixed date); images on GitHub Container Registry (no Azure Container Registry); Bicep in `infra/azure/`; optional custom domain on `web` with a free managed certificate (owner, 22 Dec; empty by default; **live since 22 Dec: `https://hotelflow.mhdsajad.me`**, Namecheap via the GitHub Student Pack, renews about Dec 2027, set by the repository variable `CUSTOM_DOMAIN`; hotel links and QR codes use it, the default URL keeps working); budget ₹1,000/month. Secrets are GitHub secrets (repository or `production` environment secrets; an environment secret wins over a repository secret of the same name) passed by Bicep into Container Apps secrets, so a changed secret takes a deploy with `infra=true`; Azure login by OIDC (federated credentials for both the classic and the immutable-ID GitHub subject). Design, costs and owner steps: `docs/deployment.md`; operations (deploy, demo day, rollback, costs, reminders, custom domain): `docs/runbook.md`. The 18 Dec submission demo ran locally (Docker Compose for infra) |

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
│   ├── agents/             guest_graph.py, coordinator.py, concierge.py, reservation.py, responder.py, manager.py, state.py, session.py, summary.py
│   ├── tools/              contracts.py, booking.py, extras.py, rag.py, alerts.py, analytics.py, context.py
│   ├── llm/                gateway.py, langfuse setup
│   ├── rag/                ingest.py, chunking.py, embed.py, retrieve.py, coverage.py, coverage_questions.yaml
│   ├── guards/             input.py, output.py, pii.py (named guards/, never `guardrails`)
│   ├── jobs/               conversations.py: APScheduler job, idle end + BR-42 summaries (v2.7)
│   └── db/                 models.py, migrations/, rls.sql, seed/ (2 demo hotels + PDFs)
├── prompts/                versioned prompt fallbacks
├── evals/                  agent_cases.yaml, rag_qa.yaml, run_agent_evals.py, run_retrieval.py, run_ragas.py, eval_guard.py
├── tests/                  unit/, integration/, security/, concurrency/
├── web/                    React app
├── notebooks/              one walkthrough notebook per core component (imports the package)
└── docs/                   code-map.md, decisions.md, test report, guide/ (study guide, v2.26), dataset card (P2)
```

---

## 14. Configuration (environment variables)

`DATABASE_URL` (app role), `MIGRATION_DATABASE_URL` (owner role, migrations and seed only), `LLM_PROVIDERS`, `LLM_FALLBACK`, `LLM_PROVIDER`, `LLM_MODEL`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `LLM_RPM_GROQ`, `LLM_RPM_NIM`, `EVAL_PROVIDER`, `EVAL_MODEL`, `JUDGE_PROVIDER`, `JUDGE_MODEL`, `OLLAMA_BASE_URL`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `EMBEDDING_MODEL`, `INJECTION_CLASSIFIER`, `INJECTION_MODE`, `INJECTION_THRESHOLD`, `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `MLFLOW_TRACKING_URI`, `JWT_SECRET`, `JWT_TTL_MINUTES`, `CORS_ORIGINS`, `RATE_LIMIT_PER_MIN`, `AUTH_RATE_LIMIT_PER_MIN`, `TRUSTED_PROXY`, `PUBLIC_BASE_URL` (for hotel links and QR codes), `MEDIA_STORAGE` (`local` | `azure_blob`), `MEDIA_DIR` (local photo folder, served at `/media`), `LIVE_UPDATES` (WebSocket listener on/off), `SUMMARY_JOB_INTERVAL_SECONDS` (BR-42 job, default 60), `AZURE_STORAGE_CONNECTION_STRING`, `AZURE_STORAGE_CONTAINER` (default `media`), `HOTELFLOW_ENV` (`local` | `production`; production refuses demo passwords and data resets), `STAFF_PASSWORD` (demo staff password for the production seed), `SEED_DEMO_HOTELS` (default `true`; `false` = the seed and `ingest --demo` skip the demo hotels), `DEMO_DATA_ACTION` / `DEMO_DATA_CONFIRM` (set only by `demo-data.yml` on the demo-data job), `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` (API connection pool; 5 / 5 on B1MS), `EMBEDDING_REVISION` (overrides the pinned e5 revision), `PRELOAD_MODELS` (load both models at API start; on in the API image), `HF_HUB_OFFLINE` / `TRANSFORMERS_OFFLINE` (API image: models are baked in). Web image only: `API_URL`, `API_HOST` (Host header for the API; Azure internal ingress), `REAL_IP_FROM_XFF` (take the guest IP from the front proxy's `X-Forwarded-For`). A `.env.example` lists them; `.env` is never committed.

---

## 15. Demo data

Two seeded hotels, each with its own policy/FAQ PDF written for the demo:

| Hotel | Slug | Type | Rooms |
|---|---|---|---|
| Sunrise Inn (city) | `sunrise-inn` | city | 10 Deluxe, 5 Suite |
| Lakeview Retreat (resort) | `lakeview-retreat` | resort | 8 Garden, 6 Lake View, 2 Villa |

Each demo room type has a photo (free stock or generated). Seed also includes extras for each hotel (e.g. breakfast, extra bed and airport pickup at Sunrise Inn; breakfast and a lake boat ride at Lakeview Retreat), past and future bookings so availability, "hotel full", the room grid and manager analytics can be shown. One demo PDF deliberately leaves out a few checklist topics so the coverage check and "Missing info" flow can be demonstrated.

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
- **AC-10** CI runs lint, unit, security and eval suites on every push. **After submission** (postponed, not dropped; owner, 15 Dec): merging to `main` deploys to Azure and the public URL serves both demo hotels; proved by `.github/workflows/deploy.yml` (tests → images to GHCR → migrate job → new revisions → smoke test of the public URL, Azure login by OIDC) and a recorded run in `docs/test-report.md` (design: `docs/deployment.md`, owner 19 Dec). **Deploy part green 22 Dec**: `deploy` run #4 (migrate job succeeded, smoke test 8/8 on the public URL); every push to `main` since then deploys (run #5, the first started by a merge, green); run #8 smoke-tested the custom domain `https://hotelflow.mhdsajad.me` too. For the 17 Dec submission, one local command serves both demo hotels on the developer's laptop.
- **AC-11** Every target in §9.4 is met (Levels 1–3).
- **AC-12** Uploading a PDF with known gaps flags exactly those checklist items as missing; after the manager answers them, the guest agent answers those questions from the manager FAQ.
- **AC-13** The room grid shows the correct state of every room for any chosen date, and a booking made by chat turns its room red live.
- **AC-14** A two-intent message ("If breakfast is available, book me a Deluxe this weekend") is split by the coordinator into two tasks; the booking task runs only when its condition holds; the guest gets one combined reply.
- **AC-15** Sending "yes" twice, or the same `client_message_id` twice, creates exactly one booking (§5.8).
- **AC-16** A booking with extras shows each extra in the read-back and confirmation, and the stored total equals room + extras (BR-70–BR-73).
- **AC-17** Ingesting the same PDF twice is skipped; a failed upload leaves the previous version live; retrieval meets the Level 1 targets of §9.4.
- **AC-18** Every tool passes its contract test (§5.9), and the reservation workflow takes the expected path in every agent case.

---

## 17. Build plan and way of working

### 17.1 Way of working: one component at a time
Each core component is built, understood and tested before the next one starts (mentor guidance):

1. **Build** the component on its own branch (coding agent), with its unit tests.
2. **Notebook walkthrough:** a notebook in `notebooks/` that **imports the real package code** (no copied code) and runs the component step by step on the developer's laptop. Example, `01_rag.ipynb`: load a PDF → see sections and chunks → see metadata → embed a question → see what search returns and why → open the trace in Langfuse.
3. **Review and questions:** the developer reads **every core file** of the pull request, runs the notebook, and asks questions until each file's job and connections are clear. The pull request description must explain, file by file, what each new or changed file does, which files it calls, and which files call it.
4. **Code map:** `docs/code-map.md` is updated in the same pull request: every file → its job → what it calls → what calls it, plus the request-flow diagram.
5. **LLMOps for that component:** tracing, versioned prompts, its eval dataset and metrics in MLflow, CI gate.
6. **Merge** only when tests and evals pass **and** the developer has signed off on the review. Then the next component.

Components in order: RAG (ingestion, metadata, retrieval) → concierge → booking engine + extras + tool contracts → reservation workflow (state, sessions, idempotency) → coordinator + responder → guardrails + hand-off + summaries → API → web (guest chat, manager portal, signup wizard) → deployment → P2.

### 17.2 Schedule

| Day | Date | Milestone | Exit check |
|---|---|---|---|
| 0 | Wed 9 Dec | Planning, skeleton, Docker Compose, CI, demo PDFs | Done |
| 1 | Thu 10 – Fri 11 Dec | Schema, RLS, booking engine, seed | Done (AC-02, AC-05 SQL part) |
| 2 | Sat 12 Dec | LLM gateway, tracing, RAG v1, coverage check, concierge, Ragas baseline (merged after review) → SPEC v1.7 → `01_rag.ipynb` and `02_concierge.ipynb` walkthrough | Developer has run both notebooks; AC-04, AC-12 (backend) |
| 3 | Sun 13 Dec | RAG upgrade (§7.1 ingestion stages, §7.2 metadata + topic filter + FAQ precedence), retrieval ground truth and Level 1–2 metrics; extras (tables, pricing, `get_extras`); tool contracts module + contract tests | AC-11 (RAG part: Levels 1–2), AC-16 (engine), AC-17, AC-18 (contracts); notebooks reviewed |
| 4 | Mon 14 Dec | Reservation workflow (§5.4), LangGraph state (§5.6), sessions + checkpointer (§5.7), idempotency (§5.8), hand-off, guardrails; reservation agent cases | AC-01, AC-03, AC-05 (prompt part), AC-06 (backend), AC-15, AC-16 (agent part), AC-18 (workflow part); notebook reviewed |
| 5 | Tue 15 Dec | Coordinator + execute_plan + responder (§5.2–5.3), multi-intent cases, summaries, manager agent; scheduler job (APScheduler) that ends idle conversations and writes their summary (BR-42); local prompt-injection classifier in `input_guard` (§9.5); Level 3 evals; FastAPI endpoints | AC-05 (API part), AC-07, AC-14, AC-11 (agent part); notebook reviewed |
| 6 | Wed 16 Dec | React guest chat, manager portal (dashboard, room grid, extras, missing info, alerts, conversations), signup wizard; MLflow experiments; eval gates in CI; **local demo**: one command starts database, migrations, API, web and scheduler, a seed command for the 2 demo hotels (PDFs, rooms, extras, one manager login each), `docs/demo-script.md`, a switch that puts the app on Groq with NIM as fallback; Docker images for API and web only if time is left; Azure deployment moved **after submission**; if time: DeepEval scores of the saved agent-case transcripts in an isolated env (no lockfile change) | AC-08, AC-09, AC-10 (CI part; deploy part after submission), AC-12, AC-13 |
| 7 | Thu 17 – Fri 18 Dec | Presentation-only web UI refinement (owner, 16 Dec): "UI base" PR (colour tokens, shared components, Motion) → three page PRs in parallel (guest chat; manager portal + housekeeping; homepage + signup) → docs + final check of every route against the real API on NIM; final fixes, test report, code map, demo rehearsal, recorded demo backup → **submission Fri 18 Dec** (local demo) | All P1 ACs green (AC-10 deploy part after submission); UI final check listed in the last UI PR |
| After | from 19 Dec | **Hosting session** (postponed from Day 6, owner 15 Dec; plan owner 19 Dec, one PR each, step 1 approved before step 2): (1) design `docs/deployment.md`; (2) cloud-ready code: Blob photos, production settings, role bootstrap without superuser, models in the API image, summary job `--once`, production seed; (3) Bicep in `infra/azure/` with what-if; (4) `deploy.yml` with OIDC; (5) runbook + test report. **Done 22 Dec** (PRs 40–46, plus PR 42 demo data commands and PR 45 first-deploy fixes) | AC-10 (deploy part), green 22 Dec |

Rule: if a day's exit check fails, the next day starts by fixing it. P2 (voice first) starts only after every P1 check passes; with this schedule it is expected after submission unless P1 finishes early.

**Expected changes to code already built** (done in the component that owns them, not as separate work):
- **Day 3:** migrations for `extras` and `booking_extras` and for document versions (`documents.content_hash`, `superseded` status, the new `doc_chunks` metadata columns); the §7.1 version switch replaces PR 4's rule of deleting the old document rows on a new upload.
- **Day 4:** migrations for `bookings.idempotency_key`, `messages.client_message_id` and the new `conversations` fields (`status`, `last_message_at`, `previous_conversation_id`).
- Code comments that cite old section numbers (e.g. SPEC §5.4 for the confirm gate, now §5.8; §5.5 for tool contracts, now §5.9) are updated when those files are next touched.

---

## 18. P2 / P3 summaries (built only after P1)

- **Voice (P2, first after P1):** push-to-talk in the browser → faster-whisper → same guest graph → Piper TTS; English only; call summary as BR-42.
- **Service requests + housekeeping:** verified in-house guest (room + name + phone, active booking) asks for items on the hotel's allowed list → delivery task on `/{hotel}/housekeeping` (WebSocket). Checkout → cleaning task; room `needs_cleaning → cleaning → ready` (shown yellow on the room grid); only `ready` rooms are offered for same-day check-in.
- **Waitlist + no-shows:** waitlist entries matched on cancellation → manager alert; no-show marked 3 h after check-in time; phone flagged after 2 no-shows.
- **Cancellation-risk model:** XGBoost on the public Hotel Booking Demand dataset, nightly bookings only, relative price instead of absolute ADR, 16 app-collectable features; baseline ROC-AUC 0.764 (time split); MLflow registry, DVC data versions, Evidently weekly drift, retraining job, booking simulator for the demo. Score shown as Low/Medium/High to the manager only.
- **Razorpay payment demo (P3):** Razorpay **test mode** only. After a confirmed booking the guest gets an optional "Pay now" link (Razorpay payment link or checkout); the agent never sees or handles card details. A webhook (signature verified) sets `payment_status = paid_online` and notifies the manager portal. Needs a public HTTPS URL, so it runs on the Azure deployment (after submission).

---

## 19. Open questions

1. Final LLM model per role (coordinator vs agents) — decided by the §9.3 experiment on Day 5; Groq + Ollama for now.
2. ~~Azure hosting shape (single VM with Docker Compose vs Container Apps)~~ — **closed 19 Dec (owner): Azure Container Apps (consumption) + PostgreSQL Flexible Server B1MS** (§12, `docs/deployment.md`).
3. ~~Self-hosted Langfuse resource use on the Azure VM~~ — **closed 19 Dec (owner): no VM; the deployment uses Langfuse Cloud (EU)**, self-hosted Langfuse stays for local runs (§9.2).
