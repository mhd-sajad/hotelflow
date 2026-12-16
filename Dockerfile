# syntax=docker/dockerfile:1.7
# HotelFlow API image (FastAPI + uvicorn). For the hosting session after submission; the
# 17 Dec demo runs from scripts/demo.sh, not from this image.
#
#   docker build -t hotelflow-api .
#   docker run --env-file .env -p 8000:8000 -v hf-models:/models hotelflow-api
#
# No .env and no keys are baked in: every setting comes from environment variables at run time.
# The e5 embedder and the injection classifier are NOT in the image: the first start downloads
# them into the /models volume (HF_HOME), later starts reuse it.
# The same image runs the BR-42 job (`python -m hotelflow.jobs`) and migrations
# (`alembic upgrade head`, with MIGRATION_DATABASE_URL) as a different command.

ARG PYTHON_IMAGE=python:3.12-slim-bookworm

# ---------------------------------------------------------------- build: dependencies in .venv
FROM ghcr.io/astral-sh/uv:0.11.32 AS uv
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Dependencies first (cached layer): CPU-only torch comes from the lockfile's pytorch-cpu index.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
# Then the project itself (editable install pointing at /app/hotelflow).
COPY README.md alembic.ini ./
COPY hotelflow ./hotelflow
COPY prompts ./prompts
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE} AS runtime
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/models \
    MEDIA_DIR=/data/media \
    PORT=8000
RUN groupadd --system --gid 10001 hotelflow \
 && useradd --system --uid 10001 --gid hotelflow --home-dir /app --shell /usr/sbin/nologin hotelflow \
 && mkdir -p /models /data/media \
 && chown hotelflow:hotelflow /models /data/media
WORKDIR /app
COPY --from=build --chown=hotelflow:hotelflow /app /app

# Start: fetch the models into /models if they aren't there yet (a failure only warns: the
# classifier fails open and the embedder retries on first use), then exec uvicorn.
COPY <<'SH' /usr/local/bin/hotelflow-start
#!/bin/sh
set -eu
python -c "from hotelflow.rag.embed import default_embedder; default_embedder()" \
  || echo "warning: e5 embedder not loaded yet; it will be fetched on first use" >&2
case "$(printf %s "${INJECTION_CLASSIFIER:-on}" | tr A-Z a-z)" in
  off|0|false|no) ;;
  *) python -m hotelflow.guards.injection --check \
       || echo "warning: injection classifier not loaded; the input guard runs on rules only" >&2 ;;
esac
exec uvicorn hotelflow.api.main:app --host 0.0.0.0 --port "${PORT}" --proxy-headers
SH
RUN chmod 0755 /usr/local/bin/hotelflow-start

USER hotelflow
VOLUME ["/models", "/data/media"]
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=180s --retries=5 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)" || exit 1
CMD ["hotelflow-start"]
