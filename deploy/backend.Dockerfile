# Stages: "base" (API and workers) and "x3d" (base + the isolated X3D-M fight-detection environment). The default
# target is "app" (= base). docker-compose.yml builds the API and the fight worker with `target: x3d`: the API checks
# the X3D-M runtime before it queues a fight run, and the worker runs it.
# PYTHON_IMAGE: override only to use a local mirror or an image already on the host (air-gapped installs).
ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE} AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 10001 --home /app pip
WORKDIR /app
COPY requirements.lock.txt .
# CPU wheels by default; for NVIDIA build with --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu121
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN pip install --extra-index-url ${TORCH_INDEX} -r requirements.lock.txt
COPY --chown=pip:pip app ./app
COPY --chown=pip:pip ai_engine ./ai_engine
COPY --chown=pip:pip worker ./worker
COPY --chown=pip:pip migrations ./migrations
COPY --chown=pip:pip scripts ./scripts
COPY --chown=pip:pip alembic.ini .
RUN mkdir -p /data/evidence && chown pip:pip /data/evidence
# The git commit this image was built from; recorded on every job (roadmap Phase 2). deploy/smoke_test.sh and the
# documented build pass it: GIT_SHA=$(git rev-parse --short=12 HEAD) docker compose build
ARG GIT_SHA=unknown
ENV PIP_CODE_VERSION=${GIT_SHA}
USER pip
EXPOSE 8000

# Isolated X3D-M environment (docs/18): the exact pinned freeze in its own venv, never mixed with the main one.
# The weights are NOT in the image (licence not cleared, docs/models.md): mount x3d_m_best.pt (pinned SHA-256) under /models.
FROM base AS x3d
USER root
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY requirements-x3d.lock.txt .
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN python -m venv /app/.venv-x3d \
    && /app/.venv-x3d/bin/pip install --extra-index-url ${TORCH_INDEX} -r requirements-x3d.lock.txt \
    && chown -R pip:pip /app/.venv-x3d
USER pip
ENV PIP_X3D_PYTHON=/app/.venv-x3d/bin/python

FROM base AS app
