# 2. Architecture overview

[Guide index](00-index.md) · Previous: [1. The big picture](01-big-picture.md) · Next: [3. Repo tour](03-repo-tour.md)

**What and why, in three sentences.** The browser talks to one web server, which passes API calls to a Python backend. The backend runs the agents, calls a language model through one gateway, and keeps everything in one PostgreSQL database. Two extra tools, Langfuse and MLflow, show what the AI did and how good it is.

Main sources: `docs/code-map.md`, `docs/deployment.md`, `hotelflow/api/main.py`, `hotelflow/agents/guest_graph.py`.

---

## 2.1 The whole system in one diagram

```mermaid
flowchart LR
    G["Guest browser"] --> WEB
    M["Manager browser"] --> WEB
    WEB["Web app<br/>React files + nginx"] -->|"/api and /media"| API["FastAPI backend<br/>hotelflow/api"]
    API --> GG["Guest graph<br/>LangGraph"]
    API --> MA["Manager agent<br/>LangGraph"]
    GG --> TOOLS["Tools<br/>booking, rules, alerts"]
    GG --> RAG["RAG search<br/>hotelflow/rag"]
    MA --> TOOLS
    GG --> GW["LLM gateway"]
    MA --> GW
    GW -->|"first choice"| GROQ["Groq<br/>gpt-oss-120b"]
    GW -->|"fallback"| NIM["NVIDIA NIM<br/>Nemotron 3.5 Super"]
    TOOLS --> DB[("PostgreSQL 16<br/>+ pgvector")]
    RAG --> DB
    GG -->|"checkpoints"| DB
    API --> BLOB["Room photos<br/>Blob or local folder"]
    JOB["Summary job"] --> DB
    JOB --> GW
    API -. "traces" .-> LF["Langfuse"]
    EV["Eval runners<br/>evals/"] -. "metrics" .-> MF["MLflow"]
```

## 2.2 Every component and its job

| Component | What it is | What it does here | Where |
|---|---|---|---|
| **Web app** | React pages, built to plain files, served by nginx (a small, fast web server) | Shows the guest chat, the manager portal, housekeeping and signup | `web/`, `web/Dockerfile` |
| **FastAPI backend** | A Python web framework | Finds the hotel, checks logins, runs the agents, sends live updates | `hotelflow/api/` |
| **Guest graph** | A LangGraph graph of 20 nodes | Understands and answers one guest message | `hotelflow/agents/guest_graph.py` |
| **Manager agent** | A smaller LangGraph graph with read-only tools | Answers "How full are we tomorrow?" | `hotelflow/agents/manager.py` |
| **Tools** | Checked Python functions | Availability, prices, bookings, alerts, reports | `hotelflow/tools/` |
| **RAG** | Search in the hotel's documents | Finds the passages for a policy question | `hotelflow/rag/` |
| **LLM gateway** | The only place that calls a model | Chooses the provider, waits, retries, traces | `hotelflow/llm/gateway.py` |
| **Groq** | A cloud service that runs open models very fast | Runs `openai/gpt-oss-120b`, the first choice | set in `LLM_PROVIDERS` |
| **NVIDIA NIM** | NVIDIA's hosted model service | Runs `nvidia/nemotron-3.5-super-vl-120b-a12b`, the fallback | set in `LLM_PROVIDERS` |
| **PostgreSQL + pgvector** | The database. pgvector is an add-on that stores and compares vectors | Hotels, bookings, chats, document chunks, saved graph state | `hotelflow/db/` |
| **Blob storage** | Azure's file storage | Room photos in production. On a laptop it is a normal folder | `hotelflow/api/media.py` |
| **Langfuse** | A tracing tool for AI apps | Shows every step and model call of a turn, and stores prompt versions | `hotelflow/llm/tracing.py`, `hotelflow/llm/prompts.py` |
| **MLflow** | A tool that records experiments | Stores the results of evaluation runs | `evals/`, `docs/mlflow/final-runs.json` |
| **Summary job** | A small program that runs on a timer | Ends idle chats and writes their summaries | `hotelflow/jobs/` |

The API and the jobs use the **same container image**. A **container image** is a package with the program and everything it needs to run.

## 2.3 The layers

The code calls in one direction only:

```mermaid
flowchart TD
    A["api: HTTP and WebSocket"] --> B["agents: graphs, planning, sessions"]
    B --> C["tools: booking engine and contracts"]
    B --> D["rag: document search"]
    B --> E["llm: gateway, prompts, tracing"]
    B --> F["guards: input and output checks"]
    C --> G["db: models and tenant_session"]
    D --> G
```

A tool never calls an agent, and the database layer knows nothing about models. That makes each layer testable without the others.

## 2.4 Three rules that explain most of the code

1. **The hotel comes from code.** A guest's hotel comes from the page address. A staff member's hotel comes from the signed login token. The model never sees a hotel ID.
2. **Nothing is written before "yes".** Tools whose name starts with `propose_` only check and calculate. The graph then pauses. Only the `execute` node writes.
3. **Facts are checked.** Prices and dates come from the database, policies come from retrieved text, and code compares the model's wording with those facts.

## 2.5 The running example, end to end

The guest at Sunrise Inn writes: "Is breakfast available? If yes, book me a Deluxe for this weekend".

### Turn 1: the question and the start of the booking

```mermaid
sequenceDiagram
    autonumber
    actor G as Guest
    participant W as Web app
    participant A as FastAPI
    participant S as session.py
    participant L as Guest graph
    participant M as LLM gateway
    participant D as PostgreSQL
    G->>W: types the message
    W->>A: POST /api/sunrise-inn/chat
    A->>D: which hotel is "sunrise-inn"?
    A->>S: handle_message(...)
    S->>D: open the conversation, take its lock
    S->>L: run the graph
    L->>M: coordinator: make a plan
    M-->>L: t1 concierge, t2 reservation if "breakfast is available"
    L->>M: concierge: answer with tools
    L->>D: get_extras or search_hotel_docs
    L->>M: is the condition true?
    M-->>L: yes
    L->>M: read the booking details
    L->>L: "this weekend" becomes Fri 1 Jan to Sun 3 Jan
    L->>D: save a checkpoint after each step
    L-->>S: answer + question for the missing details
    S->>D: store both messages
    S-->>A: result
    A-->>W: JSON reply
    W-->>G: shows the reply
```

1. **Browser.** `web/src/pages/guest/ChatPanel.tsx` creates a random `client_message_id` and sends the text. If the network fails, "Retry" sends the same ID again, so the message is not handled twice.
2. **nginx** passes `/api/...` to the backend. The browser never talks to the backend directly in production.
3. **FastAPI** (`hotelflow/api/routes/chat.py`) turns the slug `sunrise-inn` into a hotel ID with a database lookup. A **slug** is the short name of the hotel in the web address. Then it checks the rate limit.
4. **Session** (`hotelflow/agents/session.py`) opens a conversation and locks it, so two messages in one chat cannot run at the same time.
5. **Graph: safety.** `load_context` adds the hotel's local time. `input_guard` checks the message for attacks, insults and signs that the guest wants a person.
6. **Graph: plan.** The coordinator returns two tasks. In the test run for this guide the plan was: `t1` "Check whether breakfast is available at Sunrise Inn", and `t2` "Book a Deluxe room for this weekend if breakfast is available", which depends on `t1`.
7. **Graph: task 1.** The concierge asks for a tool, code runs it, and the concierge answers from the result.
8. **Graph: condition.** `execute_plan` asks a small yes/no question about the answer: is "breakfast is available" true? Only a "yes" starts task 2.
9. **Graph: task 2.** The reservation workflow reads the details. Code turns "this weekend" into dates. The number of adults, the name and the phone number are missing, so it asks for them in one question.
10. **Reply.** The responder joins both parts, the output guard checks the text, and the reply goes back.

### Turn 2: the details

The guest writes "2 adults. Asha Rao, 98765 43210". The workflow now has everything. It checks availability, calculates the price, and calls `propose_booking`. That creates a **pending action**: the exact booking, a fresh key and an expiry time ten minutes later. The guest gets the read-back. Then the graph reaches `confirm_gate` and **pauses**. No booking exists yet.

### Turn 3: "yes"

The next message resumes the paused graph. Code recognises the plain "yes" without a model call. The `execute` node writes the booking, its extras, an audit row and a tool-log row in one transaction. PostgreSQL sends a notification, and the manager's room grid turns red within moments, without a page refresh.

In that test run this third turn took 0.1 seconds, because no model was needed. The two earlier turns took 32 and 44 seconds, all on the free NVIDIA service, with other calls running at the same time. [Chapter 7](07-llm-gateway.md) explains why speed depends so much on the provider.

## 2.6 Laptop and cloud side by side

| Part | On a laptop | On Azure |
|---|---|---|
| Web app | Vite development server on port 5173 | Container app `ca-hotelflow-web`, public |
| Backend | uvicorn on port 8000 | Container app `ca-hotelflow-api`, not public |
| Database | Docker container | PostgreSQL Flexible Server |
| Photos | Folder `media/` | Blob Storage |
| Summary job | Runs every 60 seconds | Container Apps job, every 15 minutes |
| Langfuse | Docker containers | Langfuse Cloud (EU) |
| MLflow | Docker container on port 5000 | Not deployed. It is only used for evaluations |

The code is the same in both places. Only the settings change.

## Remember this

- One request path: browser → nginx → FastAPI → session → graph → tools and models → PostgreSQL.
- PostgreSQL holds everything: business data, document vectors and the paused graphs.
- Only one file talks to language models: `hotelflow/llm/gateway.py`.
