# Phase 0 — Technical Audit of the Existing Projects

Date: 2026-11-28 · Auditor: engineering agent · Scope: read-only inspection, no source repository was modified.

## 0. Important finding: two source repositories, not one

The brief names `cctv_nlp-main` and lists its capabilities as YOLOv8, ByteTrack, **ResNet50 Re-ID**,
**running / falling / altercation / loitering / line-crossing / occupancy / uniform detection**, RAG
and LLM integrations. Inspection shows:

| Capability in brief | In `cctv_nlp-main`? | Where it actually lives |
|---|---|---|
| YOLOv8 detection | ✅ `src/detector/yolo_detector.py`, `yolov8m.pt` (52 MB) | also `NewVis.AI-main/detector.py` (`yolov8n.pt`, `yolov8s.pt`) |
| ByteTrack | ✅ via `boxmot.ByteTrack` (`src/tracker/boxmot_tracker.py`) | also `NewVis.AI-main/tracker.py` via `supervision.ByteTrack` |
| ResNet50 Re-ID | ❌ not present | `NewVis.AI-main/reid.py` (`NeuralReIDEmbedder`: OSNet → FastReID → **ResNet50** → histogram fallback) |
| Running / falling / altercation | ❌ | `NewVis.AI-main/running.py`, `fall_detector.py`, `anomaly_detector.py` |
| Loitering / line crossing / occupancy | ❌ | `NewVis.AI-main/incident_manager.py`, `line_counter.py`, `zone_logic.py` |
| Uniform detection | ❌ | `NewVis.AI-main/event.py::check_dress_code` |
| RAG | ⚠️ "hybrid retrieval" over CLIP vectors + SQL, **no LLM** | `NewVis.AI-main/rag_indexer.py`, `rag_retrieval.py`, `investigation_llm.py` |
| LLM integration | ❌ (`anthropic` is in requirements but never imported) | `NewVis.AI-main` uses **Groq** (`llama-3.1-8b-instant`, external) |

`NewVis.AI-main` ("Sentinel", a school/hotel security app — three copies exist in `~/Downloads`; the
un-suffixed one is the most developed, with accuracy reports dated 2026-10-16/24) is clearly the
"hotel security application" the brief describes. Both repositories were therefore treated as
**read-only reference implementations**. Nothing in either was changed; NewVis tests were run from a
copy in a scratch directory because some of them write SQLite files next to the sources.

## 1. `cctv_nlp-main` inventory

| Area | Implementation | Assessment |
|---|---|---|
| Config | `src/config.py` — pydantic-settings | Fine pattern. Ships `anthropic_api_key` default. |
| DB | `src/models.py` (cameras, events, scene_diffs), async SQLAlchemy, one Alembic migration | **Migration and models disagree** (migration uses `postgresql.UUID`, models use `String(36)`); `init_db()` uses `create_all`, bypassing Alembic. No users, cases, evidence. |
| Ingest | `ingestor/video_reader.py`, `frame_sampler.py` | **Reusable.** Clean OpenCV reader + FPS decimation. |
| Detection | `detector/yolo_detector.py` | **Reusable.** CUDA/MPS/CPU selection, conf=0.4 hardcoded. |
| Tracking | `tracker/boxmot_tracker.py` | Works, but class-name lookup is wrong when several classes are present (picks first detection with same class id — harmless) and `boxmot` is a heavy dependency. |
| Attributes | `detector/attribute_extractor.py` | **Reusable.** HSV dominant colour; coarse; skin-mask heuristic. |
| Events | `annotator/event_builder.py` | Writes **one DB row per track per sampled frame** — row explosion, no track aggregation. |
| Embeddings | `indexer/clip_embedder.py` (OpenCLIP ViT-B/32) + Qdrant | Works; CLIP weights downloaded at runtime (not present locally). |
| Scene diff | `scene_diff/*` | Baseline vs current IoU → "removed". Writes a PNG **every sampled frame** an object is missing; no debounce. Labelled "theft detection" in README — overclaims. |
| NL query | `query_api/nlp/query_parser.py` (spaCy rules), `retriever.py` | Rule parser OK. **Bug:** time filter compares `timestamp_utc >= "2pm"` (string vs datetime). |
| API | `query_api/main.py`, routers | **No authentication.** CORS `*` with credentials. Clip router hardcodes `videos/test.mp4` and assumes 30 fps. Live stream hardcoded to a file. |
| Timestamps | `pipeline.py` | `datetime.fromtimestamp(video_seconds)` → every event is dated **1970-01-01**. No recording start time concept. |
| Frontend | `public/index.html` (vanilla, 19 KB) | Demo-grade; discard. |
| Deployment | `docker-compose.yml` (postgres, qdrant, redis) | Hardcoded password `changeme`, ports published on all interfaces; Redis unused. |
| `.env` | present in repo directory | Contains configuration (values not reproduced here). Must never be copied. |

**Tests:** `pytest tests/` → **19 passed** — but only after installing `greenlet`, which is missing
from `requirements.txt` (the suite fails to import without it). The tests cover parser rules,
retriever with mocks, scene-diff IoU and tracker/detector wrappers on synthetic frames. No test runs
the pipeline end-to-end on real footage.

## 2. `NewVis.AI-main` inventory (AI-relevant parts)

| Module | What it really is | Reliability evidence |
|---|---|---|
| `detector.py` | YOLOv8n wrapper, conf 0.45 | Own report: **P 0.969 / R 0.892 / F1 0.929** on 30 hand-verified frames, 8 videos; recall drops to 0.765 in crowded indoor scenes. |
| `tracker.py` | `supervision.ByteTrack(track_activation_threshold=0.45, lost_track_buffer=150)` | MOTA/IDF1 reported as 1.0 but the report itself says the ground truth was a copy of tracker output → **not independently verified**. |
| `reid.py` | Backend cascade OSNet → FastReID → ResNet50 (ImageNet, `fc=Identity`, 2048-d, 128×64 input) → 84-d colour/edge histogram. `GlobalIdentityManager` auto-merges identities across cameras. | OSNet unavailable on that machine, so **ResNet50 ImageNet features were what ran**. These are generic classification features, *not* trained for person re-identification. `test_reid.py`: **2 of 11 tests fail** (cross-camera global-ID reuse). |
| `running.py` | Speed in bbox-heights/s, EMA, sustained & direction checks | **Heuristic.** Own measurement: running precision 0.0 / recall 0.0 (n=6; confuses cycling with running). |
| `fall_detector.py` | Aspect-ratio transition + centroid drop | **Heuristic.** Synthetic tests only; no real-world numbers. |
| `anomaly_detector.py` | Proximity + relative motion + oscillation ("not a trained fight classifier" — its own docstring) | **Heuristic.** No real-world numbers. |
| Loitering | Dwell timer on a track (15 s) | Deterministic given tracking. |
| `line_counter.py` | Signed side-of-line test on centroids | Deterministic given tracking. |
| Occupancy | Count of people in zone vs `max_occupancy` | Deterministic given detection. |
| Dress code | Shirt colour vs 3 hard-coded RGB values | Not meaningful for policing. |
| `rag_indexer.py` | `all-MiniLM-L6-v2` (384-d) + FAISS over alert/event descriptions | Weights cached locally (`~/.cache/huggingface`). |
| `rag_retrieval.py` | Scope (camera/time) → relevance (closed incident vocabulary) → semantic support | Good design: refuses to treat cosine similarity as relevance; closed vocabulary prevents "theft"-type hallucinated categories. |
| `investigation_llm.py` | Groq answer + `verify_grounding()` (citation existence, claim-type, invented timestamps, invented IDs, uncited claims, allegation terms) | **Most valuable reusable logic.** External LLM (Groq) by default — unsuitable for police data as-is. |

**Tests (run on an isolated copy with the project's own venv):**

| Suite | Result |
|---|---|
| test_fall | 9/9 OK |
| test_running | 10/10 OK |
| test_anomaly_detector | 10/10 OK |
| test_reid | **9/11 — 2 genuine failures** (global-ID reuse across cameras) |
| test_event_graph | 7/7 OK |
| test_rag_retrieval | 66/67 — 1 error is a copy artefact (needs `backend/` package) |
| test_forensics | 107/109 (+7 skipped) — 2 errors are copy artefacts (fixture dir not copied) |
| test_pose_verify / motion_delta / licensing | 13/13, 8/8, 9/9 OK |

## 3. Reuse decisions

### Reuse directly (extracted into `ai_engine/`, adapted to be stateless-per-recording)
- `VideoReader` / `FrameSampler` (cctv_nlp) — frame iteration and decimation.
- `YOLODetector` (cctv_nlp) — device selection, result parsing.
- `AttributeExtractor.extract_color` (cctv_nlp) — coarse clothing colour as a *descriptive* attribute.
- ByteTrack via `supervision` (NewVis configuration) — lighter than `boxmot`, already validated there.
- ResNet50 appearance embedder (NewVis `NeuralReIDEmbedder` ResNet50 branch + histogram fallback).
- Running / fall / altercation algorithms and default thresholds (NewVis) — ported into per-recording
  analyser classes instead of module-level global dictionaries.
- `verify_grounding()` checks (NewVis) — reimplemented against the new citation format.
- MiniLM sentence embedder (NewVis RAG) — for case-scoped semantic retrieval.

### Modify
- Re-ID: **remove automatic global-identity assignment** (`GlobalIdentityManager`). The new platform
  only produces ranked *candidate* matches that an investigator must confirm.
- Event outputs: every heuristic event is stored as `suspected` with `detection_method="heuristic"`
  and the measurements that triggered it.
- LLM: Groq kept only as an *administrator-enabled* option with data minimisation; local Ollama is the
  default; a deterministic no-LLM answer mode always works.

### Redesign
- Data model (cases, evidence, chain of custody, recordings, tracks, events, reviews, reports, audit).
- Timestamps (recording start + approved offsets; original metadata never mutated).
- Storage (immutable originals, hashed derived clips, no static evidence URLs).
- API, authentication, authorisation, job processing, frontend.

### Discard
- `public/index.html`, both FastAPI apps, the hardcoded MJPEG stream, scene-diff "theft detection"
  (high false-positive design, no debounce), dress-code detection, licensing, school calendar, CLIP +
  Qdrant (replaced by case-scoped vector search — see architecture ADR-005).

## 4. Limitations and technical debt found
1. No authentication or authorisation anywhere in `cctv_nlp-main`; NewVis has role gating but a
   single-tenant data model (no case isolation).
2. Timestamps are relative video seconds stored as 1970 dates (cctv_nlp) — unusable for timelines.
3. No hashing, no chain of custody, originals stored in a working directory.
4. Event persistence writes per-frame rows.
5. Module-level global state in all NewVis detectors → unsafe for concurrent multi-recording processing.
6. Unpinned dependencies; missing `greenlet`; `.env` lives next to code.
7. Re-ID is generic ImageNet features with a known failing test suite and automatic identity merging.
8. Event detectors are unvalidated heuristics; the one measured (running) scored 0/0.

## 5. Model performance and hardware

| Model | Size | Measured quality | Notes |
|---|---|---|---|
| YOLOv8n (COCO) | 6.2 MB | P 0.969 / R 0.892 (NewVis report, person-heavy) | Fast on CPU (~20–40 fps at 640 px on modern CPUs). |
| YOLOv8s | 22 MB | not measured | Good CPU/GPU compromise. |
| YOLOv8m | 52 MB | not measured | Best accuracy available; ~3–5 fps CPU, real-time on GPU/MPS. |
| ResNet50 ImageNet (2048-d) | 98 MB | no Re-ID benchmark; weak identity discrimination | Treat as appearance similarity only. |
| MiniLM-L6-v2 | 90 MB | — | CPU is fine. |
| Ollama `qwen2.5:7b` (local) | 4.7 GB | — | Needs ~8 GB RAM; Apple Silicon/NVIDIA GPU recommended. |

Development host for this build: Apple M4 Max, 36 GB RAM, MPS available. See
`docs/05-hardware-and-limitations.md` for deployment sizing.

## 6. Missing capabilities required by the new platform
Users/roles/sessions, case management and case-level permissions, evidence intake with SHA-256 and
custody log, immutable storage, recording metadata + timestamp corrections, durable background jobs,
track-level storage, candidate-match workflow, event review workflow, unified timeline, case-scoped
RAG with citations, local LLM, reports with versions and PDF export, RTSP camera registry with a
browser-safe gateway (MediaMTX), audit log, backup/restore, React frontend.
