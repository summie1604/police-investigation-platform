# 19: Fight investigation redesign: X3D-M only, AI Detection Analyst, investigator feedback

> **Update 2026-12-01:** the local vision model (Gemma) is now used **only** for second-stage firearm verification (docs/23 §0). The AI Detection Analyst's Gemma frame descriptions are switched off and the setting refuses them; the analyst uses measurements only. The text below is kept as the record of what was built and measured at the time.

| | |
|---|---|
| Date | 2026-11-29 |
| Status | Implemented in development. **Not validated** for accuracy; not production-ready (see §9). |
| Decisions by the user | X3D-M is the sole fight detector and is presented as a standard feature (on by default). MoViNet is deleted from the codebase. The analyst may send still frames to a **local** vision model only. Visual direction: "Exhibit Bundle". |

## 1. What changed

| Area | Before | After |
|---|---|---|
| Fight detection | X3D-M and MoViNet as two experimental, off-by-default panels | **X3D-M only**, on by default, runs automatically after a recording is analysed (own worker). MoViNet code, tests, worker, weights copy, Docker build arg and UI removed. Its tables (migration 0004) and stored rows are **kept untouched** in the database, unmapped and unused. |
| Rule-based "altercation" | Shown alongside fight scores | Never used or shown as a fight detector. Still listed under "People, objects & other detections" for other rule events; altercation events are filtered out of that list. It remains only as a **baseline** in the offline evaluation tool. |
| Investigator UI | Technical tables (P(violent), windows, thresholds) | Recording workspace built around the investigator's questions; dedicated incident viewer; AI Detection Analysis dashboard; Detection Analysis Report. Technical detail behind "Technical details" disclosures. |
| Second AI model | None | **AI Detection Analyst**: measures the footage, optionally asks a local vision model to describe frames, and explains where X3D-M may struggle. Never detects fights. |
| Ground truth | None | Investigator decisions and missed-fight reports, append-only, exportable as an evaluation dataset. |

X3D-M itself is unchanged: same isolated interpreter (`.venv-x3d`, torch 2.14.1 / OpenCV 5.0.0), same weights hash, same
centre crop, 32 frames per 4 s window, 2 s stride, 0.7 threshold and 20 s grouping. `test_x3d_regression.py` still
reproduces `video171` within 0.05.

## 2. Architecture

```
upload → analyse_recording (standard worker)
          └─ queues x3d_analyse ─→ X3D-M worker (isolated .venv-x3d subprocess) → x3d_runs / x3d_predictions (append-only)
                                     └─ queues detection_analysis ─→ Analyst worker → analyst_runs / analyst_findings (append-only)
investigator → fight_labels (append-only)  ──→ new rejection / missed report re-queues the analyst
             → analyst_finding_reviews (append-only)
             → detection_reports (append-only, PDF hash-checked on export)
```

- Three job types never run on the standard worker (`jobs.EXPERIMENTAL_JOB_TYPES`): `x3d_analyse`, `detection_analysis`,
  and the legacy `movinet_analyse` (so any leftover queued MoViNet job is never picked up). Long model work never
  blocks ingest. Start the workers with `PIP_WORKER_JOB_TYPES=x3d_analyse` and `PIP_WORKER_JOB_TYPES=detection_analysis`.
- Everything is traceable: every incident carries its X3D-M run id and window scores; every label freezes a
  `model_snapshot` (run id, weights hash, config hash, the window scores at decision time); every finding carries its
  time range, frame times and measured numbers; every action is in the hash-chained audit log.
- Case access control everywhere (non-members get 404); reviewing needs the case "review" capability; running the
  detector or analyst and generating reports need "edit". Admin settings are admin-only.

## 3. Incidents and plain language

An incident is exactly the original X3D-M alert grouping of the latest completed run: windows scoring **≥ 0.7**, merged
when a window ends within 20 s of the open incident's last positive window. Display wording:

| Highest score | Wording | Note |
|---|---|---|
| ≥ 0.9 | Strong fight indication | **Display band only.** 0.9 never changes what is flagged. |
| 0.7–0.9 | Possible fight activity | |
| < 0.7 | Low fight indication | Used for windows inside a reported miss; never forms an incident. |

Every screen states that a score shows how strongly the detector reacted, is not a probability that a fight happened,
not proof, and says nothing about guilt; only an investigator's review confirms an incident.

Timeline states: potential fight (unreviewed), under review, confirmed by investigator, rejected by investigator,
uncertain (uncertain or insufficient footage), plus dashed "reported missed" segments.

## 4. The AI Detection Analyst

### Model choice

| Option | Local / private | Cost here | Verdict |
|---|---|---|---|
| **Gemma 4 26B (vision) via Ollama, already installed** | Yes, on this machine | No download. ~25 s cold, **~2.4 s per 3-frame description** warm (M4 Max) | **Selected.** Apache-2.0; vision-capable; reuses the platform's existing Ollama integration. |
| Qwen2.5 7B / Llama 3 8B (installed) | Yes | — | Text only: cannot look at frames. |
| Larger VLMs / video-native models (Qwen2.5-VL, LLaVA-Video) | Yes, if downloaded | Multi-GB download, slower | Not needed for describing a few stills; would require your approval to download. |
| Hosted multimodal APIs | **No** | Evidence leaves the server | Rejected: sensitive evidence. |

**Dev note:** the installed Ollama *app* is 0.14.2 and cannot load Gemma 4 (needs ≥ 0.20). The analyst uses Homebrew's
Ollama 0.23.2 on port 11435 (`PIP_ANALYST_OLLAMA_URL` in `.devdata/dev.env`), sharing the same model files. Your Ollama
app on 11434 is untouched.

### How it works (per completed X3D-M run)

1. **Measured footage profile** (OpenCV on the original, read-only, one sample per 0.5 s at 320 px): brightness,
   sharpness (variance of Laplacian), global camera shift (phase correlation), and frame-difference movement split
   into the left edge / X3D-M's centre square / right edge.
2. **Stored person boxes** (YOLO/ByteTrack, no new inference): people count, median height as a share of the frame,
   share outside the centre square, maximum box overlap, 90th-percentile speed in body heights per second.
3. **Fixed thresholds** (`analyst.THRESHOLDS`): set from general video rules of thumb, **not tuned on Pune or video171**:
   dark < 60/255; blurred < 60; moving camera ≥ 2 % of width per 0.5 s; outside-crop ≥ 50 %; small people < 15 % of
   frame height; crowded ≥ 6 people; overlap IoU ≥ 0.3; fast ≥ 1 body height/s; brief < 4 s; low resolution < 480 px.
4. **Findings**, each tagged *measured*, *AI-suggested* or *not enough evidence*:
   - every incident: the measured conditions that make X3D-M's job harder (crop, size, crowding, overlap, light, blur,
     camera motion, brevity, resolution);
   - incidents an investigator rejected: hedged hypotheses (fast movement, crowd, close contact, camera motion), or an
     explicit "no measured reason" finding;
   - every reported missed fight: X3D-M's highest score there, each measured condition that can explain a miss, or an
     explicit "no measured explanation";
   - up to five **busy stretches the detector scored low**: worded as places worth checking, never as missed fights;
   - a recording-level footage overview;
   - with the vision model on: a plain description of three frames per segment, labelled AI-suggested and unverified.
5. Investigators **agree / reject / note** each finding (append-only). The dashboard calls a recurring weakness
   *confirmed* only when an investigator agreed with at least one example; *seen in reviewed cases* when tied to an
   investigator-labelled item; otherwise *AI-suggested*.

What it never does: label anything a false positive or a missed fight without an investigator label; change X3D-M's
weights, thresholds or preprocessing; send images anywhere but a local Ollama (`_local_only` refuses any host other
than localhost, 127.0.0.1, ::1, host.docker.internal or the compose `ollama` service; tested). ADR-006 ("the LLM never
sees images") is amended accordingly for this one, admin-switched, local-only path; the case assistant is unchanged.

**Settings** (admin, `detection_analyst`): measurements on by default; local vision model **off by default**.

## 5. Investigator feedback and the evaluation dataset

- Incident decisions: confirmed fight, not a fight, uncertain, insufficient footage (plus "under review"). Optional
  comment. A changed decision is a new row (`supersedes_id`); history is shown; predictions are never touched.
- Missed fights: mark a time range from the player and report it; can be withdrawn (new row).
- `GET /api/detection-analysis/dataset?fmt=csv|json`: current label per item with the model snapshot, evidence hash,
  weights hash and timestamps. It is a **development** dataset; nothing retrains or changes the model.

## 6. Interface (Exhibit Bundle)

Direction chosen by you on the decision page: each potential incident is filed like a court exhibit, a numbered
manila tab standing up from the recording's full-length timeline. Charcoal grounds, warm paper ink, manila accent;
sage = confirmed, brick = rejected, slate dashed = uncertain, ochre dashed = reported missed. System sans, tabular
figures, authored stroke icons, themed selection/scrollbars/focus.

- **Recording workspace** (Fight investigation tab): four counts, the exhibit timeline (score area under the tabs,
  click to seek), player with "report a missed fight here", incident cards (still, times, wording, score bar, state,
  View incident), the analyst panel (status/progress, re-run, report button, footage overview, reported misses, "worth
  a second look"), "How to read the scores" and "Technical details" disclosures.
- **Incident viewer**: footage first; frame step (`,` `.`), play/pause (space), before / start / strongest / after
  jumps, 0.25–2× speed, a second-by-second strip of detector windows with the incident outlined, registered
  before/during/after stills, decision panel with history, the analyst's observations with clickable frames, and the
  exact detector output behind a disclosure.
- **AI Detection Analysis** (nav): totals (recordings, windows, high windows, incidents, confirmed, rejected,
  unreviewed, missed reported), why there is no accuracy score, recurring weaknesses with examples and evidence status,
  false alarms, missed incidents, recordings; evaluation-dataset export.
- **Detection Analysis Report**: the nine requested sections, stored immutably, exported as PDF (hash-checked) or JSON.
- The other tabs keep the evidence record, recording time, custody, tracks and the other rule events.

Checked in the browser at 1440×900 and 390×844 (no horizontal overflow). The design detector reported no findings.

## 7. Files

Backend: `app/services/fight.py`, `app/services/analyst.py`, `app/services/detection_report.py`,
`app/routers/fight.py`, migration `0006_fight_review_and_analyst.py`, models (`FightLabel`, `AnalystRun`,
`AnalystFinding`, `AnalystFindingReview`, `DetectionReport`), `experimental_x3d.py` (default on, plain disclaimer,
`maybe_queue`, chains the analyst), `worker/handlers.py` (chains X3D-M, `detection_analysis` handler), `jobs.py`,
`config.py` (`analyst_ollama_url`, `analyst_vision_model`), `routers/admin.py`, `evaluation/altercation_compare.py`
(X3D-M + rule baseline). Removed: `ai_engine/action/movinet.py`, `services/experimental.py`,
`routers/experimental.py`, `requirements-movinet.txt`, `models/movinet/`, two MoViNet test files.
Frontend: `styles.css` (new world), `api/fight.ts`, `components/fight.tsx`, `components/VideoPlayer.tsx` (speed,
frame step), `pages/EvidenceViewer.tsx`, `pages/IncidentViewer.tsx`, `pages/DetectionAnalysis.tsx`,
`pages/DetectionReport.tsx`, `pages/Admin.tsx`, `App.tsx`. Removed `ExperimentalMovinet.tsx`, `ExperimentalX3D.tsx`.
Deploy: MoViNet worker and build arg removed; `worker-analyst` added. Product/design context: `PRODUCT.md`,
`.impeccable/`.

## 8. Tests

`tests/test_fight_review.py` (8): plain-language incidents; append-only reviews that never touch predictions (DB
trigger checked); missed reports and withdrawal; analyst run on real footage with evidence statuses, frames, hedged
explanations and append-only findings; local-only vision guard; report sections, PDF and JSON export; dashboard and
dataset from real data only; frame endpoint; MoViNet routes gone, its table preserved. `test_x3d_experimental.py`
updated (default on, isolation from the analyst worker, automatic chaining after analysis). **Full suite: 79 passed**
(89 before − 19 MoViNet tests + 9 new). The frontend builds.

## 9. What is measured vs estimated, and known limitations

- **Measured:** X3D-M scores; footage brightness, sharpness, camera shift, movement by zone; people counts, sizes,
  positions, overlap, speed from stored tracks; investigator decisions.
- **Estimated / suggested:** the analyst's causal explanations (a measured condition *can* explain a miss; it is not
  shown to be the cause), vision-model descriptions, and the 0.9 display wording band.
- **Not available:** accuracy, precision, recall, F1. No independently labelled fight / non-fight test set exists.
- Fight detection is **not validated** and **not fixed**: on the Pune dev video X3D-M still misses the second
  confrontation (docs 17, 18). Gemma described the 1:38–1:46 frames as "no altercation visible", which shows why its
  output must stay a description, not a judgement.
- Licence: X3D-M weights (research/non-commercial wording) and RWF-2000 (no commercial use without approval) are
  unresolved; presenting X3D-M as a standard feature was your decision and does not resolve them. X3D-M is not in the
  Docker image.
- Thresholds of the analyst are untested on labelled data; the activity scan uses frame differences, which cameras with
  flicker or exposure jumps (as in parts of the Pune file) inflate.
- The platform is **not production-ready**: live CCTV, evidence integrity, access control and AI accuracy still need
  formal validation.
