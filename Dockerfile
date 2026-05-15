# syntax=docker/dockerfile:1.7
#
# Multi-stage build for the FastAPI backend.
#
# Stage 1 (`builder`): installs Python deps into a venv. We keep this
# stage separate so the final image doesn't carry the build tools that
# psycopg2-binary etc. don't actually need at runtime.
#
# Stage 2 (`runtime`): copies the venv + app source into a slim base
# image, runs as a non-root user, exposes 8000, and starts uvicorn.
#
# Build:    docker build -t v3-backend:local .
# Run:      docker run --rm -p 8000:8000 --env-file .env.prod v3-backend:local
# Probes:   GET /health/live  GET /health/ready


# ---------- Stage 1: builder --------------------------------------------------
FROM python:3.12-slim AS builder

# Stop pip from spamming warnings about running as root inside the build stage —
# this image is throwaway, no privilege concern.
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

# build-essential / libpq-dev are required to build a couple of the pinned
# wheels on slim images (psycopg2 fallback, paramiko/cryptography on some
# arches). Removed implicitly by the multi-stage cut.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential libpq-dev \
 && rm -rf /var/lib/apt/lists/*

# Build a venv so the runtime image can copy a single self-contained tree.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

# Copy the requirements files first so they have their own cached layer —
# rebuilding after a code-only change skips this whole pip install step.
WORKDIR /app
COPY requirements.txt ./
RUN pip install --upgrade pip \
 && pip install -r requirements.txt


# ---------- Stage 2: runtime --------------------------------------------------
FROM python:3.12-slim AS runtime

# libpq5 is the runtime shared lib psycopg2 actually needs (psycopg2-binary
# ships its own copy, but if you ever swap to psycopg2-from-source this is
# the one to keep). curl is here for HEALTHCHECK — small enough to justify.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq5 curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --shell /bin/bash --uid 1000 app

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=prod

WORKDIR /app

# Bring the prebuilt venv from the builder stage. Owned by `app` so the
# non-root user can read it; nothing in the venv needs to be writable at
# runtime.
COPY --from=builder --chown=app:app /opt/venv /opt/venv

# Copy the application source. Each top-level package as its own COPY so
# changes in one don't bust the cache for the others. .dockerignore keeps
# .venv/, __pycache__/, tests/, .git/ etc. out of every layer.
COPY --chown=app:app api ./api
COPY --chown=app:app commons ./commons
COPY --chown=app:app db ./db
COPY --chown=app:app exceptions ./exceptions
COPY --chown=app:app jobs ./jobs
COPY --chown=app:app loggers ./loggers
COPY --chown=app:app modules ./modules
COPY --chown=app:app alembic.ini main.py ./

USER app

EXPOSE 8000

# Container HEALTHCHECK uses /health/live (NOT /ready) so a transient DB
# blip doesn't cause Docker / Kubernetes to restart the pod. /ready is
# what load balancers should hit instead.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD curl --fail --silent --show-error http://127.0.0.1:8000/health/live || exit 1

# Default to a single uvicorn worker — APScheduler's in-process design
# means workers > 1 fires every job N times. Run a SECOND replica with
# ``RUN_SCHEDULER=true`` and the rest with ``RUN_SCHEDULER=false`` if you
# need more app capacity.
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
