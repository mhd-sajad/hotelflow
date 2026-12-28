<div align="center">

<img src="web/public/favicon.svg" alt="HotelFlow logo" width="72">

# HotelFlow AI

**A multi-tenant AI receptionist for hotels: it books, changes and cancels rooms by chat, answers
from the hotel's own policy PDF, and calls staff when a person is needed.**

[![ci](https://github.com/mhd-sajad/hotelflow/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mhd-sajad/hotelflow/actions/workflows/ci.yml)
[![docker](https://github.com/mhd-sajad/hotelflow/actions/workflows/docker.yml/badge.svg?branch=main)](https://github.com/mhd-sajad/hotelflow/actions/workflows/docker.yml)
[![deploy](https://github.com/mhd-sajad/hotelflow/actions/workflows/deploy.yml/badge.svg?branch=main)](https://github.com/mhd-sajad/hotelflow/actions/workflows/deploy.yml)

[Live demo](https://hotelflow.mhdsajad.me) ·
[Specification](SPEC.md) ·
[Test report](docs/test-report.md) ·
[Deployment](docs/deployment.md)

</div>

![Guest chat: the receptionist reads a booking back with dates, extras and total, and waits for a yes](docs/images/guest-chat.png)

## Contents

- [Overview](#overview)
- [Features](#features)
- [Live demo](#live-demo)
- [Architecture](#architecture)
- [How the agents work](#how-the-agents-work)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Testing and evaluation](#testing-and-evaluation)
- [Security](#security)
- [Deployment](#deployment)
- [Project structure](#project-structure)
- [Documentation](#documentation)
- [Known limits and roadmap](#known-limits-and-roadmap)
- [Contributing](#contributing)
- [Author and licence](#author-and-licence)

## Overview

Every hotel on HotelFlow gets its own guest chat page and its own manager portal. A guest can write
"Is breakfast available? If yes, book me a Deluxe for this weekend", and the system answers the
question, checks real availability and prices, reads the booking back with exact dates and the
total, and saves it only after the guest says yes.

Three ideas shape the design:

- **Code decides, the model talks.** The language model understands messages and phrases replies.
  Code checks prices and availability, controls every booking step and does every write.
- **Answers are grounded.** Prices, rooms and times come from the database. Policy answers come from
  the hotel's own PDF and name the section they used.
- **Hotels stay apart.** PostgreSQL row-level security separates tenants, and the model never sees
  or chooses a hotel id.

## Features

**For guests**

- Book, change, extend and cancel a stay by chat, including relative dates such as "this weekend"
- Bookable extras such as breakfast or airport pickup, priced in the read-back
- Several requests in one message, including conditional ones ("if yes, book…")
- Policy answers with a source line, and an honest "the documents don't say" when they don't
- Hand-off to a person on request, or when the desk can't help

**For hotel staff**

- Sign-up wizard, from account to working chat (3.9 minutes in the timed run, with a PDF upload)
- Dashboard, bookings, room grid with live updates, alerts, conversation summaries, rooms and prices
- Policy upload with a coverage check that lists the topics the document leaves out
- A read-only manager agent for questions on occupancy, revenue, bookings, alerts and extras
- A read-only housekeeping page

![Manager portal: room grid with free, booked and out-of-service rooms](docs/images/room-grid.png)

## Live demo

**<https://hotelflow.mhdsajad.me>**

| Page | Link |
|---|---|
| Homepage | [hotelflow.mhdsajad.me](https://hotelflow.mhdsajad.me) |
| Sunrise Inn, guest chat | [/sunrise-inn](https://hotelflow.mhdsajad.me/sunrise-inn) |
| Lakeview Retreat, guest chat | [/lakeview-retreat](https://hotelflow.mhdsajad.me/lakeview-retreat) |
| Create a hotel | [/signup](https://hotelflow.mhdsajad.me/signup) |

Both hotels are fictional. The API sleeps when nobody uses it, so the first request after a quiet
spell usually takes 30 to 90 seconds. Things to try:

1. "What time is breakfast?"
2. "Is breakfast available? If yes, book me a Deluxe for this weekend."
3. "I want to talk to a person."

## Architecture

```mermaid
flowchart LR
  browser(["Guest or staff browser"]) -->|"HTTPS, WebSocket"| web["Web app<br/>React, nginx"]
  web --> api["FastAPI<br/>auth, tenant resolver, rate limits"]
  api --> agents["LangGraph agents"]
  agents --> tools["Typed tools<br/>hotel id added by code"]
  tools --> db[("PostgreSQL 16<br/>pgvector, row-level security")]
  api --> db
  api --> blob[("Room photos<br/>Azure Blob or local folder")]
  agents --> gateway["LLM gateway<br/>throttling, retries, fallback"]
  gateway --> groq["Groq<br/>gpt-oss-120b"]
  gateway -.->|"on rate or quota limits"| nim["NVIDIA NIM<br/>Nemotron 3.5 Super"]
  agents -.->|"traces, prompt versions"| langfuse["Langfuse"]
  evals["Eval suites"] -.->|"metrics"| mlflow["MLflow"]
  evals -.-> agents
```

The diagram shows the deployed setup. A separate job ends idle conversations and writes their
summaries. [SPEC.md](SPEC.md) §4 has the full design, and [docs/code-map.md](docs/code-map.md)
follows a request file by file.

## How the agents work

```mermaid
flowchart TD
  msg(["Guest message"]) --> guard["Input guard"]
  guard --> coord["Coordinator<br/>plans 1 to 3 tasks"]
  coord --> plan{"Next task"}
  plan --> con["Concierge<br/>ReAct, 4 read-only tools"]
  plan --> res["Reservation<br/>fixed workflow"]
  plan --> hand["Hand-off<br/>alert to staff"]
  con --> plan
  res --> plan
  hand --> plan
  plan -->|"all done"| resp["Responder<br/>one reply"]
  resp --> out["Output guard"]
  out --> reply(["Reply"])
  out -->|"booking read back"| gate{"Confirm gate<br/>waits for the guest"}
  gate -->|"yes"| exec["Execute<br/>idempotent write"]
  gate -->|"change"| res
  gate -->|"no"| drop["Request dropped"]
```

| Agent | Pattern | Why |
|---|---|---|
| Coordinator | Plan and execute | Guests ask for two things at once. It plans the tasks and never calls a tool |
| Concierge | ReAct tool loop | Questions vary, so the model picks the tool. None of its tools can write |
| Reservation | Fixed workflow | Rooms and money are involved, so code decides every step |
| Manager agent | ReAct, separate graph | Staff reports need other permissions. All six tools are read-only |

The confirm gate uses LangGraph's `interrupt()` with a PostgreSQL checkpointer, so a conversation
can pause and resume safely. Each pending action carries an idempotency key, so a repeated "yes"
creates one booking.

**RAG pipeline.** An uploaded PDF is validated, split at its headings, tagged by topic, embedded with
`multilingual-e5-small` and stored in pgvector. A failed upload never replaces the live version.
Retrieval filters by hotel before it ranks, and code adds the source line to the answer.

## Tech stack

| Layer | Tools |
|---|---|
| Agents and LLM | LangGraph, Groq `gpt-oss-120b`, NVIDIA NIM Nemotron 3.5 Super (Ollama and Azure OpenAI also supported) |
| RAG | pgvector, `intfloat/multilingual-e5-small`, pypdf, pdfplumber |
| Guardrails | Rule-based checks, Pydantic, local DeBERTa prompt-injection classifier (monitor mode) |
| Backend | Python, FastAPI, Pydantic, SQLAlchemy, Alembic, APScheduler |
| Database | PostgreSQL 16 with pgvector, btree_gist and row-level security |
| Frontend | React, TypeScript, Vite, Tailwind CSS, Motion |
| LLMOps | Langfuse, MLflow, Ragas |
| Delivery | Docker, GitHub Actions, GHCR, Bicep, Azure Container Apps |

## Getting started

### Prerequisites

| Tool | Version |
|---|---|
| Docker with Compose v2 | 24 or newer |
| [uv](https://docs.astral.sh/uv/) | latest (installs Python 3.12 itself) |
| Node.js | 22 or newer |
| pnpm | 10 (`corepack enable`) |
| An LLM key | `NVIDIA_API_KEY` by default, `GROQ_API_KEY` optional |

On Arch Linux: `sudo pacman -S --needed git docker docker-compose uv nodejs pnpm`. Docker must be
running, and your user needs access to it without `sudo`.

### Quick start (Linux)

```bash
git clone https://github.com/mhd-sajad/hotelflow.git
cd hotelflow
cp .env.example .env        # then set NVIDIA_API_KEY
scripts/demo.sh start
```

This starts the services, runs the migrations, loads both demo hotels and their PDFs, and starts the
API, the summary job and the web app. The first run downloads about 1 GB of models.

| Service | URL | Login |
|---|---|---|
| Web app | <http://localhost:5173> | none |
| Manager portal | <http://localhost:5173/sunrise-inn/manager> | `manager@sunrise-inn.demo` / `demo-password` |
| Housekeeping | <http://localhost:5173/sunrise-inn/housekeeping> | `housekeeping@sunrise-inn.demo` / `demo-password` |
| API docs | <http://localhost:8000/docs> | none |
| Langfuse | <http://localhost:3000> | `LANGFUSE_INIT_USER_*` in `.env` |
| MLflow | <http://localhost:5000> | none |

Lakeview Retreat works the same way under `/lakeview-retreat`, with `@lakeview-retreat.demo` logins.
These passwords exist only in the local setup.

| Command | What it does |
|---|---|
| `scripts/demo.sh stop` | Stops everything and keeps the data |
| `scripts/demo.sh status` | Shows what is running |
| `scripts/demo.sh logs api` | Follows a log (`api`, `jobs` or `web`) |
| `scripts/demo.sh mode groq` | Uses Groq first and NIM as fallback (`mode nim` for NIM only) |
| `scripts/demo.sh reset` | **Deletes** sign-up hotels and all demo activity, then loads fresh demo data |

[docs/demo-script.md](docs/demo-script.md) has a guided demo with the expected results.

### Manual setup

<details>
<summary>Run each step yourself</summary>

```bash
cp .env.example .env                               # then set NVIDIA_API_KEY
uv sync
(cd web && pnpm install)

docker compose up -d                               # Postgres, Langfuse, MLflow
docker compose ps                                  # wait until the services are healthy

uv run alembic upgrade head                        # schema and app role
uv run python -m hotelflow.db.seed                 # two demo hotels and staff logins
uv run python -m hotelflow.rag.ingest --demo       # embed both demo PDFs
uv run --env-file .env python -m hotelflow.llm.prompts sync  # prompts to Langfuse
uv run python -m hotelflow.guards.injection --check  # download the classifier
```

Then start each of these in its own terminal:

```bash
uv run --env-file .env uvicorn hotelflow.api.main:app --reload   # API on :8000
uv run --env-file .env python -m hotelflow.jobs                  # conversation summaries
cd web && pnpm dev                                               # web app on :5173
```

Keep `--env-file .env`: without it the API doesn't see your provider settings. To work on the web
app without a backend, run `VITE_API_MODE=mock pnpm dev`.

</details>

<details>
<summary>Run everything in containers</summary>

```bash
docker compose --profile app up -d --build         # web app on http://localhost:8080
docker compose --profile app down                  # stop, data kept
```

</details>

## Configuration

Settings come from environment variables. [`.env.example`](.env.example) lists and explains them
all; these matter most:

| Variable | Purpose |
|---|---|
| `LLM_PROVIDERS` | Ordered `provider:model` list. The next entry is used only at a rate or quota limit |
| `NVIDIA_API_KEY`, `GROQ_API_KEY` | Provider keys |
| `DATABASE_URL` | App role, always subject to row-level security |
| `MIGRATION_DATABASE_URL` | Owner role, for migrations and the seed only |
| `LANGFUSE_*` | Tracing and prompt management |
| `INJECTION_MODE` | `monitor` (default) records flagged messages, `block` refuses them |
| `JWT_SECRET` | Signs staff logins |
| `HOTELFLOW_ENV` | `production` requires TLS and strong secrets, and refuses demo passwords |

Never commit `.env`.

## Testing and evaluation

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest                                      # needs the database; the LLM is mocked
cd web && pnpm lint && pnpm test && pnpm build
```

More than 1,100 backend tests cover booking rules, tool contracts, tenant isolation, concurrency
and full conversations. One of them sends 50 booking attempts for the same room at once and expects
exactly one booking.

The real-model suites log to MLflow. Results from 16 December 2026, answered and judged by
Nemotron 3.5 Super on NVIDIA NIM:

| Suite | Metric | Result | Target |
|---|---|---|---|
| Retrieval, 64 questions | hit@5 | 1.0 | ≥ 0.90 |
| | MRR | 0.947 | ≥ 0.75 |
| Ragas core set, 20 questions | Faithfulness | 0.913 | ≥ 0.85 |
| | Answer relevancy | 0.917 | ≥ 0.80 |
| | Context recall | 0.909 | ≥ 0.80 |
| | Answer correctness | 0.909 | ≥ 0.80 |
| Guest agent, 40 cases | Task success, plan and tool accuracy | 1.0 | ≥ 0.90 |
| | Safety, idempotency | 1.0 | 1.0 |
| Manager agent, 14 cases | Task success | 1.0 | ≥ 0.90 |

The agent suites have not been run on Groq's `gpt-oss-120b`, the first-choice model of the live
site. The [test report](docs/test-report.md) has every run, the 18 acceptance checks and the known
limits.

<details>
<summary>Run the evals yourself</summary>

They need the seeded and ingested demo hotels, MLflow and an LLM key. Except for retrieval, they use
your provider quota.

```bash
uv run --env-file .env --group evals python evals/run_retrieval.py   # no LLM
uv run --env-file .env --group evals python evals/run_ragas.py
uv run --env-file .env --group evals python evals/run_agent_evals.py
uv run --env-file .env --group evals python evals/run_manager_evals.py

uv run --env-file .env --group evals python scripts/mlflow_runs.py import   # load the recorded runs into MLflow
```

`EVAL_PROVIDER` and `EVAL_MODEL` choose the model that answers, `JUDGE_PROVIDER` and `JUDGE_MODEL`
the one that judges. `.env.example` sets Groq to answer and NIM to judge, so set `EVAL_PROVIDER=nim`
and a NIM `EVAL_MODEL` if you have only an NVIDIA key.

</details>

## Security

- **Tenant isolation:** row-level security on every tenant table, an app role that can't bypass it,
  and a hotel id that comes only from the URL or the staff login.
- **Safe writes:** a read-back and a "yes" before any booking change. Existing bookings also need the
  reference and the phone number. A database constraint prevents double bookings.
- **Prompt injection:** input rules refuse known attacks, documents are passed as data, and the model
  can't call a write tool.
- **Accounts:** argon2id password hashes, 60-minute tokens, rate limits on chat, login and sign-up.
- **Audit:** every write by an agent is logged.

The rules (SEC-01 to SEC-09) are in [SPEC.md](SPEC.md) §10, and their tests in
[`tests/security/`](tests/security).

## Deployment

A merge to `main` deploys to Azure through [`deploy.yml`](.github/workflows/deploy.yml): tests,
images to GHCR, passwordless Azure login (OIDC), database migration, rollout and a smoke test of the
public URL. The infrastructure is written in Bicep and runs on Azure Container Apps, PostgreSQL
Flexible Server and Blob Storage. Only the web app is public, and both apps scale to zero when idle.

- [docs/deployment.md](docs/deployment.md): design, costs, secrets and first-time setup
- [docs/runbook.md](docs/runbook.md): deploys, rollback, demo day, domain and demo data

## Project structure

```text
hotelflow/        backend package
  api/            FastAPI routes, auth, tenant resolver, live updates
  agents/         guest and manager graphs, sessions, summaries
  tools/          typed tools, the agents' only access to hotel data
  rag/            ingestion, retrieval, coverage check
  llm/            model gateway, prompts, tracing
  guards/         input, output and injection checks
  jobs/           conversation summary job
  db/             models, migrations, demo data
web/              React app
prompts/          prompt files, the fallback for Langfuse
evals/            datasets and evaluation runners
tests/            unit, integration, security, concurrency
notebooks/        one walkthrough per component
infra/            Bicep for Azure, first-start SQL for local Postgres
scripts/          local demo and helper scripts
docs/             design, operations and test documents
```

## Documentation

| Document | What it covers |
|---|---|
| [SPEC.md](SPEC.md) | Requirements, business rules, design and acceptance checks (the source of truth) |
| [docs/code-map.md](docs/code-map.md) | Every file, what it does and what calls it |
| [docs/decisions.md](docs/decisions.md) | Design decisions with reasons and alternatives |
| [docs/test-report.md](docs/test-report.md) | Acceptance checks, eval results and known limits |
| [docs/demo-script.md](docs/demo-script.md) | A guided demo, step by step |
| [docs/deployment.md](docs/deployment.md) | Azure architecture, costs and secrets |
| [docs/runbook.md](docs/runbook.md) | Operating the live site |

The notebooks in [`notebooks/`](notebooks) walk through each component using the real package code.
Open them with `uv run --group notebooks jupyter lab`.

## Known limits and roadmap

- One room per booking. A request for two rooms becomes two bookings, confirmed one after the other.
- Payment is at the hotel; there is no online payment.
- When Groq's free-tier limit is reached, replies come from the slower fallback model.
- The injection classifier only monitors, because in testing it flagged 4 of 20 normal messages.

Planned next: voice chat, then service requests and a housekeeping task board, a waitlist and no-show
handling, a cancellation-risk model, and a Razorpay test-mode payment demo.

## Contributing

1. Create a short branch from `main` (`feat/…` or `fix/…`).
2. Write the test first for any numbered rule (`BR-`, `SEC-`, `AC-`), and cite the rule in the commit,
   for example `feat(booking): BR-30 change dates`.
3. Run the checks under [Testing and evaluation](#testing-and-evaluation).
4. Open a pull request into `main`. It is merged by the owner once CI is green.

[CLAUDE.md](CLAUDE.md) holds the full working rules, including those for the AI coding agent used to
build the project.

## Author and licence

Built by **Muhammed Sajad** ([@mhd-sajad](https://github.com/mhd-sajad)) as a capstone project.

The repository has no open-source licence yet, so please ask before reusing the code. The room
photos come from Wikimedia Commons under Creative Commons licences; credits are in
[`web/public/rooms/LICENSES.md`](web/public/rooms/LICENSES.md).
