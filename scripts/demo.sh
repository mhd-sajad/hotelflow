#!/usr/bin/env bash
# HotelFlow local demo: one command to start everything on a laptop, one to stop it
# (Day 6, owner 15 Dec; AC-10 local part). Written and checked for Arch Linux; any Linux with
# bash, Docker Compose v2, uv and pnpm works.
#
#   scripts/demo.sh start          infra up and healthy, migrations, seed, PDFs, prompts,
#                                  API (--env-file .env), BR-42 job, web; prints URLs + logins
#   scripts/demo.sh stop           stop web, job and API, then the Docker services (data kept)
#   scripts/demo.sh reset          fresh demo data: delete sign-up test hotels and every booking,
#                                  chat and alert of the two demo hotels, re-seed, re-ingest the
#                                  PDFs, free the rooms the demo script books, pre-flight check
#   scripts/demo.sh status         what is running and which LLM mode is set
#   scripts/demo.sh logs [api|jobs|web]   follow a log (default api)
#   scripts/demo.sh mode nim       practice: NVIDIA NIM Nemotron only (Groq is never called)
#   scripts/demo.sh mode groq      demo day: Groq gpt-oss-120b first, NIM on 429/quota only
#
# `mode` rewrites LLM_PROVIDERS in .env (a copy goes to .env.bak) and restarts the API and the
# job if they are running. Set INFRA=none to use a Postgres you run yourself (no Docker,
# no Langfuse/MLflow); DATABASE_URL and MIGRATION_DATABASE_URL in .env must point to it.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/.run"
ENV_FILE="$ROOT/.env"
INFRA="${INFRA:-docker}"
# Without the Docker services there is no Langfuse to send traces to.
[[ "$INFRA" == docker ]] || export LANGFUSE_TRACING_ENABLED=false
API_PORT=8000
WEB_PORT=5173

NIM_MODEL="nvidia/nemotron-3.5-super-vl-120b-a12b"
GROQ_MODEL="openai/gpt-oss-120b"
PROVIDERS_NIM="nim:$NIM_MODEL"
PROVIDERS_GROQ="groq:$GROQ_MODEL,nim:$NIM_MODEL"

cd "$ROOT"

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die() { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }

# Runs a project command with .env loaded, exactly like the API (no shell exports needed).
uvr() { uv run --env-file "$ENV_FILE" "$@"; }

env_value() { # value of KEY in .env ("" when absent); comments after the value are ignored
  local line
  line="$(grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -n 1 || true)"
  line="${line#*=}"
  line="${line%%#*}"
  line="${line%"${line##*[![:space:]]}"}"
  printf '%s' "$line"
}

current_mode() {
  case "$(env_value LLM_PROVIDERS)" in
    "$PROVIDERS_NIM") echo nim ;;
    "$PROVIDERS_GROQ") echo groq ;;
    "") echo "unset (LLM_PROVIDER=$(env_value LLM_PROVIDER))" ;;
    *) echo "custom ($(env_value LLM_PROVIDERS))" ;;
  esac
}

port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

pid_of() { cat "$RUN/$1.pid" 2>/dev/null || true; }

running() {
  local pid
  pid="$(pid_of "$1")"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

# Each service runs in its own session (setsid), so stop can end it with all its children.
launch() { # name, command...
  local name="$1"
  shift
  if running "$name"; then
    say "$name already running (pid $(pid_of "$name"))"
    return
  fi
  mkdir -p "$RUN"
  setsid "$@" >"$RUN/$name.log" 2>&1 </dev/null &
  echo $! >"$RUN/$name.pid"
  say "$name started (pid $!, log .run/$name.log)"
}

halt() { # name
  local name="$1" pid i
  pid="$(pid_of "$name")"
  if [[ -z "$pid" ]] || ! kill -0 "$pid" 2>/dev/null; then
    rm -f "$RUN/$name.pid"
    return
  fi
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  for i in $(seq 1 20); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.5
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$RUN/$name.pid"
  say "$name stopped"
}

wait_for() { # description, seconds, command...
  local what="$1" secs="$2" i
  shift 2
  say "waiting for $what (up to $secs s)"
  for ((i = 0; i < secs; i++)); do
    if "$@" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  return 1
}

db_healthy() {
  local id
  id="$(docker compose ps -q db)"
  [[ -n "$id" ]] && [[ "$(docker inspect -f '{{.State.Health.Status}}' "$id")" == healthy ]]
}

check_tools() {
  local tool
  for tool in uv pnpm node curl setsid; do
    command -v "$tool" >/dev/null || die "$tool is not installed (see README, Prerequisites)"
  done
  if [[ "$INFRA" == docker ]]; then
    command -v docker >/dev/null || die "docker is not installed (sudo pacman -S docker docker-compose)"
    docker info >/dev/null 2>&1 ||
      die "Docker isn't running or you can't use it: sudo systemctl start docker, and add yourself to the docker group"
    docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is missing (sudo pacman -S docker-compose)"
  fi
}

# Resets delete data: only ever on the local demo (docs/deployment.md §4). The Python side
# (seed.demo reset) refuses too; this stops earlier with a clear message.
refuse_production() {
  local env_value="${HOTELFLOW_ENV:-}"
  if [[ -z "$env_value" && -f "$ENV_FILE" ]]; then
    env_value="$(sed -n 's/^HOTELFLOW_ENV=//p' "$ENV_FILE" | tail -n 1 | tr -d '"'"'"' ')"
  fi
  if [[ "$(printf %s "$env_value" | tr '[:upper:]' '[:lower:]')" == production ]]; then
    die "HOTELFLOW_ENV=production: demo.sh $1 is for the local demo only and never touches production data"
  fi
}

check_env() {
  if [[ ! -f "$ENV_FILE" ]]; then
    cp "$ROOT/.env.example" "$ENV_FILE"
    set_mode nim quiet
    die "created .env from .env.example in NIM mode. Put your NVIDIA_API_KEY in .env, then run start again"
  fi
  case "$(current_mode)" in
    nim) [[ -n "$(env_value NVIDIA_API_KEY)" ]] || die "mode nim needs NVIDIA_API_KEY in .env" ;;
    groq)
      [[ -n "$(env_value GROQ_API_KEY)" ]] || die "mode groq needs GROQ_API_KEY in .env"
      [[ -n "$(env_value NVIDIA_API_KEY)" ]] || warn "no NVIDIA_API_KEY: NIM can't take over when Groq hits its limit"
      ;;
    *) warn "LLM mode is $(current_mode); run 'scripts/demo.sh mode nim' (practice) or 'mode groq' (demo)" ;;
  esac
  if [[ -n "${LLM_PROVIDERS:-}" || -n "${LLM_PROVIDER:-}" ]]; then
    warn "LLM_PROVIDER(S) is exported in your shell and overrides .env; run: unset LLM_PROVIDERS LLM_PROVIDER"
  fi
  local secret
  secret="$(env_value JWT_SECRET)"
  if [[ -z "$secret" || "$secret" == change-me ]]; then
    warn "JWT_SECRET is not set: staff logins end whenever the API restarts (fine for a demo)"
  fi
}

infra_up() {
  if [[ "$INFRA" != docker ]]; then
    say "INFRA=$INFRA: using your own Postgres; Langfuse and MLflow are skipped"
    uvr python -c "import os, sqlalchemy as sa; sa.create_engine(os.environ['MIGRATION_DATABASE_URL']).connect().close()" 2>/dev/null ||
      die "can't reach the database in MIGRATION_DATABASE_URL; start your Postgres first"
    return
  fi
  say "starting Postgres, Langfuse and MLflow (docker compose up -d)"
  docker compose up -d
  wait_for "database" 90 db_healthy || die "the database didn't become healthy; see: docker compose logs db"
  say "database healthy"
}

prepare_data() {
  say "installing dependencies (uv sync, pnpm install)"
  uv sync --locked --quiet
  (cd web && pnpm install --frozen-lockfile --silent)
  say "migrations"
  uvr alembic upgrade head
  say "seeding the two demo hotels and their staff logins"
  uvr python -m hotelflow.db.seed
  say "ingesting the demo policy PDFs (unchanged PDFs are skipped; first run downloads e5)"
  uvr python -m hotelflow.rag.ingest --demo
  if [[ "$(env_value INJECTION_CLASSIFIER)" != off ]]; then
    say "loading the prompt-injection classifier (first run downloads about 700 MB)"
    uvr python -m hotelflow.guards.injection --check ||
      warn "classifier check failed; the guard falls back to the rules only (fails open)"
  fi
  if [[ "$INFRA" == docker ]]; then
    if wait_for "Langfuse" 180 curl -fsS "http://localhost:3000/api/public/health"; then
      say "syncing prompts to Langfuse"
      uvr python -m hotelflow.llm.prompts sync || warn "prompt sync failed; the app uses the git copies in prompts/"
    else
      warn "Langfuse isn't up yet: prompts not synced (the app uses prompts/); traces appear once it is"
    fi
  fi
}

preflight() { # rooms that docs/demo-script.md books are free on its dates
  say "demo pre-flight: rooms the demo script needs"
  if ! uvr python -m hotelflow.db.seed.demo check; then
    warn "the demo script would hit a full hotel: run 'scripts/demo.sh reset' (deletes demo data)"
    return 1
  fi
}

reset_data() {
  say "installing dependencies (uv sync)"
  uv sync --locked --quiet
  say "migrations"
  uvr alembic upgrade head
  say "resetting demo data: test hotels deleted, demo hotels re-seeded, demo rooms freed"
  uvr python -m hotelflow.db.seed.demo reset
  say "ingesting the demo policy PDFs again"
  uvr python -m hotelflow.rag.ingest --demo
}

start_apps() {
  if ! running api && port_busy "$API_PORT"; then
    die "port $API_PORT is in use by another program; stop it first"
  fi
  if ! running web && port_busy "$WEB_PORT"; then
    die "port $WEB_PORT is in use by another program; stop it first"
  fi
  launch api uv run --env-file "$ENV_FILE" uvicorn hotelflow.api.main:app --host 127.0.0.1 --port "$API_PORT"
  launch jobs uv run --env-file "$ENV_FILE" python -m hotelflow.jobs
  launch web bash -c "cd '$ROOT/web' && VITE_API_MODE=http exec pnpm exec vite --host 127.0.0.1 --port $WEB_PORT --strictPort"
  wait_for "API" 90 curl -fsS "http://127.0.0.1:$API_PORT/ready" ||
    die "the API didn't become ready; see .run/api.log (scripts/demo.sh logs api)"
  wait_for "web" 60 curl -fsS "http://127.0.0.1:$WEB_PORT/" ||
    die "the web app didn't start; see .run/web.log"
  running jobs || warn "the BR-42 job stopped; see .run/jobs.log"
}

summary() {
  cat <<EOF

HotelFlow is running (LLM mode: $(current_mode)).

  Guest chat       http://localhost:$WEB_PORT/sunrise-inn   and   /lakeview-retreat
  Manager portal   http://localhost:$WEB_PORT/sunrise-inn/manager      manager@sunrise-inn.demo / demo-password
                   http://localhost:$WEB_PORT/lakeview-retreat/manager manager@lakeview-retreat.demo / demo-password
  Housekeeping     http://localhost:$WEB_PORT/sunrise-inn/housekeeping housekeeping@sunrise-inn.demo / demo-password
  API docs         http://localhost:$API_PORT/docs
EOF
  if [[ "$INFRA" == docker ]]; then
    cat <<EOF
  Langfuse         http://localhost:3000   (LANGFUSE_INIT_USER_EMAIL / _PASSWORD from .env)
  MLflow           http://localhost:5000
EOF
  fi
  echo
  echo "Logs: scripts/demo.sh logs api|jobs|web    Stop: scripts/demo.sh stop"
}

set_mode() { # nim|groq [quiet]
  local want="$1" value
  case "$want" in
    nim) value="$PROVIDERS_NIM" ;;
    groq) value="$PROVIDERS_GROQ" ;;
    *) die "mode is nim or groq" ;;
  esac
  [[ -f "$ENV_FILE" ]] || die "no .env yet: run scripts/demo.sh start once"
  cp "$ENV_FILE" "$ENV_FILE.bak"
  if grep -qE '^LLM_PROVIDERS=' "$ENV_FILE"; then
    sed -i -E "s|^LLM_PROVIDERS=.*$|LLM_PROVIDERS=$value|" "$ENV_FILE"
  else
    printf '\nLLM_PROVIDERS=%s\n' "$value" >>"$ENV_FILE"
  fi
  [[ "${2:-}" == quiet ]] && return
  say "LLM mode is now $want (LLM_PROVIDERS=$value)"
  if [[ "$want" == groq && -z "$(env_value GROQ_API_KEY)" ]]; then
    warn "GROQ_API_KEY is empty in .env"
  fi
  if running api || running jobs; then
    say "restarting the API and the job so they use it"
    halt api
    halt jobs
    start_apps
  fi
}

status() {
  local name
  echo "LLM mode: $(current_mode)"
  for name in api jobs web; do
    if running "$name"; then
      echo "$name: running (pid $(pid_of "$name"))"
    else
      echo "$name: stopped"
    fi
  done
  if [[ "$INFRA" == docker ]] && command -v docker >/dev/null && docker info >/dev/null 2>&1; then
    docker compose ps
  fi
}

case "${1:-}" in
  start)
    check_tools
    check_env
    infra_up
    prepare_data
    preflight || true
    start_apps
    summary
    ;;
  reset)
    refuse_production reset
    check_tools
    check_env
    infra_up
    reset_data
    preflight
    if running api; then
      say "the API is running: guests should press New chat (old conversations are gone)"
    fi
    ;;
  stop)
    halt web
    halt jobs
    halt api
    if [[ "$INFRA" == docker ]] && command -v docker >/dev/null && docker info >/dev/null 2>&1; then
      say "stopping the Docker services (data is kept; 'docker compose down -v' deletes it)"
      docker compose stop
    fi
    ;;
  status) status ;;
  logs)
    name="${2:-api}"
    [[ -f "$RUN/$name.log" ]] || die "no log for '$name' (api, jobs or web)"
    tail -n 100 -f "$RUN/$name.log"
    ;;
  mode)
    if [[ -z "${2:-}" ]]; then
      echo "LLM mode: $(current_mode)"
    else
      set_mode "$2"
    fi
    ;;
  *)
    sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
