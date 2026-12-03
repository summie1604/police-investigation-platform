# 16: MoViNet experimental altercation detector

> **Superseded (2026-11-29):** MoViNet was removed from the platform at the user's request. See doc 19.


| | |
|---|---|
| Status | **EXPERIMENTAL. Disabled by default. Not validated.** |
| Date | 2026-11-29 |
| Background | `15-movinet-integration-investigation.md`: MoViNet was never in `cctv_nlp-main`. Its weights exist locally. In exploratory runs, its scores barely separated the Pune fights from ordinary activity. |
| What this adds | An administrator-gated, separately executed model that stores per-window **scores**, never events. A review UI, and a labelled-footage comparison tool. |
| What this does not do | Change the default analysis pipeline. Create, modify or suppress any event. Claim any accuracy. |
| Licence | **Unconfirmed.** The upstream repository has no LICENSE file. Must be cleared before any operational use. |

---

## 1. Model as integrated

| Item | Value | How it was established |
|---|---|---|
| Variant | MoViNet **A0 or A1**, streaming (causal), violence classifier from engares/MoViNets-for-Violence-Detection. The exact training row is not recorded upstream. | 172 px input; upstream `model_specs` (172 px = A0/A1) |
| Framework / runtime | TFLite flatbuffer (exported from TF 2.15 / tf-models-official 2.15), run with **ai-edge-litert 2.3.0** (XNNPACK CPU) | Signature inspected; `requirements-movinet.txt` |
| Weights | `backend/models/movinet/model.tflite`, 39,526,892 bytes, SHA-256 `d9a2224fef3f81ec648e63f3c2fc8ef40f6358c68b38236347b1f46140437ecd`. A local copy of the upstream file (identical to the hotel-demo copy), read-only (0444), **git-ignored**, described by `MANIFEST.json`. **Nothing was downloaded.** | `shasum` |
| Hash enforcement | The model refuses to load if the file's hash differs (`MovinetUnavailable`). Every run and every prediction records the hash. | `test_missing_weights_and_wrong_hash_are_refused` |
| Input | `image [1,1,172,172,3]` float32 RGB in [0,1]; **letterboxed** (aspect kept, zero padding, centred), as `tf.image.resize_with_pad` in training | `ai_engine/action/movinet.py:letterbox`; tests |
| Recurrent state | 124 tensors (57 float32, 67 int32). **Zero at the start of every window**, fed back after every frame. Windows are independent. | `test_windows_are_independent_state_is_reset` |
| Output | `logits [1,2]` → softmax. **Index 0 = Fight, 1 = No_Fight**, from upstream `CLASSES`; the file carries no labels. A window's score is that of its **last** frame. | upstream code; hotel-demo labelled check |
| Frame sampling (default) | **5 consecutive samples 0.5 s apart** (2.5 s window), stride 1 s, so windows overlap by 1.5 s. This matches A0/A1 training (5 frames, 15 source frames apart at 30 fps). It is not tuned. | training notebook |
| Configurable | `frames_per_window` 1–32, `frame_spacing_s` 0.04–2, `stride_s` 0.2–30, `flag_threshold` 0–1, `damaged_white_fraction` 0.1–1. Unknown keys are rejected. **The exact config and its hash are stored on every run.** | `MovinetConfig` |
| Threshold | `flag_threshold` (default 0.5 = argmax) only decides which windows are **highlighted for review**. **No threshold has been validated.** | — |

## 2. Architecture

```
Administrator ──(Settings → Experimental detectors, audited)──► system_settings.experimental_movinet.enabled
Investigator (case edit access) ── POST /recordings/{id}/experimental/movinet ──► experimental_runs (queued) + job movinet_analyse
                                                                                   │
standard worker (PIP_WORKER_JOB_TYPES unset) ── NEVER claims movinet_analyse ──────┘ (jobs.EXPERIMENTAL_JOB_TYPES excluded)
experimental worker (PIP_WORKER_JOB_TYPES=movinet_analyse) ── claims it
   → re-checks the setting (disabled meanwhile → run cancelled, nothing scored)
   → loads weights (hash-verified) → reads the evidence file read-only → independent overlapping windows
   → experimental_predictions (append-only, batch-committed) + run stats → audit entries
Investigator UI ── EvidenceViewer "MoViNet altercation scores  [EXPERIMENTAL]" ── score strip, flagged windows,
                   inspect footage, comparison with rule-based / investigator events
```

The model runs **directly on video clips**. It does not depend on YOLOv8 or ByteTrack (doc 15 §6). Rule-based and
investigator events are shown alongside it for comparison only. YOLOv8, ByteTrack, ResNet50, the rule-based
heuristics, evidence processing and the assistant/RAG are unchanged.

### Separation of result types

| Type | Where | Created by | Label in UI |
|---|---|---|---|
| **Model prediction** (MoViNet window score) | `experimental_predictions` | experimental worker | "model score", EXPERIMENTAL badge |
| **Rule-based event** | `events` (`detection_method` heuristic/rule, `certainty` suspected/rule_based) | standard worker | "rule based" / "suspected" |
| **Investigator-reviewed event** | `events` + `event_reviews` (append-only) | investigator | review status |
| **Confirmed finding** | report / case notes | investigator | — |

A MoViNet prediction never becomes an event automatically. If an investigator sees something in the footage, they
record it through the existing manual-event workflow, which is investigator-reported.

### Prediction record (each row)

`id`, `run_id`, `case_id`, `evidence_id`, `recording_id`, `model_name`, `model_version`, `weights_sha256`,
`config_hash`, `window_index`, `window_start`/`window_end` (media seconds), `status` (scored | incomplete |
decode_error), `fight_score`, `class_scores` {Fight, No_Fight}, `predicted_class`, `flagged` (≥ the run's
review threshold), `inference_ms`, `frames_used`, `damaged_frames`, `reason`, `experimental = true`,
`processed_at`. The run row holds the full config, runtime, source-evidence hash, counts and timings. Predictions are
**append-only** (PostgreSQL trigger, migration 0004).

### Reliability guarantees (all tested)

| Requirement | How |
|---|---|
| Disabled by default; admin-only enable | Setting absent → disabled. Only `admin` may PUT it. Enabling requires `acknowledged_experimental: true`. Audited as `settings.update` with before/after. |
| Asynchronous, cannot block ingestion | Upload and probe are unchanged. The run is a job. |
| Cannot interfere with live recording or standard analysis | The standard worker excludes experimental job types. The experimental worker is a separate process/container, CPU-limited in Compose (`MOVINET_CPUS`, default 2, memory 2 GB), evidence mounted read-only. |
| Never overwrites, suppresses or modifies other results | Writes only `experimental_*` tables. Does not touch `processing_status`, events, tracks or custody. Verified by counting events/tracks before and after. |
| Failures do not corrupt evidence | Source opened read-only. Nothing written beside it. Failure → run `failed` with the message, job failed (no auto-retry), audit entry. Evidence re-verifies OK. |
| Cancel and retry | Cancel before start, or mid-run via job cancel (windows already scored are kept, run labelled `cancelled`). Retry = a **new** run with the same config; old runs stay. |
| Disabled while queued | The worker re-checks the setting and cancels the run without scoring. |
| Incomplete windows | The tail window running past the end is stored as `incomplete` (no score). |
| Undecodable frames | The window is stored as `decode_error` with the frame index. The run continues. |
| Damaged frames | Heuristic flag per frame (fully washed-out or flat); the count is stored per window. See §5 for its limits. |
| One run at a time per recording | 409 while queued/running. |

## 3. User interface

- **Settings → Experimental detectors (admin):** status, model availability (file, hash, runtime), default
  settings, and the enable button behind an "I understand this detector is experimental" checkbox.
- **Evidence viewer → "MoViNet altercation scores [EXPERIMENTAL]" panel:**
  - disclaimer banner; enabled/disabled and available state; model version, runtime and weights hash;
  - settings form with training-matched defaults; run selector with status, progress, cancel and re-run;
  - score strip (one bar per window, dashed review-threshold line, lanes for rule-based altercation events and
    investigator-reported or reviewed events; click to seek);
  - score distribution (min / median / 90th percentile / max);
  - table of windows at or above the review threshold, each shown as **"model score …"**, never "fight". It shows
    damaged-frame counts and overlaps, with an **Inspect footage** button that seeks the player;
  - un-scored windows with reasons;
  - investigative comparison: episodes with viewer-chosen grouping (score ≥, *n* of last *m*), and overlap with
    rule-based and investigator events, labelled "overlap is not accuracy";
  - provenance: full settings, config hash, source hash, inference time and throughput.
- **When disabled:** the panel says so, and existing runs stay viewable and labelled.

## 4. Evaluation workflow

`python -m evaluation.altercation_compare --manifest M --split dev|test [--frozen F] [--threshold --need --of --merge-gap --movinet-config]`

- **Systems:**
  1. `rule_based`: the existing heuristic through the normal analyser.
  2. `movinet`: window scores grouped into episodes.
  3. `combined`: the union, for investigative comparison only.
- **Per system and per camera:**
  - TP, FP and FN; precision, recall and F1 with Wilson 95% CIs (match rule: tIoU ≥ 0.1 or start within 2 s);
  - **false positives per camera-hour**;
  - **detection latency** (earliest matching prediction start − labelled start);
  - **throughput** (rule-based analysed frames/s and × real time; MoViNet windows/s and × real time).
- **MoViNet score distributions:** 10-bin histograms inside vs outside labelled altercations, and window-level **ROC
  AUC**. Windows partly inside a label are excluded as ambiguous.
- **Anti-leakage:**
  - `--split test` requires `--frozen` with an identical config hash, and appends to `test_ledger.jsonl`.
  - Manifest entries marked `"exploratory": true` are refused in test.
  - **The Pune video's hash is permanently refused in test** (`DEV_ONLY_SHA256`).
  - Recall is computed only for `events_complete` videos.
- **Status:** the scoring helpers and guards are unit-tested (`test_altercation_compare.py`). An end-to-end run
  worked on a 20 s fixture with a placeholder label (plumbing only, not a result). **No labelled footage exists yet,
  so no precision, recall or F1 has been measured for either detector.**

## 5. Exploratory observation on the Pune video (dev only, not an evaluation)

A run through the real UI and worker with default settings (5 frames, 0.5 s spacing, stride 1 s):
- **Windows:** 176 planned, **175 scored**, 1 incomplete tail window.
- **Scores:** median 0.84; 162 of 175 windows ≥ 0.5.
- **Timing:** model time 5.05 s (28.9 ms per window), wall time 8.73 s including decode, about **20× real time** on
  an M4 Max CPU.
- **Grouped (score ≥ 0.9, 2 of 3): 6 episodes.**
  - 1:10–1:16 (outside), 1:23–1:40 (runs into confrontation B), 1:42–1:44 (inside B), 1:57–1:59 (outside),
    2:41–2:44 (outside), 2:46–2:51 (outside).
  - **None overlaps confrontation A** (≈ 0:13–0:46, doc 14). Four of the six are outside both confrontations.
  - This is consistent with doc 15: on this footage the model does not distinguish the confrontations. The
    confrontation intervals are still unverified by a human.
- **Unchanged afterwards:** the 6 rule-based events, the 126 tracks and the evidence hash.

**Damaged-frame heuristic:** it flagged the fully washed-out bursts (about 78 s and 113 s) but **not** the partly
corrupted frames around 5 s and 16 s. It was deliberately **not** re-tuned on this video. A better damage detector
needs its own labelled data.

## 6. Hardware and performance

| | Measured | Notes |
|---|---|---|
| Model file | 38 MB | — |
| Experimental worker memory | **≈ 435 MB RSS** after a run (standard worker idle: 122 MB) | M4 Max, macOS, ai-edge-litert 2.3.0 |
| Inference | ≈ 29 ms per 5-frame window on CPU (XNNPACK); ≈ 20× real time for 1080p 25 fps with decode | Decode dominates for high-resolution files |
| GPU | Not used | No GPU needed at this scale |
| Live cameras | Not supported (recorded evidence only) | Latency would be at least one window (2.5 s) plus stride |
| x86 / Docker image | **Unverified.** `PIP_INSTALL_MOVINET=1` build and `--profile experimental` written and `docker compose config` validated; the image was **not built** in this session. ai-edge-litert publishes manylinux x86-64 and aarch64 wheels, but this was not checked. | Verify before use |

## 7. How to use (development)

```bash
cd backend && uv pip install --python .venv/bin/python -r requirements-movinet.txt   # runtime (optional)
cp <approved copy>/model.tflite models/movinet/model.tflite                         # SHA-256 must match MANIFEST.json
.venv/bin/alembic upgrade head                                                      # migration 0004
PIP_WORKER_JOB_TYPES=movinet_analyse .venv/bin/python -m worker.runner               # experimental worker
```
An administrator then enables it under **Settings → Experimental detectors**.

Docker: `PIP_INSTALL_MOVINET=1 docker compose --profile experimental up -d --build` (unverified, see §6).

## 8. Tests

| File | Tests | Covers |
|---|---|---|
| `test_movinet_engine.py` | 11 | Letterbox and RGB order; input shape/dtype/range; softmax and class order; damaged-frame heuristic; config defaults and validation; window plan (overlap, consecutive sample indices, incomplete tail); missing weights and wrong hash refused; real model contract (124 states, runtime); state reset between windows; whole-video scoring without writing files; cancel; unreadable input |
| `test_movinet_experimental.py` | 8 | Disabled by default; only admin can enable and must acknowledge; standard worker never runs it; storage fields; append-only trigger; existing events, tracks and status unchanged; evidence re-verifies; access control (404 for non-members); cancel and retry; disabled-while-queued; model failure recorded, no retry, nothing harmed; invalid config rejected; episode grouping |
| `test_altercation_compare.py` | 6 | Interval union, latency, window labelling, AUC, histogram; test split needs frozen config; changed settings refused; exploratory and Pune footage refused in test |

**Full suite: 76 passed, 0 skipped** (including 4 live-RTSP tests). The frontend typechecks and builds. The UI flow
was checked in the browser: start, completion, strip, table, inspect seek and comparison.

## 9. Not done / next

1. **Licence review** of the trained weights (blocking for any operational use).
2. **Labelled evaluation set** (doc 07) and a dev-split comparison. Only then choose a threshold and grouping, freeze
   them, and run the test split once.
3. Build and verify the Docker experimental image on the target x86 server.
4. A better damaged-frame detector, evaluated on its own labels.
5. Export of experimental predictions in reports is intentionally **not** implemented. Reports contain only reviewed
   material.
