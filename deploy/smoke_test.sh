#!/bin/sh
# End-to-end deployment smoke test (roadmap Phase 1). Builds the images, starts an ISOLATED Compose project
# ("pip-smoke": its own database and evidence volumes), uploads one clip through the platform's own upload path, and
# passes only if every job succeeds and X3D-M fight detection completes. Everything is removed afterwards.
#
#   deploy/smoke_test.sh <clip.mp4> [models_dir]      (models_dir default: ../backend/models)
#
# models_dir must hold yolov8s.pt and x3d_m/x3d_m_best.pt (pinned SHA-256). The licence approvals below
# ("SMOKE-TEST") exist only inside this throwaway project so the production gate lets the test run. They are NOT
# approvals for a real deployment (docs/models.md).
set -eu
cd "$(dirname "$0")"
CLIP=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
MODELS=$(cd "${2:-../backend/models}" && pwd)
[ -f "$MODELS/yolov8s.pt" ] && [ -f "$MODELS/x3d_m/x3d_m_best.pt" ] || { echo "models missing in $MODELS"; exit 2; }
P=pip-smoke
ENVF=$(mktemp)
cat > "$ENVF" <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 16)
PIP_SECRET_KEY=$(openssl rand -hex 32)
MODELS_DIR=$MODELS
PIP_YOLO_WEIGHTS=yolov8s.pt
PIP_APPROVED_MODELS=yolo:SMOKE-TEST,reid_resnet50:SMOKE-TEST,x3d:SMOKE-TEST
PYTHON_IMAGE=${PYTHON_IMAGE:-python:3.12-slim-bookworm}
GIT_SHA=$(git rev-parse --short=12 HEAD 2>/dev/null || echo unknown)
EOF
dc() { docker compose -p "$P" --env-file "$ENVF" "$@"; }
cleanup() { dc down -v >/dev/null 2>&1 || true; rm -f "$ENVF"; }
trap cleanup EXIT INT TERM

dc up -d --build db backend worker worker-analyst worker-x3d
i=0
until dc exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -gt 60 ] && { echo "FAIL: API did not become healthy"; dc logs backend | tail -40; exit 1; }
  sleep 5
done
dc cp "$CLIP" backend:/tmp/smoke.mp4
dc exec -T backend python -m scripts.smoke_pipeline /tmp/smoke.mp4 --timeout "${SMOKE_TIMEOUT:-1800}"
