# 3. Repo tour

[Guide index](00-index.md) · Previous: [2. Architecture overview](02-architecture.md) · Next: [4. Backend](04-backend.md)

**What and why, in three sentences.** The repository holds everything in one place: backend, frontend, prompts, tests, evaluations, infrastructure and documents. This is called a monorepo. One pull request can therefore change the code, its test and its documentation together.

A **repository** (repo) is a project folder tracked by Git. A **pull request** (PR) is a proposed change that is reviewed and tested before it joins the `main` branch.

---

## 3.1 The top level

```text
hotelflow/                 repo root
├── SPEC.md                what the system must do (the source of truth)
├── CLAUDE.md              working rules for the coding agent
├── README.md              how to install and run
├── hotelflow/             the whole backend, one Python package
├── web/                   the React frontend
├── prompts/               the text of every LLM prompt
├── evals/                 test questions for the AI, and the programs that score it
├── tests/                 automated code tests
├── notebooks/             one walkthrough per component
├── scripts/               demo.sh and small helpers
├── infra/                 database setup and Azure templates
├── docs/                  decisions, deployment, runbook, test report, this guide
├── .github/workflows/     automation: tests, images, deployment
├── .claude/               settings for the coding agent
├── Dockerfile             recipe for the backend image
├── web/Dockerfile         recipe for the web image
├── docker-compose.yml     local services
├── pyproject.toml         Python dependencies and tool settings
├── uv.lock                exact versions of every Python package
├── alembic.ini            settings for database migrations
└── .env.example           every setting, with comments and without secrets
```

If I may open only five files in the review, I open these:

1. `hotelflow/agents/guest_graph.py`: the whole graph on one page.
2. `hotelflow/agents/reservation.py`: the booking workflow and the confirm gate.
3. `hotelflow/agents/session.py`: checkpointer, resume, lock and duplicates.
4. `hotelflow/tools/booking.py`: the booking engine.
5. `hotelflow/db/migrations/versions/0001_p1_schema.py`: tables, row-level security and the no-overlap rule.

## 3.2 `hotelflow/`: the backend

### `hotelflow/agents/`: the agents (chapter 5)

| File | What it does |
|---|---|
| `hotelflow/agents/guest_graph.py` | Builds the guest graph: all nodes and edges. Also `load_context`, `input_guard` and `output_guard` |
| `hotelflow/agents/state.py` | The shared state (`GuestState`) and the per-turn helpers that are never saved (`GuestDeps`) |
| `hotelflow/agents/session.py` | Handles one message: conversation, lock, duplicate check, checkpointer, resume |
| `hotelflow/agents/coordinator.py` | Makes the plan and runs its tasks in order |
| `hotelflow/agents/concierge.py` | The question-answering agent (ReAct) |
| `hotelflow/agents/reservation.py` | The fixed booking workflow, 11 nodes |
| `hotelflow/agents/responder.py` | Joins several task results into one reply |
| `hotelflow/agents/handoff.py` | Hands the chat to the manager and raises the alert |
| `hotelflow/agents/citations.py` | Adds "Source: …" lines by code |
| `hotelflow/agents/dates.py` | Turns "this weekend" into real dates |
| `hotelflow/agents/manager.py` | The manager's read-only assistant |
| `hotelflow/agents/summary.py` | Writes the four-line summary of a finished chat |

### `hotelflow/tools/`: what agents can use (chapter 6)

| File | What it does |
|---|---|
| `hotelflow/tools/contracts.py` | Input, output and error rules for all 22 tools, and `invoke()`, which runs them |
| `hotelflow/tools/booking.py` | The booking engine: availability, price, create, change, extend, cancel |
| `hotelflow/tools/booking_rules.py` | Pure rules: nights, prices, cutoffs, phone format |
| `hotelflow/tools/proposals.py` | `propose_*`: check and price, but do not write |
| `hotelflow/tools/readback.py` | Exact texts for read-backs and confirmations |
| `hotelflow/tools/rag.py` | The concierge's tool list and tool runner |
| `hotelflow/tools/analytics.py` | The manager agent's read-only reports |
| `hotelflow/tools/alerts.py` | Creates hand-off alerts |
| `hotelflow/tools/context.py` | `ToolContext`: hotel, role and conversation, filled in by code |

### The other backend folders

| Folder | Important files | Chapter |
|---|---|---|
| `hotelflow/api/` | `hotelflow/api/main.py` (start), `hotelflow/api/deps.py` (hotel and staff checks), `hotelflow/api/security.py` (passwords and tokens), `hotelflow/api/live.py` (live updates), `hotelflow/api/chat_view.py` (reply shape), `hotelflow/api/routes/` (addresses) | [4](04-backend.md) |
| `hotelflow/llm/` | `hotelflow/llm/gateway.py`, `hotelflow/llm/prompts.py`, `hotelflow/llm/tracing.py` | [7](07-llm-gateway.md), [6](06-tools-and-prompts.md) |
| `hotelflow/rag/` | `hotelflow/rag/ingest.py`, `hotelflow/rag/chunking.py`, `hotelflow/rag/embed.py`, `hotelflow/rag/retrieve.py`, `hotelflow/rag/coverage.py`, `hotelflow/rag/topics.py` | [8](08-rag.md) |
| `hotelflow/db/` | `hotelflow/db/models.py`, `hotelflow/db/session.py`, `hotelflow/db/migrations/versions/`, `hotelflow/db/seed/` | [9](09-database.md) |
| `hotelflow/guards/` | `hotelflow/guards/input.py`, `hotelflow/guards/injection.py`, `hotelflow/guards/output.py`, `hotelflow/guards/pii.py` | [10](10-safety-and-guardrails.md) |
| `hotelflow/jobs/` | `hotelflow/jobs/conversations.py`, `hotelflow/jobs/__main__.py` | [5](05-langgraph.md) |

Two single files sit next to them. `hotelflow/runtime.py` knows whether the app runs in production. `hotelflow/model_files.py` downloads and checks the two local AI models.

The guard folder is called `guards` and never `guardrails`. A folder with that second name would hide a well-known Python library of the same name.

## 3.3 `web/`: the frontend (chapter 11)

| Path | What it holds |
|---|---|
| `web/src/router.tsx` | Which address shows which page |
| `web/src/api/client.ts` | The list of all API calls as one TypeScript interface |
| `web/src/api/http.ts` and `web/src/api/mock/` | The real version and the pretend version of that interface |
| `web/src/pages/guest/` | The guest chat |
| `web/src/pages/manager/` | The manager portal |
| `web/src/pages/housekeeping/` | The housekeeping view |
| `web/src/pages/signup/` | The 10-step signup |
| `web/src/pages/home/` and `web/src/content/home.ts` | The homepage and its text |
| `web/src/components/` | Shared parts such as `web/src/components/Logo.tsx` |
| `web/src/index.css` | Colours and fonts for light and dark |

## 3.4 `prompts/`, `evals/`, `tests/`, `notebooks/`

- **`prompts/`** has 12 YAML files, one per prompt. YAML is a simple text format for settings.
- **`evals/`** has the question sets (`evals/agent_cases.yaml`, `evals/manager_cases.yaml`, `evals/rag_qa.yaml`, `evals/injection_set.yaml`) and the `evals/run_*.py` programs that score the AI.
- **`tests/`** has `tests/unit/`, `tests/integration/`, `tests/security/` and `tests/concurrency/`. The model is replaced by a fake one there (`tests/fakes.py`), so tests are fast, free and repeatable.
- **`notebooks/`** has 11 Jupyter notebooks, `notebooks/01_rag.ipynb` to `notebooks/11_injection_guard.ipynb`. A **notebook** is a page that mixes text, code and results. They import the real code and never copy it.

## 3.5 `infra/` and `.github/workflows/`

| File | What it does |
|---|---|
| `infra/postgres/init.sql` | Turns on two database extensions on first start |
| `infra/azure/main.bicep`, `infra/azure/web.bicep` | Describe every Azure resource as code |
| `infra/azure/main.bicepparam` | Reads the values for those templates from the environment |
| `infra/azure/what-if.sh` | Shows what Azure would change, without changing it |
| `infra/azure/run-job.sh`, `infra/azure/smoke.sh` | Start a job and wait, and test the live site |
| `.github/workflows/ci.yml` | Tests on every push |
| `.github/workflows/docker.yml` | Builds both images, checks them, and checks the Bicep files |
| `.github/workflows/deploy.yml` | Deploys to Azure |
| `.github/workflows/demo-data.yml` | Cleans or removes demo data, started by hand |

## 3.6 `docs/`

| File | Read it for |
|---|---|
| `docs/decisions.md` | Every technical choice with its reason and the rejected option |
| `docs/test-report.md` | Which acceptance checks are green, and all measured numbers |
| `docs/deployment.md` | The Azure design and its costs |
| `docs/runbook.md` | Daily operation: deploy, roll back, repair |
| `docs/demo-script.md` | The tested demo, written for 18 December and a laptop |
| `docs/code-map.md` | File by file: job, calls, called by |

## 3.7 How to find something fast

```bash
grep -rn "BR-30" hotelflow tests     # everything about one business rule
grep -n "add_node" hotelflow/agents/guest_graph.py
git log --oneline -- hotelflow/agents/citations.py   # why did this file change?
```

Rule numbers appear in the code, the tests and the commits. That is the quickest way from "what the spec says" to "where it is done".

**Known gap between spec and repo.** The folder tree in `SPEC.md` §13 names a few files that do not exist: `hotelflow/tools/extras.py` (extras live in `hotelflow/tools/booking.py`), `hotelflow/db/rls.sql` (the policies are in the migrations) and `.mcp.json`. The code is right and the tree is a planning leftover.

## The running example in files

"Is breakfast available? If yes, book me a Deluxe for this weekend" passes through these files in this order: `web/src/pages/guest/ChatPanel.tsx` → `hotelflow/api/routes/chat.py` → `hotelflow/agents/session.py` → `hotelflow/agents/guest_graph.py` → `hotelflow/agents/coordinator.py` → `hotelflow/agents/concierge.py` → `hotelflow/agents/reservation.py` → `hotelflow/tools/booking.py` → `hotelflow/agents/responder.py` → `hotelflow/api/chat_view.py`.

## Remember this

- `api` receives, `agents` decide, `tools` do, `db` stores.
- Prompts, tests and evaluations are in the same repo as the code.
- `docs/decisions.md` answers almost every "why did you…?" question.
