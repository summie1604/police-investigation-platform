# 17: Fight-detection regression investigation

| | |
|---|---|
| Date | 2026-11-29 |
| Question | Fight detection reportedly worked in the previous project but misses the Pune altercations in the new platform. Did we lose functionality, change preprocessing or inference, disconnect a model, or introduce a bug? |
| Method | Source code and git history of every candidate project; reproduction of the old pipeline with its **own extracted code, own weights and own environment**; the same Pune file for every system; tensor-level parity checks. **No code, threshold or model was changed.** |
| Pune video | Exploratory/dev only. SHA-256 `5d1dfd05…1579`, unchanged after every run. Reference intervals A ≈ 0:13–0:46, B ≈ 1:37–1:48, C ≈ 2:32–2:40 (uncertain) are an **unverified** visual review (doc 14). |

## Short answer

1. **What made the previous implementation detect fights?** Not `cctv_nlp-main`, which has no fight detection at
   all. It was the **X3D-M violence classifier** in the hotel demo (`~/Desktop/smart_cctv-hotel-demo`, integrated
   25 Oct 2026). That is a trained 3D-CNN video classifier (pytorchvideo X3D-M, Kinetics-400 pretrained, fine-tuned
   2-class violent / non-violent; weights `x3d_m_best.pt`, SHA-256 `5b8e4f95…a50`). It scored 4-second clips of 32
   frames, a window every 2 s, `P(violent) ≥ 0.7`, with positives within 20 s merged into one alert. Its "success"
   was **one real fight clip** (`video171.mp4`).
2. **What changed?**
   - On 27 Oct the hotel demo itself **replaced X3D-M with MoViNet** (commit `49421f5`).
   - The new platform was then built from `cctv_nlp-main` and NewVis, which contain **neither** model. It received
     only NewVis's rule-based heuristic.
   - Later, MoViNet was added as an experimental option (doc 16). **X3D-M was never brought into the new platform.**
3. **Why does the new platform miss fights?** Neither of its detectors is the one that worked:
   - **The rule-based heuristic** structurally cannot see these fights (doc 14: pair motion peaked around 1.0
     against the 1.8 required; 0 candidates generated).
   - **MoViNet** scores almost everything as fight-like on this camera (no separation).
   - **The old X3D-M pipeline**, reproduced unchanged, **detects the onset of fight A (0:12–0:22, P = 1.00) with
     zero false positives in the rest of the video.** It still **misses fight B and the second half of A.** The
     evidence points to its centre-crop preprocessing discarding the sides of the 16:9 frame where those happen
     (hypothesis supported by a diagnostic, §6.3).
4. **Can we restore the previous behaviour without replacing the architecture?** **Yes.** X3D-M fits the
   experimental-detector framework built for MoViNet (admin gate, separate worker, separate prediction storage,
   review UI, comparison tool), and its weights, code and environment are all still on this machine. Nothing in
   case management, evidence, access control, YOLOv8, ByteTrack, ResNet50 or RAG needs to change.
5. **Smallest reliable fix:** add X3D-M as a second detector behind the existing experimental framework. Reproduce
   the hotel pipeline **exactly** (centre crop, 32 frames over 4 s, stride 2 s, 0.7, 20 s merge). Run it in an
   **isolated environment pinned to the versions that produced the recorded results**. Gate it with a parity test
   against the recorded `video171` scores. Then evaluate it against labelled footage before anyone relies on it
   (§9).

## Root-cause classification

| # | Category | Finding | Status |
|---|---|---|---|
| 1 | Model regression | **The working model (X3D-M) was dropped.** First the hotel demo replaced it with MoViNet; then the new platform was built from repos that never had it. | **Confirmed** (git history `de31661` → `49421f5`; source of `cctv_nlp-main`; platform code) |
| 2 | Preprocessing regression | None inside the platform. MoViNet tensors are bit-identical to the hotel demo's for the same decoded frames (max diff 0.0). X3D-M's own centre crop discards about 44% of a 16:9 frame; this limits the *old* pipeline too. | Confirmed (no regression); crop effect = **supported hypothesis** |
| 3 | Frame sampling / temporal window | The platform's MoViNet default (5 frames, 0.5 s apart) differs from the hotel's (12 frames at 5 fps). It changes which windows score highest, but neither setting separates fights on Pune (AUC 0.46 vs 0.57). The rule heuristic's 5 fps sampling is not the cause (motion is normalised per second; 0 candidates). | Confirmed difference; **not the cause** |
| 4 | Threshold / aggregation | No threshold mismatch causes the miss. X3D-M's 0.7 / 20 s merge was reproduced exactly. Lowering thresholds was **not** tried, per instructions. | Confirmed |
| 5 | Tracking | The heuristic keys pairs on per-video ByteTrack IDs (NewVis used global IDs), and tracks fragment in scuffles (doc 14). No pair ever passed the motion check, so this did not cause the Pune miss. X3D-M and MoViNet do not use tracking. | Confirmed (not the cause here) |
| 6 | Event pipeline bug | None. The heuristic generated **0** candidates before any filter; `analysis.persist` writes every event; the API and UI show all pending events. All 176 MoViNet predictions stored and displayed. | Confirmed (no bug) |
| 7 | Frontend / database display | None. | Confirmed |
| 8 | Weights / dependencies | MoViNet weights identical (`d9a2224f…`). **New: decoded pixels differ between OpenCV 5.0.0 (hotel env) and 5.1.0 (platform env):** mean 1.5/255 per channel, 99.9% of pixels. That alone changes MoViNet scores by up to **0.137** (median 0.018) with identical code. | **Confirmed** (dependency sensitivity; must be controlled when porting) |
| 9 | Previously overstated performance | "Detected fights accurately" rests on **one** clip (`video171`). The hotel report itself says "one clip is not an accuracy measurement" and records **0.99 false positives** on a running crowd. The model card's 0.92 validation accuracy is on its own dataset (not named in the local card). | **Confirmed** |
| 10 | Other | The Phase 0 audit did not look at the hotel demo or the X3D-M folder, so the working model was never flagged. | Confirmed (process gap) |

---

## 1. The candidate implementations

| Project | Fight/altercation detection in the code | Evidence |
|---|---|---|
| `~/Downloads/cctv_nlp-main` | **None.** 116 files; its "events" are single-object detections with captions (`src/annotator/event_builder.py`: "Person in blue clothing on cam_1"). No fight, violence, altercation, MoViNet, X3D, TFLite or TensorFlow anywhere. Only model file: `yolov8m.pt`. | Full file listing and text search |
| `~/Downloads/NewVis.AI-main` | Rule-based `anomaly_detector.check_anomaly`: proximity + relative motion + oscillation. Its own docstring: "Drop in a trained action-recognition model later". | Source |
| `~/Desktop/smart_cctv-hotel-demo` | **X3D-M** (commits `de31661`…`816db79`, 25–27 Oct) → **MoViNet** TFLite (`49421f5`, 27 Oct onward), plus fall and contact relabelling layers. An optional Gemini cloud clip-analysis prototype exists (off by default) and is not a detector of the pipeline. | Git log; `FIGHT_INTEGRATION_REPORT.md`; `MOVINET_INTEGRATION_REPORT.md` |
| `~/Desktop/x3d-m-violence-model` | X3D-M weights, `predict.py`, model card, own `.venv` | Files |
| `police-investigation-platform` | Rule-based altercation (NewVis port) **and** experimental MoViNet (doc 16). **No X3D-M.** | Source |

## 2. The previously working implementation: X3D-M in the hotel demo (as of commit `816db79`)

| Item | Value | Code |
|---|---|---|
| Model | X3D-M (pytorchvideo `x3d_m`), Kinetics-400 pretrained, fine-tuned; head `Dropout(0.3) + Linear(2048, 2)` | `x3d-m-violence-model/predict.py: ViolenceX3D` |
| Type | Trained, fine-tuned action-recognition classifier (**not** custom from scratch, **not** heuristic) | model card |
| Weights | `x3d_m/x3d_m_best.pt`, 36,353,579 bytes, SHA-256 `5b8e4f95d3b7aa0d9df941f3fffbf07b8b35dac82ded4e994c60b91daa138a50` (matches the hotel report) | `shasum` |
| Source / dataset | Hugging Face `visionlab-ai/school-violence-detection-models`. The local model card does **not** name the dataset or licence; the hotel report's "RWF-2000" is unverified here. | `MODEL_CARD.md` |
| Classes | `["non-violent", "violent"]`; P(violent) = softmax index 1 | `predict.LABELS` |
| Reported performance | Validation accuracy 0.92, precision 0.942, recall 0.895, F1 0.918, on its **own** test set | `x3d_summary.json` |
| Environment | Python 3.12, torch 2.14.1, pytorchvideo 0.1.5, OpenCV 5.0.0, numpy 2.5.4, Apple MPS | `.venv` |
| Frame sampling | Each decoded frame at video time *t* is kept if *t* ≥ the next sample time; step = 4 s / 32 = **0.125 s** (≈ 8 fps), ring of 32 | `fight_detection.FightMonitor.push` |
| Window | **32 frames covering 4 s**; a window every **2 s** (stride), so windows overlap by 2 s | `FIGHT_WINDOW_SECONDS=4`, `FIGHT_STRIDE_SECONDS=2` |
| Spatial preprocessing | BGR frame → resize **short side to 224** (bilinear) → **centre crop 224×224** | `fight_detection.to_model_frame` |
| Tensor | Frames sent as uint8 BGR (N,224,224,3) to `fight_service.py`, which calls `predict.preprocess`: BGR→RGB, /255, (x−0.45)/0.225, shape **(1, 3, 32, 224, 224)** | `fight_service.py`, `predict.preprocess` |
| Batch | 1 window per call | — |
| Threshold | **P(violent) ≥ 0.7** | `FIGHT_THRESHOLD` |
| Aggregation | A positive window opens a per-camera episode; positives within **20 s** of video extend it (max confidence, windows +1) | `FIGHT_MERGE_SECONDS` |
| Events | One `possible_fight` row in `fight_alerts` per episode, plus an evidence clip | `db.FightStore` |
| Tracking dependency | **None** for scoring; visible GIDs were attached for context only | — |
| Background processing | Separate HTTP model service in its own venv; camera threads never block; a full queue drops windows (counted) | `fight_detection.ServiceClient` |

**Measured vs demonstrated (from the hotel's own records):**
- **Measured on real fight footage:** **one clip.** `video171.mp4` gave 38/54 windows ≥ 0.7, positives 4–26, 38–46 and
  54–110 s, the calm stretch at 0.00–0.16, and one alert (`fight_eval/video171_scan.json`).
- **Measured on non-fight footage:** 3 demo cameras × 89 windows. Median about 0. But a running crowd scored
  **0.99** (false positive) (`fight_eval/demo_videos_scan.json`).
- **Demonstrated, not measured:** the end-to-end alert in the dashboard (F-1), and the RAG answers.
- No precision or recall on labelled CCTV was ever measured.

### Hotel-demo MoViNet (the replacement, for completeness)
12 frames at 5 fps (2.4 s), stride 1 s, letterbox 172, P(Fight) ≥ 0.9 with a 2-of-3 window confirmation, then
fall and contact relabelling layers tuned on one street clip. The hotel report records low specificity ("No single
threshold separated the demo footage").

## 3. New platform architecture (current)

```
Upload → ingest (hash, 0440, custody) → probe → Recording
  → analyse_recording job (standard worker) → VideoAnalyzer: FrameSampler 5 fps → YOLOv8 → ByteTrack
       → AltercationAnalyzer (pairwise centroid heuristic, NewVis defaults) → events (heuristic, suspected)
  → [EXPERIMENTAL, admin-gated] movinet_analyse job (experimental worker only)
       → letterbox 172 → independent windows (default 5 frames, 0.5 s apart, stride 1 s) → experimental_predictions
  → API → Evidence viewer (events list; experimental MoViNet panel)
```

Code: `backend/ai_engine/analyzer.py`, `ai_engine/events/altercation.py`, `ai_engine/action/movinet.py`,
`app/services/analysis.py:persist`, `app/services/experimental.py`, `worker/handlers.py`.

## 4. Line-by-line comparison

| Area | Previous working (hotel X3D-M) | New platform: rule-based | New platform: MoViNet (experimental) | Difference and impact |
|---|---|---|---|---|
| Model architecture | X3D-M 3D-CNN, 2-class, fine-tuned | None (geometric rule on track boxes) | MoViNet-A0/A1 streaming, 2-class | **The working model is absent.** |
| Model weights | `x3d_m_best.pt` `5b8e4f95…` | — | `model.tflite` `d9a2224f…` (same as hotel MoViNet) | X3D-M weights never ported |
| Framework | torch 2.14.1 + pytorchvideo 0.1.5 (own venv) | numpy | ai-edge-litert 2.3.0 | Different stacks |
| Video decoding | OpenCV **5.0.0** `VideoCapture`, every frame | OpenCV 5.1.0, sampled | OpenCV **5.1.0**, forward grab/retrieve | **5.0 vs 5.1 decode differs (≈1.5/255 per channel); MoViNet scores move up to 0.137.** Must pin the decoder when porting X3D-M |
| Frame sampling | ≈ 8 fps (every 0.125 s) | 5 fps | 2 fps default (0.5 s spacing); hotel used 5 fps | — |
| Input resolution | 224×224 **centre crop** of short-side-224 | full frame to YOLO 640 | 172×172 **letterbox** (whole frame) | **Centre crop drops about 44% of a 16:9 frame** (x < 420 and x > 1500 of 1920 px) |
| Colour format | BGR → RGB in `preprocess` | — | BGR → RGB in `letterbox` | Same |
| Normalisation | /255, (x−0.45)/0.225 | — | /255 | Per-model, both correct |
| Temporal length | 32 frames, 4 s | per-pair streak ≥ 4 samples and ≥ 2 s | 5 frames, 2.5 s (hotel: 12, 2.4 s) | — |
| Sliding window | 4 s every 2 s | per frame | 2.5 s every 1 s | — |
| Batch | 1 | — | 1 | — |
| Threshold | 0.7 | rel ≥ 1.8, both speeds ≥ 0.4, proximity ≤ 1.6 widths | review highlight 0.5 (not an alert) | — |
| Aggregation | 20 s merge into episodes | per-pair cooldown 8 s | none stored; viewer-side grouping only | — |
| Event persistence | `fight_alerts` row + clip | `events` (suspected) | `experimental_predictions` only (never events) | Deliberate (doc 16) |
| Tracking dependency | none | **yes** (ByteTrack IDs) | none | Heuristic fails when boxes merge or IDs switch |
| Event storage | SQLite, separate table | PostgreSQL `events` | PostgreSQL experimental tables | — |

## 5. MoViNet integration audit

| Check | Result |
|---|---|
| Correct weights | Yes. SHA-256 verified on load; identical to the hotel and upstream copies. |
| Correct variant | The file is A0/A1 streaming (172 px input, 124 state tensors). The streaming (causal) export is used in streaming mode: states zero per window and fed back each frame. **Correct.** |
| Preprocessing | `resize_with_pad` equivalent, RGB, /255. **Bit-identical tensors to the hotel implementation** (max diff 0.0, 11 frames). |
| Sequence construction | Consecutive samples in time order. Default 5 frames at 0.5 s matches A0/A1 training; the hotel used 12 at 5 fps. |
| Class mapping / output | Index 0 = Fight, softmax of the last frame. Matches upstream and hotel. |
| Window length | 2.5 s default, configurable. Both lengths tried; neither separates fights on Pune. |
| Hidden errors | None. Failures recorded on the run; tested (doc 16). |
| Score parity with hotel (same settings) | Same code in **the same environment: identical** (0.0). Platform environment vs hotel environment: up to 0.137, caused by the OpenCV decode difference (§4). |
| Conclusion | **No integration defect.** MoViNet's weak separation on Pune is the model's behaviour on this footage, not a bug. |

## 6. Reproduction results (same Pune file, whole recording)

### 6.1 Systems and settings, exactly as originally configured

| System | Code used | Settings |
|---|---|---|
| **A: previous X3D-M pipeline** | `fight_detection.py`, `fight_service.py`, `tools/fight_scan.py`, `recording_config.py` **extracted from hotel commit `816db79`** into a scratch folder (no checkout; hotel repo untouched); model folder `predict.py` unchanged; its own venv | 32 frames / 4 s, stride 2 s, centre crop, P ≥ 0.7, 20 s merge |
| **B: new rule-based** | Platform analysis job (doc 14, `yolov8s`; replayed with `yolov8m`, same outcome) | NewVis defaults (port verified identical: 1.8 / 0.4 / 1.6 / 4 / 8 s / 2 s / 2 flips) |
| **C: new MoViNet (experimental)** | Platform engine via UI and worker (doc 16); the hotel config via the hotel wrapper (doc 15) | 5 frames @ 0.5 s, stride 1 s (platform default); 12 @ 5 fps, ≥ 0.9, 2-of-3 (hotel) |

**Reproduction check for A:** re-running the extracted pipeline on `video171.mp4` gave 54 windows and **37** ≥ 0.7,
against **38** recorded in October. Max per-window difference 0.047 (MPS run-to-run). The old pipeline is
faithfully reproduced.

### 6.2 Results on Pune

| | A: X3D-M (old) | B: rule-based | C: MoViNet platform default | C′: MoViNet hotel config |
|---|---|---|---|---|
| Windows / candidates | 87 windows, 0 failed | 0 candidates | 175 scored, 1 incomplete | 174 |
| Fight A (0:13–0:46) | **Detected onset:** windows 12–22 s at 0.96–1.00 (4/18 ≥ 0.7); 22–46 s missed | missed | no episode (≥ 0.9, 2-of-3) | 1 episode 32–36 s |
| Fight B (1:37–1:48) | **missed** (max 0.048) | missed | episodes 1:23–1:40 and 1:42–1:44 | 1 episode 101–104 s |
| Segment C (uncertain) | max 0.005 | — | — | — |
| Outside A/B/C | **0 false positives** (max 0.034, 57 windows) | 0 | 4 episodes outside | 5 episodes outside |
| Alerts at the original rule | **1 alert, 0:12–0:22, P = 1.00** | 0 | 6 episodes (2 overlap B) | 7 (1 A, 1 B, 5 outside) |
| Window separation AUC (A+B vs rest, unverified refs) | **0.72** | n/a | 0.46 | 0.57 |
| Speed (M4 Max) | ≈ 355 ms per window (MPS) incl. HTTP; 40 s wall for 176 s video | 17 s (52 analysed fps) | 8.7 s wall | ≈ 15 s |

Window map, X3D-M (old pipeline; one character per 2 s window; `#` ≥ 0.7, `+` ≥ 0.3):
```
......####+........+...................................................................
```

### 6.3 Diagnostic: is the centre crop why X3D-M misses B? (hypothesis test, NOT a configuration)
Same model, windows, threshold and normalisation; only the spatial view changes. The "centre" row reproduces 6.2
exactly (max difference 0.0).

| View | A windows ≥ 0.7 | B windows ≥ 0.7 | Outside ≥ 0.7 (FP) | AUC | video171 positives |
|---|---|---|---|---|---|
| centre crop (original) | 4/18 | 0/7 | 0/57 | 0.72 | 37/54 |
| left square | 1/18 | 0/7 | 0/57 | 0.59 | 28/54 |
| right square | 11/18 | **2/7** | 3/57 | 0.84 | 24/54 |
| letterbox (whole frame) | 13/18 | 0/7 | 6/57 | 0.76 | 37/54 |

**Interpretation:** what the model is shown matters a great deal. On this camera the confrontations sit at the right
wall, outside the centre crop. Showing more of the frame finds more of A (and some of B with the right crop) **but
also creates false positives**, and changes results on `video171`. There is no free fix here. Choosing a spatial
strategy is a decision for **labelled dev data**, not this video.

## 7. Event pipeline trace (new platform)

| Stage | Check | Result |
|---|---|---|
| Upload / decode | Hash at ingest = source; probe 4,406 frames, 25 fps | OK |
| Frame extraction | Rule path 5 fps (882 frames); MoViNet 5 frames per window | OK |
| Inference → scores | Rule: 0 candidates pass the motion checks (doc 14 replay). MoViNet: 175 scores. | No loss |
| Confidence filtering | Rule: gates are the detector. MoViNet: none (all stored) | No loss |
| Temporal aggregation | Rule: streak/duration never reached. MoViNet: viewer-side only | No loss |
| Event generation | `VideoAnalyzer` drops events whose tracks have < 3 observations, but there were 0 events to drop | No loss |
| Database | `analysis.persist` writes every event; experimental predictions batch-committed (176 rows) | OK |
| API | `/cases/{id}/events`: no type filter; experimental endpoints return all predictions | OK |
| Frontend | Events tab defaults to "pending", which new events are; MoViNet panel shows all windows | OK |
| Timestamps | Media time matches the original (doc 14 §6: 11/12 tracks, clips frame-accurate) | OK |

**No predictions are dropped anywhere.** The pipeline faithfully reports detectors that do not detect these fights.

## 8. Recommended correction (smallest reliable)

**Restore X3D-M exactly as it worked, inside the existing experimental framework. Do not change it yet.**

1. **Vendor the asset:** `models/x3d_m/x3d_m_best.pt` (git-ignored), with a manifest pinning the SHA-256 `5b8e4f95…`.
   Copy `predict.py`'s model definition and preprocessing verbatim, attributed. **Licence check first**: the local
   card names no licence.
2. **Isolated runtime:** a dedicated worker (`PIP_WORKER_JOB_TYPES=x3d_analyse`) in its own environment pinned to the
   versions that produced the recorded results (torch 2.14.1, pytorchvideo 0.1.5, **OpenCV 5.0.0**, numpy 2.5.4).
   This is what the hotel demo did, and §4 shows the decoder version changes scores. MPS/CUDA if available, else CPU.
3. **Same contract as MoViNet:** admin-gated (`experimental_x3d`), off by default, `experimental_runs` /
   `experimental_predictions` with `detector="x3d_m"`, never events. Show it in the same experimental panel, with a
   detector selector.
4. **Original behaviour as the default config:** sampling 0.125 s, 32 frames, window 4 s, stride 2 s, centre crop,
   review threshold 0.7, viewer grouping with a 20 s merge. Make it configurable and record it per run, like MoViNet.
   The spatial-view choice (§6.3) stays **at centre** until dev data justifies a change.
5. **Comparison:** add X3D-M to `evaluation/altercation_compare.py` as a fourth system.

This needs **no** change to case management, evidence handling, access control, YOLOv8, ByteTrack, ResNet50, RAG or
the standard worker. MoViNet stays isolated and off by default. On this evidence it has no justified role beyond
comparison.

**Not recommended:** lowering the rule-based thresholds, switching X3D-M to letterbox or right-crop, or tuning
anything on Pune. All of these would be fitting to one unverified video.

## 9. Regression tests required (before the fix can be called restored)

| Test | Pass criterion |
|---|---|
| Weights hash | Refuses any file other than `5b8e4f95…` |
| Model contract | Input (1,3,32,224,224); output 2 logits; labels `[non-violent, violent]`; index 1 = violent |
| Preprocessing parity | For fixed frames, the platform tensor equals `predict.preprocess(to_model_frame(...))` from the hotel commit (max diff 0) |
| Sampling parity | Window start/end times and chosen frame indices equal the `FightMonitor.push` sequence for a 25 fps and a 30 fps file |
| **Score parity, `video171`** | Per-window P within 0.05 of `fight_eval/video171_scan.json`; 37–38 of 54 windows ≥ 0.7; one alert under 20 s merge |
| **Score parity, Pune (dev)** | One alert covering 12–22 s; no window ≥ 0.7 outside A (regression anchor only, not an accuracy claim) |
| Decoder pin | The worker reports OpenCV 5.0.0 (or a documented re-baseline after the parity tests above) |
| Isolation | The standard worker never claims `x3d_analyse`; events, tracks and evidence unchanged; admin gate; failure recorded |
| Existing suite | All 76 current tests still pass |

## 10. Supporting artefacts (session scratch area, not committed: they derive from footage of identifiable people)

`/private/tmp/claude-502/-Users-summie-Downloads-cctv-nlp-main/e7aeae09-9784-49b6-817c-78a792296d65/scratchpad/`
- `x3d_repro/`: the extracted hotel files, `video171_repro.json`, `pune_x3d.json`, `crop_diagnostic.py`, `pune_views.json`, `v171_views.json`
- `pune/movinet/`: MoViNet window scores (`hotel_cfg.json`, `upstream_step15.json`, `train_matched.json`), the parity scripts and outputs
- `pune/diag/`: rule-based gate diagnostic (doc 14)
