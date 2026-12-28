# HotelFlow AI

A multi-tenant AI hotel receptionist: each hotel gets a guest chat that books, changes and cancels
stays (confirm-before-write), answers policy questions from the hotel's own PDF, and hands off to
staff, plus a manager portal. Built with FastAPI, LangGraph, PostgreSQL 16 + pgvector + RLS,
Langfuse, MLflow and React.

- [`SPEC.md`](SPEC.md) is the source of truth (v1.6).
- [`CLAUDE.md`](CLAUDE.md) holds the working rules for the coding agent.
- [`docs/decisions.md`](docs/decisions.md) logs every choice the spec does not dictate.
- [`docs/guide/`](docs/guide/00-index.md) is the study guide: the whole project in simple English, 19 chapters.

## Prerequisites

| Tool | Version | Install |
|---|---|---|
| Git | any recent | |
| Docker + Docker Compose v2 | Docker 24+ | <https://docs.docker.com/get-docker/> |
| uv | latest | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Node.js | 22+ | <https://nodejs.org> |
| pnpm | 10 | `corepack enable` (uses the version pinned in `web/package.json`) |

uv installs the right Python (3.12, from `.python-version`) by itself.

## Run the demo (one command, Arch Linux)

For the Fri 18 Dec demo everything runs on one laptop (Azure comes after submission).
What to type during the demo, step by step with the expected results: [docs/demo-script.md](docs/demo-script.md).

```bash
# once: tools, Docker without sudo (log out and in after usermod)
sudo pacman -S --needed git docker docker-compose uv nodejs pnpm
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"

# once: clone and add your keys
git clone https://github.com/mhd-sajad/hotelflow.git && cd hotelflow
cp .env.example .env            # then set NVIDIA_API_KEY (and GROQ_API_KEY for demo day)

scripts/demo.sh start           # everything below, then prints the URLs and logins
scripts/demo.sh stop            # stops web, job, API and the Docker services (data kept)
```

`start` brings up Postgres, Langfuse and MLflow and waits until the database is healthy, then
runs the migrations, seeds both demo hotels with their staff logins, ingests the two policy PDFs
(an unchanged PDF is skipped), loads the prompt-injection classifier, syncs the prompts to
Langfuse, and starts the API (`uv run --env-file .env uvicorn …`), the BR-42 conversation job
(`python -m hotelflow.jobs`) and the web app. The first run downloads the e5 embedding model and
the classifier (about 1 GB in all); later starts take under a minute. Running `start` again
skips whatever is already up. Before starting the apps it runs the demo pre-flight check
(`python -m hotelflow.db.seed.demo check`): it prints `OK`, or which rooms the demo script needs
are taken; `scripts/demo.sh reset` fixes that.

| Command | What it does |
|---|---|
| `scripts/demo.sh mode nim` | Practice: NVIDIA NIM Nemotron 3.5 Super only. Groq is never called. |
| `scripts/demo.sh mode groq` | Demo day: Groq `openai/gpt-oss-120b` first, NIM only when Groq answers 429/quota. |
| `scripts/demo.sh mode` | Shows the current mode. |
| `scripts/demo.sh status` | What is running, and the mode. |
| `scripts/demo.sh reset` | Fresh demo data (**deletes data**): removes sign-up test hotels and every booking, chat and alert of the two demo hotels, re-seeds them, re-ingests the PDFs, frees the rooms `docs/demo-script.md` books and runs the pre-flight check. |
| `scripts/demo.sh logs api` | Follows a log (`api`, `jobs` or `web`; files in `.run/`). |

`mode` rewrites `LLM_PROVIDERS` in `.env` (the old file is kept as `.env.bak`) and restarts the
API and the job if they are running, so the switch takes effect at once. A value exported in your
shell overrides `.env`, so `start` warns if `LLM_PROVIDERS` is exported. `INFRA=none
scripts/demo.sh start` uses a Postgres you run yourself, without Docker, Langfuse or MLflow.

**MLflow experiments (AC-09).** The final eval runs (16 Dec regression run on NIM) were made in a
cloud sandbox; they are kept in `docs/mlflow/final-runs.json`. With MLflow up (`start` brings it
up), copy them into it once:

```bash
uv run --group evals python scripts/mlflow_runs.py import   # then open http://localhost:5000
```

It adds the runs tagged `final=true` to the experiments `hotelflow-rag`, `hotelflow-agents`,
`hotelflow-manager` and `hotelflow-guards` (`--all` also adds the older runs the test report
cites). Running it again skips runs that are already there. Metrics, params and tags are copied,
artifact files are not.

The step-by-step commands below do the same by hand.

## Docker images (for hosting after submission)

These images are for the hosting session after submission. The demo uses `scripts/demo.sh`,
not these images, and a plain `docker compose up` doesn't start them.

```bash
docker compose --profile app up -d --build   # db + Langfuse + MLflow + setup, api, jobs, web
# web on http://localhost:8080 (nginx; /api and /media go to the api container)
docker compose --profile app down            # stop (volumes kept)
```

- `Dockerfile` (API): uv, CPU torch from the lockfile, runs as a non-root user, healthcheck on
  `/health`. No `.env` or keys inside: settings come from the environment at run time (compose
  passes `.env`). The e5 embedder and the injection classifier are downloaded at first start into
  the `hf_models` volume. The same image runs the BR-42 job (`python -m hotelflow.jobs`) and
  `setup` (migrations, seed, demo PDFs).
- `web/Dockerfile`: pnpm build served by nginx on :8080 as a non-root user; `API_URL` (default
  `http://api:8000`) is set at run time.
- CI (`.github/workflows/docker.yml`) builds both images on every push and PR; nothing is pushed.

## 1. Clone

```bash
git clone https://github.com/mhd-sajad/hotelflow.git
cd hotelflow
cp .env.example .env          # local defaults work as-is; never commit .env
```

## 2. Set up

```bash
uv sync                       # creates .venv with the backend + dev tools
cd web && pnpm install && cd ..
```

## 3. Start everything

```bash
# Infrastructure: Postgres 16 + pgvector, Langfuse (+ ClickHouse, Redis, MinIO), MLflow
docker compose up -d
docker compose ps             # wait until db, clickhouse, redis, minio show "healthy"

# Database: migrate (owner role) and seed the two demo hotels
uv run alembic upgrade head
uv run python -m hotelflow.db.seed          # hotels + staff logins (table below); add --reset to recreate them
uv run python -m hotelflow.rag.ingest --demo   # embed both demo PDFs (downloads e5, ~470 MB, once)

# Prompts: push prompts/*.yaml to Langfuse prompt management (label "production")
uv run python -m hotelflow.llm.prompts sync

# Backend API (new terminal). --env-file loads .env: without it the API gets no
# LLM_PROVIDERS / NVIDIA_API_KEY and quietly falls back to its default provider (Groq).
uv run --env-file .env uvicorn hotelflow.api.main:app --reload

# Web app (new terminal). Uses the API on :8000 (proxied); VITE_API_MODE=mock runs without a backend
cd web && pnpm dev
```

| Service | URL | Login |
|---|---|---|
| API health | <http://localhost:8000/health> | |
| API docs | <http://localhost:8000/docs> | |
| Web app | <http://localhost:5173> | |
| Sunrise Inn manager portal | <http://localhost:5173/sunrise-inn/manager> | `manager@sunrise-inn.demo` / `demo-password` |
| Sunrise Inn housekeeping | <http://localhost:5173/sunrise-inn/housekeeping> | `housekeeping@sunrise-inn.demo` / `demo-password` |
| Lakeview Retreat manager portal | <http://localhost:5173/lakeview-retreat/manager> | `manager@lakeview-retreat.demo` / `demo-password` |
| Lakeview Retreat housekeeping | <http://localhost:5173/lakeview-retreat/housekeeping> | `housekeeping@lakeview-retreat.demo` / `demo-password` |
| Langfuse | <http://localhost:3000> | `LANGFUSE_INIT_USER_EMAIL` / `LANGFUSE_INIT_USER_PASSWORD` from `.env` |
| MLflow | <http://localhost:5000> | |
| Postgres | `localhost:5432`, db `hotelflow` | owner `hotelflow` / `hotelflow`; app role `hotelflow_app` / `hotelflow_app` |

The four staff logins are created by the seed (an existing database gets them on the next
seed run, no `--reset` needed). They are public demo passwords for the local demo only.

Langfuse takes a minute on first start (it runs its migrations). It creates the project and the
API keys in `.env`, so the app can send traces with no manual setup.

Stop with `docker compose down`; add `-v` to also delete all data volumes.

### Database roles

| Role | URL | Used by |
|---|---|---|
| `hotelflow` (owner) | `MIGRATION_DATABASE_URL` | Alembic migrations, seed |
| `hotelflow_app` | `DATABASE_URL` | API, tools, tests. No `BYPASSRLS`, owns nothing, so row-level security always applies |

Every tenant query goes through `hotelflow.db.session.tenant_session(hotel_id)`, which runs
`SET LOCAL app.hotel_id` first. The migration creates `hotelflow_app`; `alembic upgrade head`
sets its password from `DATABASE_URL`, so an existing Docker volume needs no manual step.

## Review notebooks

Each component has a walkthrough notebook that imports the real package code (SPEC §17.1):
`notebooks/01_rag.ipynb` (PDF → sections → chunks → embeddings → retrieval → coverage check),
`notebooks/02_concierge.ipynb` (tools, prompt, graph, full turns, call budget, traces) and
`notebooks/03_rag_upgrade.ipynb` (ingestion stages, statuses, dedupe, version switch, failed upload,
topic filter, manager-FAQ precedence, Level 1 metrics; writes only to a scratch hotel) and
`notebooks/04_extras_contracts.ipynb` (extras tables, pricing, quotes, tool contracts; no LLM),
`notebooks/05_reservation.ipynb` (reservation workflow, confirm gate, sessions) and
`notebooks/06_api.ipynb` (tenant resolver lookups, sign-up, login, JWT, guest chat cards, rate limits;
scratch hotels; section 5 calls the model, use NIM in `.env`). After
the setup above and `python -m hotelflow.rag.ingest --demo`:

```bash
uv sync --group notebooks                 # once: notebook tools into .venv
uv run --group notebooks jupyter lab      # Jupyter Lab
```

**VS Code:** open the repo folder, open a notebook, and pick the kernel `.venv/bin/python`
(Select Kernel → Python Environments) after the `uv sync` above. The first cell of each notebook
loads `.env` from the repo root (python-dotenv) before importing `hotelflow`, so the same keys work
in VS Code and Jupyter Lab; variables already set in the environment win over the file.

CI runs the notebooks as a smoke test with a mocked LLM and hash embeddings
(`notebooks/smoke.py`; it refuses to run outside CI without `--force`, because it re-ingests
Lakeview with hash vectors). Clear outputs before committing a notebook. `docs/code-map.md` shows every file, what it calls and
what calls it.

## LLM provider

`LLM_PROVIDERS` is an ordered list (`provider:model,...`); the next provider is used only when
one answers 429/quota. `scripts/demo.sh mode nim|groq` sets it (see "Run the demo"). Without it,
the single `LLM_PROVIDER` (`groq`, `nim`, `ollama` or `azure`) + `LLM_MODEL` is used. Keys:
`NVIDIA_API_KEY` for NIM, `GROQ_API_KEY` for Groq, both in `.env`. Every model call goes through
`hotelflow/llm/gateway.py` (retries on rate limits, per-conversation call budget
`LLM_CALL_BUDGET`, Langfuse tracing when the `LANGFUSE_*` keys are set).

## Checks (same as CI)

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy                   # non-strict, report-only for now
uv run pytest                 # needs the db service; the LLM is mocked, no API key needed
cd web && pnpm lint && pnpm test && pnpm build
```

Real-LLM evals (the `evals` CI job; need `GROQ_API_KEY`, the seeded + ingested demo hotels):

```bash
uv run pytest -m llm tests                           # AC-12 coverage judge on the real model
uv run --group evals python evals/run_ragas.py       # Ragas baseline → MLflow (MLFLOW_TRACKING_URI)
```

## Repository layout

```
hotelflow/            all backend code, one Python package (SPEC §13)
  api/ agents/ tools/ llm/ rag/ guards/ db/
prompts/              git fallback for Langfuse-managed prompts
evals/                agent cases + Ragas suites
tests/                unit/ integration/ security/ concurrency/
web/                  React + Vite + TypeScript
infra/postgres/       first-start SQL (extensions, Langfuse database)
docs/                 decision log, test report
.claude/              Claude Code subagents (test-writer, security-reviewer) and the ruff hook
```

Guardrail code lives in `hotelflow/guards/`: a folder named `guardrails` would shadow the
Guardrails AI library.

## Workflow

Short branches, pull request into `main`, the owner merges when CI is green, and `main` deploys.
Commit messages cite the rule they implement, e.g. `feat(booking): BR-30 change dates`.
