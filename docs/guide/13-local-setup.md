# 13. Local setup from zero

[Guide index](00-index.md) · Previous: [12. Testing and evaluation](12-testing-and-evaluation.md) · Next: [14. Infrastructure and deployment](14-infrastructure-and-deployment.md)

**What and why, in three sentences.** The whole system runs on one laptop, with the same code as in the cloud. A script, `scripts/demo.sh`, does almost everything with one command. This chapter shows the short way, the manual way, and what each dependency is for.

Main files: `scripts/demo.sh`, `docker-compose.yml`, `.env.example`, `README.md`, `docs/demo-script.md`.

---

## 13.1 What must be installed

| Tool | Version | Why |
|---|---|---|
| Git | any recent | Get the code |
| Docker + Docker Compose v2 | Docker 24+ | Runs PostgreSQL, Langfuse and MLflow without installing them |
| uv | latest | Installs Python 3.12 and all Python packages |
| Node.js | 22+ | Runs the frontend tools |
| pnpm | 10 | Installs the frontend packages. Comes with Node through `corepack enable` |

> **Docker** runs programs in **containers**: closed boxes that hold everything the program needs. **Docker Compose** starts several containers from one file.

You also need one free API key: **NVIDIA NIM** (`NVIDIA_API_KEY`). A Groq key is optional for practice and needed for the Groq mode.

Plan for about 1 GB of downloads for the two local AI models on the first start, plus the Docker images and Python packages.

## 13.2 The short way

```bash
git clone https://github.com/mhd-sajad/hotelflow.git
cd hotelflow
cp .env.example .env            # then write your NVIDIA_API_KEY into .env
scripts/demo.sh start
```

`start` does this:

1. Checks that the tools are installed.
2. Starts the containers and waits for the database.
3. Installs Python and frontend packages.
4. Runs the migrations.
5. Creates the two demo hotels.
6. Reads in the two demo PDFs.
7. Loads the injection classifier.
8. Sends the prompts to Langfuse.
9. Checks that the rooms for the demo script are free.
10. Starts the API, the summary job and the web app.

Then open <http://localhost:5173/sunrise-inn> and type: "Is breakfast available? If yes, book me a Deluxe for this weekend".

| Command | What it does |
|---|---|
| `scripts/demo.sh status` | What is running |
| `scripts/demo.sh logs api` | Show a log (`api`, `jobs` or `web`) |
| `scripts/demo.sh mode nim` | Use only NVIDIA NIM (practice) |
| `scripts/demo.sh mode groq` | Use Groq first, NIM as fallback |
| `scripts/demo.sh reset` | **Deletes data** and creates fresh demo data |
| `scripts/demo.sh stop` | Stop everything, keep the data |

## 13.3 The manual way

This is good to know, because it shows the order of things.

```bash
# 1. Packages
uv sync
cd web && pnpm install && cd ..

# 2. Services: PostgreSQL, Langfuse, MLflow
docker compose up -d
docker compose ps

# 3. Database structure and demo data
uv run alembic upgrade head
uv run python -m hotelflow.db.seed
uv run python -m hotelflow.rag.ingest --demo

# 4. Prompts to Langfuse
uv run python -m hotelflow.llm.prompts sync

# 5. Backend (keep this terminal open)
uv run --env-file .env uvicorn hotelflow.api.main:app --reload

# 6. Frontend (second terminal)
cd web && pnpm dev

# 7. Summary job (third terminal, optional)
uv run --env-file .env python -m hotelflow.jobs
```

**A trap:** without `--env-file .env` the API does not get your keys and model settings.

## 13.4 Addresses

| Service | Address | Login on the laptop |
|---|---|---|
| Guest chat | <http://localhost:5173/sunrise-inn> | none |
| Manager portal | <http://localhost:5173/sunrise-inn/manager> | `manager@sunrise-inn.demo` / `demo-password` |
| Housekeeping | <http://localhost:5173/sunrise-inn/housekeeping> | `housekeeping@sunrise-inn.demo` / `demo-password` |
| API documentation | <http://localhost:8000/docs> | none |
| Langfuse | <http://localhost:3000> | from `.env` |
| MLflow | <http://localhost:5000> | none |
| PostgreSQL | `localhost:5432` | from `.env` |

`demo-password` works only on a laptop. In production the seed refuses it.

## 13.5 The most important settings

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | Database address for the app role `hotelflow_app` |
| `MIGRATION_DATABASE_URL` | Database address for the owner. Only for migrations and seed |
| `LLM_PROVIDERS` | Providers and models in order |
| `GROQ_API_KEY`, `NVIDIA_API_KEY` | Keys for the model services |
| `JWT_SECRET` | Signs the staff logins |
| `INJECTION_MODE` | `monitor` or `block` |
| `RAG_SIM_THRESHOLD` | Similarity limit, 0.78 |
| `LANGFUSE_HOST` and the two Langfuse keys | Where traces go |
| `HOTELFLOW_ENV` | `local` or `production` |

`.env` holds secrets. Git ignores it, and it must never be committed. `.env.example` has every variable without secrets.

## 13.6 "The local dependencies" the examiner mentioned

The repository has no note about which local dependencies the examiner meant. So check your own notes from the meeting. This is the full list of what the system needs **on the machine** when it runs locally, so that you can answer either way:

| Group | Dependency | Why it is there | In the cloud |
|---|---|---|---|
| **Services in Docker** | `pgvector/pgvector:0.8.2-pg16` | PostgreSQL 16 with vector search | PostgreSQL Flexible Server |
| | Langfuse 4.95.0 (web and worker) | Traces and prompts | Langfuse Cloud |
| | ClickHouse, Redis 7, MinIO | Langfuse needs these three: a database for analysis, a queue, and file storage | not needed |
| | MLflow 3.18.1 | Evaluation results | not deployed |
| **Local AI models** | `intfloat/multilingual-e5-small` | Embeddings for the search, about 470 MB | built into the API image |
| | `protectai/deberta-v3-base-prompt-injection-v2` | Injection classifier, about 700 MB | built into the API image |
| **Language tools** | Python 3.12 through uv, Node 22, pnpm 10 | Run and build the code | inside the images |
| **Outside services** | Groq and NVIDIA NIM | The large language models. **These are not local** | the same |

If the question is "Can it run fully offline?": almost. The database, the search and the classifier are local. The large models are not. The gateway also supports **Ollama**, which runs a model on the laptop (leave `LLM_PROVIDERS` empty and set `LLM_PROVIDER=ollama`). The recorded evaluations did not use Ollama, so its quality for this project is not proven.

If the question is "Why Docker?": so that everybody gets the same versions, and PostgreSQL, Langfuse and their helpers start with one command.

## 13.7 Check that it works

```bash
curl http://localhost:8000/health     # the API is alive
curl http://localhost:8000/ready      # the database is ready
uv run pytest tests/unit              # quick code tests
uv run ruff check .                   # code style
```

## 13.8 When something fails

| What you see | Likely reason | What to do |
|---|---|---|
| "Reception is very busy right now" | Wrong or missing model key, or no quota | `scripts/demo.sh logs api`, check `.env` |
| Port already in use | Another program uses 5432, 3000, 5000, 5173 or 8000 | Stop it. `docker compose ps` shows our own |
| The database check fails | Docker is not running | Start Docker, then run `start` again |
| The Deluxe is full in the demo | Random seed bookings | `scripts/demo.sh reset` |
| Very slow answers | NIM is busy | Try `mode groq`, or wait |
| Settings in `.env` have no effect | A variable of the same name is set in the shell | `unset LLM_PROVIDERS` |

**README note.** Some lines in `README.md` are older than the code. It names SPEC v1.6 (now v2.26), and it says that the Docker image downloads the models at first start. Since 19 December they are built into the image. Follow the commands there, and this chapter for the rest.

## Remember this

- One command: `scripts/demo.sh start`. One key is enough: NVIDIA.
- Local: database, search model, classifier, tracing. Remote: the large language models.
- Two database addresses: one for the app, one for migrations.
