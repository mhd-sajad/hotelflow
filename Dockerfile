# syntax=docker/dockerfile:1.7
# HotelFlow API image (FastAPI + uvicorn), deployed to Azure Container Apps (docs/deployment.md).
#
#   docker build -t hotelflow-api .
#   docker run --env-file .env -p 8000:8000 hotelflow-api
#
# No .env and no keys are baked in: every setting comes from environment variables at run time.
# The e5 embedder and the injection classifier ARE in the image, at the pinned revisions of
# hotelflow/model_files.py (owner, 19 Dec): the container runs with HF_HUB_OFFLINE=1 and never
# reaches Hugging Face; the API loads both at start (PRELOAD_MODELS=true).
# The same image runs the BR-42 job (`python -m hotelflow.jobs --once`, no models loaded) and
# migrations (`alembic upgrade head`, with MIGRATION_DATABASE_URL) as a different command.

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

# ---------------------------------------------------------------- models: pinned, only the files the app loads
FROM build AS models
ENV HF_HOME=/models \
    HF_HUB_DISABLE_TELEMETRY=1 \
    HF_HUB_DISABLE_XET=1
RUN /app/.venv/bin/python -m hotelflow.model_files download \
 && rm -rf /models/xet /models/hub/.locks \
 && chmod -R a+rX /models

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE} AS runtime
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/models \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    PRELOAD_MODELS=true \
    MEDIA_DIR=/data/media \
    PORT=8000
RUN groupadd --system --gid 10001 hotelflow \
 && useradd --system --uid 10001 --gid hotelflow --home-dir /app --shell /usr/sbin/nologin hotelflow \
 && mkdir -p /models /data/media \
 && chown hotelflow:hotelflow /models /data/media
WORKDIR /app
# Models first (~1.2 GB, changes only with a new pinned revision), so a code change reuses the
# layer in the registry and on Container Apps nodes; read-only for the app user.
COPY --from=models /models /models
COPY --from=build --chown=hotelflow:hotelflow /app /app

# Start: uvicorn loads both models in its startup (PRELOAD_MODELS) before it answers /health.
COPY <<'SH' /usr/local/bin/hotelflow-start
#!/bin/sh
set -eu
exec uvicorn hotelflow.api.main:app --host 0.0.0.0 --port "${PORT}" --proxy-headers
SH
RUN chmod 0755 /usr/local/bin/hotelflow-start

USER hotelflow
VOLUME ["/data/media"]
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=180s --retries=5 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)" || exit 1
CMD ["hotelflow-start"]
