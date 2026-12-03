# Police Investigation Platform

A locally hosted, multi-investigator platform for CCTV forensics. It provides case management,
tamper-evident evidence handling, AI-assisted video analysis (YOLOv8 + ByteTrack + ResNet50 appearance
similarity + rule-based event flags), a unified timeline, person-appearance search, a case-scoped
investigation assistant with citations, and versioned PDF reports.

The AI **assists** investigators. It never determines identity or guilt. Every heuristic event is
labelled *suspected* until a person reviews it. Every person match is a ranked *candidate* until an
investigator decides. Every assistant statement cites the case records it came from.

New application built on the AI work in `cctv_nlp-main` and `NewVis.AI-main` (both left untouched;
see `docs/00-technical-audit.md`).

## Repository
```
backend/
  ai_engine/      reusable CV library (no web/DB deps): video, detector, tracker, appearance, events/, analyzer
  app/            FastAPI: models, security/, routers/, services/, assistant/, reports/, storage, audit
  worker/         background job runner (PostgreSQL SKIP LOCKED queue)
  migrations/     Alembic (0001 schema, 0002 append-only triggers, 0003 certainty column, 0004 MoViNet predictions (kept, unused), 0005 X3D-M predictions, 0006 fight labels / AI Detection Analyst / detection reports)
  scripts/        create_admin, verify_evidence
  tests/          109 tests on PostgreSQL with real models and footage (4 need a local RTSP server; X3D-M tests need .venv-x3d)
frontend/         React 18 + TypeScript (Vite)
deploy/           docker-compose.yml, Dockerfiles, Caddyfile, mediamtx.yml, backup.sh, restore.sh, .env.example
docs/             00 audit · 01 architecture · 02 API · 03 deployment · 04 security · 05 hardware & limitations · 06 test results · PROGRESS
```

## Quick start (production)
See `docs/03-deployment.md`. In short:
```bash
cd deploy && cp .env.example .env    # set POSTGRES_PASSWORD, PIP_SECRET_KEY, PIP_HOSTNAME, models dir
docker compose build && docker compose up -d
docker compose exec backend python -m scripts.create_admin admin "System Administrator"
```

## Development
```bash
docker run -d --name pip-test-db -e POSTGRES_USER=pip -e POSTGRES_PASSWORD=pip_test_only -e POSTGRES_DB=pip_test -p 127.0.0.1:55432:5432 postgres:16-alpine
cd backend && uv venv --python 3.12 .venv && uv pip install -r requirements.lock.txt
SRC_CAM1=… SRC_CAM2=… scripts/make_test_fixtures.sh # test clips are not committed (real footage)
cp ~/path/to/yolov8n.pt models/                     # weights are not committed
.venv/bin/python -m pytest -q                       # full suite
cd ../frontend && npm ci && npm run dev             # UI on :5173, proxies /api to :8000
```

## Status — not production-ready

The authoritative per-feature status is `docs/PROGRESS.md`.

**Verified:**
- Access control, evidence integrity, backup/restore (including a full disaster-recovery cycle of the Compose stack).
- RTSP recording and analysis through the MediaMTX gateway, and live-view token authorisation, using a
  simulated camera.

**Unverified:**
- Real department cameras.
- WebRTC playback in a workstation browser (needs the internal CA trusted).
- x86/NVIDIA servers.
- **AI accuracy on department footage.** The evaluation framework is ready (`docs/07`); labelled
  footage is required.

**Planned:**
- MFA, Active Directory, report approval and retention/disposal (`docs/09`).

Read `docs/05-hardware-and-limitations.md` before relying on any AI output.

Docs 07–18:
- `07-ai-evaluation-framework.md`
- `08-reid-osnet-evaluation.md`
- `09-implementation-plans.md`
- `10-live-cctv-verification.md`
- `14-pune-street-fight-validation-report.md` (exploratory validation sample 1)
- `15-movinet-integration-investigation.md`
- `16-movinet-experimental-integration.md`: MoViNet experimental integration (**removed** 2026-11-29, see doc 19)
- `17-fight-detection-regression-investigation.md`: why the previously working fight detector (X3D-M) was missing
- `18-x3d-experimental-detector.md`: X3D-M restored unchanged (licence not cleared)
- `19-fight-investigation-redesign.md`: X3D-M as the sole fight detector, the AI Detection Analyst, investigator feedback and the redesigned investigation workspace
- `20-experimental-detectors-plan.md`: experimental firearm and item-handling (theft) detectors, off by default (the vehicle break-in detector was removed, docs/22)
- `23-second-stage-verification.md`: second-stage **firearm** verification by a local vision model (`gemma4:26b`, the only use of that model). Fight and item handling are never sent to it. Includes the real-model evaluation (not reliable enough to act on yet).
- `22-model-selection-audit.md`: model-by-model audit (KEEP / IMPROVE / REPLACE / RESEARCH / REMOVE), firearm display threshold, vehicle break-in detector removed
- `21-multi-detector-investigation.md`: one investigation across every capability (Investigation results tab, automatic start on upload, detector coverage in the assistant and case report)
