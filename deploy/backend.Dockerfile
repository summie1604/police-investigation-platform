FROM python:3.12-slim-bookworm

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
USER pip
EXPOSE 8000
