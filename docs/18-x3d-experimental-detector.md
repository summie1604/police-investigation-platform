# 18: X3D-M experimental detector (restored from the hotel demo)

> **Update (2026-11-29):** X3D-M is now the platform's only fight detector and is on by default (the user's decision); the pipeline is unchanged. MoViNet was removed. See doc 19.


| | |
|---|---|
| Status | **EXPERIMENTAL. Disabled by default. Not for production. Not validated.** |
| Date | 2026-11-29 |
| Why | Doc 17: the fight detector that previously worked was X3D-M in the hotel demo, and it was never carried into this platform. |
| What was done | X3D-M restored **unchanged** as a second experimental detector, alongside MoViNet, using the same framework (admin gate, dedicated worker, separate storage, review panel, comparison tool). |
| What was not done | No threshold, crop or preprocessing tuned. MoViNet, the rule-based detector, the standard pipeline and the hotel demo left unchanged. |
| Licence | **Not cleared for deployment or distribution** (§2). Weights are git-ignored. |

## 1. What runs, exactly as originally

| Item | Value | Source |
|---|---|---|
| Model | pytorchvideo `x3d_m`, head `Dropout(0.3) + Linear(2048,2)`, raw logits → softmax | `predict.py` (verbatim in `ai_engine/action/x3d_infer.py`) |
| Weights | `backend/models/x3d_m/x3d_m_best.pt`, SHA-256 `5b8e4f95d3b7aa0d9df941f3fffbf07b8b35dac82ded4e994c60b91daa138a50`, a copy of the hotel-demo file. Read-only, git-ignored, refused if the hash differs. | `MANIFEST.json` |
| Classes | index 0 `non-violent`, index 1 `violent`; score = P(violent) | `predict.LABELS` |
| Frame view | Short side → 224 (bilinear), **centre crop** 224×224 | hotel `fight_detection.to_model_frame` (verbatim) |
| Tensor | BGR→RGB, /255, (x−0.45)/0.225 → (1, 3, 32, 224, 224) | `predict.preprocess` (verbatim) |
| Sampling | Keep a frame every 0.125 s of video; score the last 32 every 2 s once 4 s have elapsed | hotel `FightMonitor.push` (transcribed, parity-tested) |
| Window / stride | 4 s / 2 s | `FIGHT_WINDOW_SECONDS` / `FIGHT_STRIDE_SECONDS` |
| Review threshold | 0.7 (windows ≥ 0.7 are highlighted) | `FIGHT_THRESHOLD` |
| Grouping (viewer) | A positive window joins the open episode if its **end** is within 20 s of the episode's last positive end | `fight_detection.py:335` → `experimental_x3d.original_episodes` |
| Configuration | **Fixed.** The API accepts no settings; the admin setting accepts only `enabled` + `acknowledged_experimental` | `experimental_x3d.CONFIG` |

## 2. Licensing findings (checked 2026-11-29; not legal advice)

| Component | Finding | Implication |
|---|---|---|
| X3D-M weights (`visionlab-ai/school-violence-detection-models`) | Card tagged **MIT**, but its text says free for **research and non-commercial** use. Out of scope per the card: **public/personal surveillance without consent** and **production deployment without human review**. No LICENSE file. Author: a graduation thesis (UIT, VNU-HCM). No source-code repo linked. | Conflicting terms. Treat as research/non-commercial only until the author confirms. |
| Training data | Card: trained on **RWF-2000**. RWF-2000 README: no modification or redistribution and **no commercial use without SMIIP Lab approval**; not to be used in ways that harm privacy. | Deployment in a police product needs the dataset owner's approval or legal advice. |
| Backbone pretraining | Kinetics-400 (terms **not checked**) | To check |
| pytorchvideo | Apache-2.0 | Compatible |
| Code copied | `predict.py` (from the model folder; no licence header) and functions from your own hotel demo | Covered by the above |

**Conclusion:** acceptable for local, experimental research use in this dev environment. **Do not distribute the
weights, build them into an image, or enable the detector in any operational deployment** until the weights' licence
and RWF-2000 permission are resolved.

## 3. Dependency isolation

- The platform interpreter (`backend/.venv`) is unchanged: torch 2.15, OpenCV 5.1. No pytorchvideo is installed
  there (a test asserts this).
- The **isolated interpreter** `backend/.venv-x3d` is built from `requirements-x3d.lock.txt`, an **exact freeze** of
  the original model environment: Python 3.12, **torch 2.14.1, torchvision 0.29.1, pytorchvideo @ git 2ac6ed36,
  OpenCV 5.0.0.93, numpy 2.5.4, av 19.0.2**. Installed with `uv`. pytorchvideo is pinned to a git commit and comes
  from its upstream repository unless it is already in the local `uv` cache.
- A worker started with `PIP_WORKER_JOB_TYPES=x3d_analyse` (platform interpreter: DB, jobs, storage) launches
  `x3d_infer.py` **in the isolated interpreter** (`-I -B`). It reads JSON lines from stdout and stores them.
  Decoding happens in OpenCV 5.0, as originally. **This matters:** doc 17 showed that OpenCV 5.0 and 5.1 decode the
  same file differently enough to move model scores.
- The standard worker and the MoViNet worker never claim `x3d_analyse` (`jobs.EXPERIMENTAL_JOB_TYPES`; tested).
- Cancel terminates the subprocess. A crash or error is recorded on the run, the job fails without auto-retry, and
  nothing outside `x3d_*` is touched.

## 4. Storage, API and UI

| Layer | Implementation |
|---|---|
| Tables | `x3d_runs`, `x3d_predictions` (migration **0005**). Separate from MoViNet's `experimental_*` tables and from `events`. Predictions are **append-only** (trigger). Each prediction: id, run, case, evidence, recording, model, weights hash, config hash, window start/end (media s), frame start/end, P(violent), class scores, flagged (≥ 0.7), inference ms, `experimental = true`, processed time. Each run: runtime reported by the isolated process (torch/OpenCV/numpy/device), the fixed config and its hash, the source-evidence hash, counts and timings. |
| Admin | Setting `experimental_x3d`, **off by default**, admin-only. Enabling requires `acknowledged_experimental`. Audited. Independent of MoViNet's setting. Settings page: "X3D-M violence scores [EXPERIMENTAL]" with the licence warning. |
| API | `GET /api/experimental/x3d/status`; `POST /api/recordings/{id}/experimental/x3d` (no body); `GET …/x3d/runs`; `GET /api/experimental/x3d/runs/{id}`; `…/cancel`; `…/retry`; `…/comparison`. Case access control as everywhere. |
| UI | Evidence viewer: a separate "X3D-M violence scores [EXPERIMENTAL]" panel. It reuses the MoViNet panel's score strip (exported; MoViNet rendering unchanged), lists windows ≥ 0.7 as "model score" with Inspect footage, and shows the comparison with rule-based / investigator events using the original grouping. |
| Offline comparison | `evaluation/altercation_compare.py --with-x3d` adds X3D-M as a fourth system (isolated run, original grouping). The anti-leakage rules are unchanged (Pune refused in test). |

## 5. Regression tests

| Test | Result |
|---|---|
| Isolated env pinned (torch 2.14.1, OpenCV 5.0.0, numpy 2.5.4); platform env has no pytorchvideo | pass |
| Wrong weights refused | pass |
| Model contract: (1,3,32,224,224) → 2 logits; labels | pass |
| Preprocessing identical to the original `predict.py` (both the crop-then-preprocess path and the standalone path) | max diff **0.0** |
| Window sampling identical to `FightMonitor.push` at 25, 30 and 29.97 fps | identical |
| **`video171` vs the recorded October scan:** 54 windows, same start/end times, \|ΔP\| ≤ **0.05** | max **0.0469**, mean 0.0047; **37** windows ≥ 0.7 (recorded 38); **1** alert |
| Pune regression anchor (dev only): one alert 12–22 s, nothing ≥ 0.7 elsewhere; file hash unchanged | pass |
| Original episode rule (end-to-end merge ≤ 20 s) | pass |
| Integration: off by default; admin-only + acknowledgement; config not settable; independent of MoViNet setting; standard **and MoViNet** workers never run it; separate storage; MoViNet predictions, events, tracks and evidence state unchanged; evidence re-verifies; append-only; access control (404 for non-members); cancel / retry / disabled-while-queued; isolated-process failure recorded, no retry | pass (5 tests) |

**Residual difference to October:** the window at 14–18 s of `video171` scored 0.726 in October and **0.680 now**,
identical on CPU and MPS. Same file, code and pinned versions; cause unknown. It is within tolerance, but it crosses
0.7, so the positive count is 37, not 38. The alert outcome is unchanged.

**Full suite: 89 passed, 0 skipped** (76 existing + 13 new). The frontend builds. The panel was checked in the
browser.

## 6. Three detectors on the same footage (exploratory, NOT an accuracy result)

All three ran **through the dev application** (API + workers), each with its original/default operating rule:
- **rule-based:** platform defaults;
- **MoViNet:** platform default windows (5 frames, 0.5 s), grouped with the hotel demo's rule (≥ 0.9, 2-of-3);
- **X3D-M:** the original pipeline (≥ 0.7, 20 s merge).

### Pune (`EV-0001`; reference A = 13–46 s, B = 97–108 s from an UNVERIFIED visual review; C excluded)

Matching rule: temporal IoU ≥ 0.1 or start within 2 s, one match per reference (`evaluation/metrics.match_events`).

| | Rule-based | MoViNet | X3D-M |
|---|---|---|---|
| Predicted episodes | 0 | 6 | **1** |
| True positives | 0 | 1 (B, via a long 83–100.5 s episode starting 14 s early) | 1 (**A**) |
| Missed fights | A, B | A | B |
| False positives | 0 | **5** (incl. a duplicate in B) | **0** |
| Detection latency (episode start − reference start) | — | −14 s (B) | **−1 s (A)**: first positive window 12–16 s |
| Window separability AUC (A+B vs rest) | — | 0.45 | **0.76** |
| Processing (M4 Max) | 17 s (analysed at 52 fps) | 5.0 s model / 8.7 s wall; 34.7 windows/s (CPU) | 29.4 s model / 45.4 s wall; 3.0 windows/s (MPS) |

### `video171` (uploaded to `VAL/2026/001` as dev footage; **no verified labels**, so no TP/FP counts)

| | Rule-based | MoViNet | X3D-M |
|---|---|---|---|
| Output | **0 events** of any kind | 7 episodes (10–16, 20–24, 39–45, 59–63, 66–68, 72–81, 91–93 s); 106 of 110 windows ≥ 0.5 | **1 episode 4–110 s** (37 of 54 windows ≥ 0.7, peak 1.00) |
| Processing | — | — | 16.4 s model / 23.8 s wall |

**Reading:**
- On these two videos, X3D-M is the only detector whose scores track the visible confrontations. It also has the
  only zero-false-positive result on Pune.
- It still **misses Pune fight B and the second half of A**, probably because of the centre crop (doc 17 §6.3).
- MoViNet flags much of the footage. The rule-based detector finds nothing.
- **Two dev videos, one of which was used to choose this model, prove nothing about accuracy.** Fight detection is
  **not fixed** until it is validated on multiple independently labelled fight and non-fight videos (doc 07 /
  `evaluation/altercation_compare.py --with-x3d`). Earlier hotel-demo results also showed X3D-M scoring a running
  crowd at 0.99.

Both evidence files re-verified after all runs. The Pune and `video171` sources are unchanged.

## 7. How to run (development only)

```bash
cd backend
uv venv --python 3.12 .venv-x3d && uv pip install --python .venv-x3d/bin/python -r requirements-x3d.lock.txt
cp <approved copy>/x3d_m_best.pt models/x3d_m/        # SHA-256 must match MANIFEST.json
.venv/bin/alembic upgrade head                        # migration 0005
PIP_WORKER_JOB_TYPES=x3d_analyse .venv/bin/python -m worker.runner
```
Then an administrator enables it under **Settings → X3D-M violence scores** (dev/research only).

**Not containerised:** no Docker image or Compose service was added, deliberately, because the licence forbids
treating it as deployable (§2).

## 8. Next

1. Resolve the licences: the weights' author on MIT vs non-commercial, and SMIIP Lab for RWF-2000. Check the
   Kinetics-400 terms.
2. Build the labelled evaluation set (doc 07) and run `altercation_compare --with-x3d` on dev.
3. Only then consider spatial coverage (doc 17 §6.3: right crop / letterbox / tiled views) as a **dev-split**
   experiment, frozen before test.
