# Phase 1 — Architecture and Technical Plan

## 1. System architecture

```mermaid
flowchart LR
  subgraph LAN["Department LAN (TLS)"]
    B[Investigator browsers]
  end
  B -->|HTTPS 443| RP[Caddy reverse proxy<br/>TLS, security headers]
  RP -->|/api| API[FastAPI backend<br/>auth · RBAC · cases · evidence · timeline · assistant · reports]
  RP -->|/| FE[React SPA static build]
  RP -->|/live/*  WebRTC/HLS| MTX[MediaMTX RTSP gateway]
  MTX -->|auth hook| API
  CAM[(IP cameras<br/>RTSP)] --> MTX
  API --> PG[(PostgreSQL 16<br/>metadata · jobs · audit · embeddings)]
  API --> FS[(Evidence store<br/>local disk / NAS<br/>originals read-only)]
  W[Worker process(es)<br/>ai_engine: YOLOv8 · ByteTrack · ResNet50 · heuristics · ffmpeg] --> PG
  W --> FS
  W -->|RTSP pull for analysis/recording| MTX
  API -.optional, admin-enabled.-> LLM[Ollama local LLM]
  API -.disabled by default.-> EXT[External LLM e.g. Groq]
```

No component depends on the internet. The external LLM path is off unless an administrator enables it.

## 2. Component diagram (backend)

```mermaid
flowchart TB
  subgraph app["app/ (FastAPI)"]
    R[routers/*] --> S[services/*]
    S --> M[models/* SQLAlchemy]
    S --> SEC[security/ sessions · CSRF · RBAC · case access]
    S --> ST[storage/ evidence store · hashing]
    S --> AU[audit/ hash-chained audit log]
    S --> AS[assistant/ retrieval · answerer · grounding · LLM providers]
    S --> RP[reports/ builder · PDF]
  end
  subgraph worker["worker/ (separate process)"]
    Q[job queue: SELECT … FOR UPDATE SKIP LOCKED] --> H[handlers: analyse_recording · extract_clip · record_camera · index_case]
    H --> E
  end
  subgraph ai["ai_engine/ (pure library, no DB/web imports)"]
    E[VideoAnalyzer] --> D[detector.py YOLOv8]
    E --> T[tracker.py ByteTrack]
    E --> A[appearance.py ResNet50 embedder]
    E --> EV[events/ running · fall · altercation · loitering · line · occupancy]
    E --> V[video.py reader · sampler · probe · ffmpeg clip]
  end
```

`ai_engine` is importable and testable without FastAPI or a database — the requirement that reused
components "work independently in the new architecture".

## 3. Database ER diagram

```mermaid
erDiagram
  users ||--o{ sessions : has
  users ||--o{ case_members : "member of"
  cases ||--o{ case_members : has
  cases ||--o{ case_notes : has
  cases ||--o{ evidence_items : contains
  evidence_items ||--o{ custody_events : "custody log"
  evidence_items ||--o| recordings : "video metadata"
  cameras ||--o{ recordings : "source of"
  cases ||--o{ case_cameras : links
  cameras ||--o{ case_cameras : links
  recordings ||--o{ timestamp_corrections : "approved offsets"
  recordings ||--o{ tracks : has
  tracks ||--o{ track_observations : "sampled boxes"
  tracks ||--o{ appearance_embeddings : has
  recordings ||--o{ events : has
  events ||--o{ event_reviews : "review history"
  tracks ||--o{ reid_candidates : "query"
  tracks ||--o{ reid_candidates : "candidate"
  evidence_items ||--o{ derived_clips : "source"
  cases ||--o{ reports : has
  reports ||--o{ report_versions : versions
  cases ||--o{ assistant_messages : has
  jobs }o--|| cases : "for"
  audit_log }o--o| cases : "about"
```

Key rules: every case-owned table carries `case_id` (denormalised where it saves a join) so that
every query can be filtered by case first; `evidence_items` rows are never deleted by the
application (only `retention_hold`/`disposed_at` state changes by an administrator); original
timestamps are immutable columns, corrections live in `timestamp_corrections`.

## 4. API design (summary — full list generated at `/api/docs` in development)

| Area | Endpoints |
|---|---|
| Auth | `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `POST /api/auth/change-password` |
| Users (admin) | `GET/POST /api/users`, `PATCH /api/users/{id}`, `GET /api/users/{id}/activity` |
| Cases | `GET/POST /api/cases`, `GET/PATCH /api/cases/{id}`, `GET/POST/DELETE /api/cases/{id}/members`, `GET/POST /api/cases/{id}/notes`, `GET /api/cases/{id}/history` |
| Evidence | `POST /api/cases/{id}/evidence` (multipart, streamed), `GET /api/cases/{id}/evidence`, `GET /api/evidence/{id}`, `GET /api/evidence/{id}/content` (Range), `POST /api/evidence/{id}/verify`, `GET /api/evidence/{id}/custody`, `POST /api/evidence/{id}/transfer`, `PATCH /api/evidence/{id}/metadata` |
| Recordings | `GET /api/recordings/{id}`, `POST /api/recordings/{id}/analyse`, `POST /api/recordings/{id}/timestamp-corrections`, `GET /api/recordings/{id}/tracks`, `GET /api/recordings/{id}/overlay?from=&to=` |
| Clips | `POST /api/evidence/{id}/clips`, `GET /api/clips/{id}/content` |
| Jobs | `GET /api/jobs/{id}`, `GET /api/cases/{id}/jobs` |
| Events | `GET /api/cases/{id}/events`, `POST /api/events/{id}/review` |
| Timeline | `GET /api/cases/{id}/timeline?from=&to=&camera_id=&event_type=&track_id=&evidence_id=` |
| Person search | `POST /api/tracks/{id}/similar`, `POST /api/reid-candidates/{id}/decision`, `GET /api/tracks/{id}/thumbnail` |
| Cameras | `GET/POST /api/cameras`, `PATCH /api/cameras/{id}`, `POST /api/cameras/{id}/probe`, `POST /api/cameras/{id}/analysis/start|stop`, `POST /api/cameras/{id}/recording/start|stop`, `POST /api/cameras/{id}/live-token`, `POST /api/mediamtx/auth` |
| Assistant | `POST /api/cases/{id}/assistant/ask`, `GET /api/cases/{id}/assistant/messages` |
| Reports | `GET/POST /api/cases/{id}/reports`, `POST /api/reports/{id}/versions`, `GET /api/report-versions/{id}/pdf` |
| Admin | `GET /api/audit`, `POST /api/audit/verify`, `GET/PATCH /api/settings` |
| Dashboard | `GET /api/dashboard` |

All errors use `{"detail": ...}`. State-changing requests require the `X-CSRF-Token` header.

## 5. Repository structure

```
police-investigation-platform/
├── backend/
│   ├── ai_engine/          # reusable CV library (from cctv_nlp-main + NewVis)
│   ├── app/                # FastAPI application
│   │   ├── models/ routers/ services/ security/ storage/ assistant/ reports/
│   ├── worker/             # job runner process
│   ├── migrations/         # Alembic
│   ├── scripts/            # create_admin, backup, restore, verify_evidence
│   └── tests/
├── frontend/               # React + TypeScript (Vite)
├── deploy/                 # docker-compose, Caddyfile, mediamtx.yml, Dockerfiles
└── docs/
```

## 6. Security model
- **Authentication:** username + password (Argon2id). Server-side sessions in PostgreSQL; the cookie
  holds a random 256-bit token, the DB stores only its SHA-256. Cookie `HttpOnly; Secure; SameSite=Strict`.
  Idle timeout 30 min, absolute 12 h. Account lockout after 5 failed attempts for 15 min.
- **CSRF:** per-session token returned at login, required in `X-CSRF-Token` for non-GET requests.
- **Roles (global):** `admin` (users, settings, audit; *no implicit case access*), `investigator`
  (creates cases, works cases they are members of), `supervisor` (reviews; read + review on cases
  they are assigned to).
- **Case roles:** `lead`, `investigator`, `reviewer`, `viewer`. Every case-scoped endpoint resolves
  the object → its `case_id` → membership, in one dependency (`require_case_access`). Non-members
  get **404** (no existence disclosure).
- **Evidence files:** never under a static route; streamed by `/content` after an access check and
  a custody-log entry. Stored under opaque IDs; the original filename is metadata only.
  Files are written to a temp path, hashed while streaming, `fsync`ed, renamed, then made read-only.
- **Audit:** append-only `audit_log` with a SHA-256 hash chain (`prev_hash`, `entry_hash`);
  `POST /api/audit/verify` recomputes the chain.
- **Transport:** Caddy terminates TLS with an internal CA certificate; backend and DB are not
  published on the host network.
- **Data at rest:** evidence volume should be on an encrypted filesystem (LUKS / FileVault / BitLocker);
  PostgreSQL volume likewise. Backups are encrypted with `age`/`gpg` (documented in deployment guide).
- **LLM privacy:** see ADR-006.

## 7. AI processing flow

```mermaid
sequenceDiagram
  participant U as Investigator
  participant API
  participant DB as PostgreSQL
  participant W as Worker
  participant FS as Evidence store
  U->>API: upload video (multipart)
  API->>FS: stream → temp, SHA-256, fsync, rename, chmod 0440
  API->>DB: evidence_item + custody(uploaded) + recording(probe metadata)
  U->>API: POST /recordings/{id}/analyse
  API->>DB: jobs(status=queued)
  W->>DB: claim job (SKIP LOCKED, lease)
  W->>FS: read original (read-only)
  loop sampled frames
    W->>W: YOLOv8 → ByteTrack → per-track state → heuristics
  end
  W->>W: ResNet50 embedding on best crops per track
  W->>DB: one transaction: tracks, observations, embeddings, events, job=succeeded
  W->>DB: on error: rollback; job=failed with message (evidence untouched)
```

Analysis results are written in a single transaction per job and a re-run first deletes the prior
results of that recording **inside the same transaction**, so a crash never leaves half results.

## 8. Deployment architecture
Docker Compose services: `proxy` (Caddy), `frontend` (built static files served by Caddy),
`backend` (uvicorn, 2+ workers), `worker` (1 per GPU), `db` (PostgreSQL 16), `mediamtx`.
Volumes: `pgdata`, `evidence`, `backups`. Only the proxy publishes ports (443, and 8554 for
camera-to-gateway RTSP when needed on the camera VLAN).

## 9. Architectural decisions (ADRs)

- **ADR-001 Sync SQLAlchemy + FastAPI threadpool.** Simpler, well-tested, works identically in the
  worker. Throughput target (tens of investigators) is far below what this supports.
- **ADR-002 PostgreSQL job queue instead of Redis + Celery.** Jobs are few, long (minutes), and
  GPU-bound; durability and transactional coupling with results matter more than throughput.
  `SELECT … FOR UPDATE SKIP LOCKED` + lease expiry gives at-least-once execution with crash
  recovery and no extra infrastructure. Celery would add Redis, a second source of truth for job
  state, and pickle-based payloads. Revisit if >1 machine of workers or >1000 jobs/hour.
- **ADR-003 ByteTrack via `supervision`** (as validated in NewVis) instead of `boxmot` — pure-Python,
  small, no compiled extras.
- **ADR-004 Re-ID produces candidates, never identities.** Automatic `GlobalIdentityManager` merging
  from NewVis is not carried over. Scores are shown with the backend name and its limitations.
- **ADR-005 Case-scoped vector search in PostgreSQL rows + NumPy** rather than Qdrant/FAISS.
  Vectors are loaded only for the authorised case (`WHERE case_id = :id`), so cross-case leakage is
  impossible by construction, and there is one fewer service to secure/back up. Per-case volumes
  (≤100k vectors) search in milliseconds. Upgrade path: `pgvector` with the same `case_id` filter.
- **ADR-006 LLM providers:** `none` (deterministic, always available), `ollama` (local; default when
  reachable), `external` (Groq/OpenAI-compatible; admin-only toggle, warning banner, sends only
  minimised text records — never media, never notes unless the admin also enables it).
  All answers pass grounding verification derived from NewVis `verify_grounding()`.
- **ADR-007 MediaMTX for live video.** Browser never sees RTSP. MediaMTX calls
  `POST /api/mediamtx/auth`; the backend accepts only short-lived, camera-scoped, user-bound tokens.
- **ADR-008 Timestamps:** `recordings.reported_start` (from metadata or investigator entry, with
  `start_source`) is immutable once analysis has run; corrections are rows with author, reason and
  approval. Effective time = reported_start + Σ approved offsets + media time. Every timeline item
  carries both media time and effective time plus a `clock_corrected` flag.

## 10. Highest-risk technical decisions
1. **Re-ID quality** — ImageNet ResNet50 is weak for identity. Mitigation: candidate workflow, mandatory
   human review, clear UI caveats, pluggable backend (OSNet weights can be dropped in).
2. **Heuristic event false positives/negatives** — labelled "suspected", show measurements, require review.
3. **LLM hallucination** — deterministic retrieval, citations mandatory, grounding verifier, no-LLM mode.
4. **Processing throughput on CPU-only servers** — configurable model size and sampling FPS; queue.
5. **Clock skew across cameras** — explicit correction workflow; never assume sync.
6. **Evidence integrity** — immutable originals, hash verification job, hash-chained audit.

## 11. Phased implementation plan
Phases 2–9 as specified in the brief; progress is tracked in `docs/PROGRESS.md`.
