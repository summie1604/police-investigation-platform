#!/bin/sh
# Start the platform's six workers against the ISOLATED benchmark database (pip_bench) and evidence root
# (.benchdata/evidence). Same code, same models, same settings as dev; only the database and storage differ.
# Usage: PIP_DATABASE_URL=<.../pip_bench> PIP_SECRET_KEY=<...> benchmark/start_bench_workers.sh
#        BENCH=devset (default: bench) selects .devsetdata/ and logs/devset_* for the development set (docs/25).
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BENCH=${BENCH:-bench}
DATA=".benchdata"; [ "$BENCH" != bench ] && DATA=".${BENCH}data"
PFX=""; [ "$BENCH" != bench ] && PFX="${BENCH}_"
mkdir -p "$ROOT/$DATA/evidence"
cd "$ROOT/backend"
export PIP_ENVIRONMENT=development PIP_EVIDENCE_ROOT="$ROOT/$DATA/evidence" PIP_COOKIE_SECURE=false \
       PIP_YOLO_MODEL="$ROOT/backend/models/yolov8s.pt" PIP_LLM_PROVIDER=auto PIP_DISPLAY_TIMEZONE=Asia/Kolkata \
       PIP_ANALYST_OLLAMA_URL=http://127.0.0.1:11435
: > "$ROOT/benchmark/logs/${PFX}worker_pids.txt"
for T in standard x3d_analyse detection_analysis weapon_analyse theft_analyse verify_detection; do
  J=$T; [ "$T" = standard ] && J=""
  PIP_WORKER_JOB_TYPES="$J" nohup .venv/bin/python -m worker.runner > "$ROOT/benchmark/logs/${PFX}worker_$T.log" 2>&1 &
  echo "$T $!" >> "$ROOT/benchmark/logs/${PFX}worker_pids.txt"
done
cat "$ROOT/benchmark/logs/${PFX}worker_pids.txt"
