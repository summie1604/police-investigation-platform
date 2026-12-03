# 15: MoViNet fight-detection investigation

| | |
|---|---|
| Date | 2026-11-29 |
| Question | Was MoViNet fight detection lost in the rebuild, is it present but wrongly integrated, or does the model itself need evaluation? |
| Short answer | **Not lost in the rebuild. It was never in `cctv_nlp-main`, and nothing was ever integrated wrongly.** MoViNet exists in two other local projects and was recovered and run. On the Pune footage, under three input configurations, **its scores barely separate the two confrontations from the rest of the video** (AUC 0.46–0.57 against unverified reference intervals). Before it is relied on, the model itself needs evaluation on labelled CCTV footage. |
| Code changes | **None.** Investigation only. The stable pipeline is untouched. |
| Pune video | Exploratory/dev data only. Hash unchanged after every run (`5d1dfd05…1579`). No parameter was chosen using it. |

---

## 1. Where MoViNet actually is

| Location | What it contains | MoViNet? |
|---|---|---|
| `~/Downloads/cctv_nlp-main` | YOLOv8m, BoxMOT, OpenCLIP, RAG. Requirements have no TensorFlow/TFLite. Only model file: `yolov8m.pt` | **No.** A full-text search for movinet, tflite, tensorflow, keras, fight, violence and altercation returns nothing. |
| `~/Downloads/NewVis.AI-main` | YOLO + ByteTrack + heuristic events (`anomaly_detector.py`) | **No** |
| `~/Downloads/MoViNets-for-Violence-Detection-in-Live-Video-Streaming-main` | Upstream research repo (engares): training/inference notebooks, `movinet_inference.py`, `model.tflite`, metrics | **Yes: the original model** |
| `~/Desktop/smart_cctv-hotel-demo` (branches `movinet-violence`, `contact-disambiguation`) | `movinet_violence.py`, `movinet_service.py`, `weights/movinet/model.tflite` + `MANIFEST.json`, `.movinet-venv`, fall/contact post-filters, `MOVINET_INTEGRATION_REPORT.md` | **Yes: the hotel demo's integration** |
| `police-investigation-platform` (this repo) | No MoViNet code, weights, runtime or event type | **No** |

**Why it was not carried over.** The build brief told us to reuse the AI from `cctv_nlp-main` (and
NewVis), listing "Altercation" as an existing capability, and to "not copy the hotel application
wholesale". The only altercation implementation in those two repositories was NewVis's rule-based
`anomaly_detector.py`, which was ported as `ai_engine/events/altercation.py`. MoViNet lived only in the
hotel demo and the standalone upstream repo.

The Phase 0 audit (`00-technical-audit.md`) covered `cctv_nlp-main` and NewVis. It **did not examine**
the MoViNet folder visible in `~/Downloads` or the hotel demo, so it never flagged that a trained fight
model existed locally. That is a gap in the audit and is recorded here.

---

## 2. The original model: details, weights and dependencies

| Item | Finding | Source |
|---|---|---|
| Architecture | MoViNet (Kondratyuk et al., 2021), **streaming / causal** variant: `causal=True`, `conv_type='2plus1d'`, `se_type='2plus3d'`, hard-swish, external states | `movinet_inference.py` `build_streaming_model` |
| Variant in `model.tflite` | **A0 or A1** (input 172×172; upstream spec gives 172 px for A0/A1, 224 for A2, 256 for A3, 290 for A4, 320 for A5). The exact row is not recorded; the README calls it "the best model trained". | TFLite input shape; `model_specs` table |
| README "85 % accuracy" | Refers to **A3 at 256 px**, which is **not** the model in `model.tflite`. Upstream test accuracy for A0/A1 rows is **0.76–0.80** (Fight F1 0.75–0.80). | `model_performance_metrics.csv` (35 rows) |
| Weights | `model.tflite`, 39,526,892 bytes, SHA-256 `d9a2224fef3f81ec648e63f3c2fc8ef40f6358c68b38236347b1f46140437ecd`. **Identical** in the upstream folder and in the hotel demo `weights/movinet/`. | `shasum` |
| Full TensorFlow checkpoints | Not present locally (upstream: about 1.8 GB on Hugging Face, `engares/MoViNet4Violence-Detection`). **Not downloaded**, per instruction. Only the TFLite export is available. | README |
| Framework | Training: TensorFlow 2.15, Keras 2.15, tf-models-official 2.15. Inference: TFLite. The hotel demo uses **ai-edge-litert 2.3.0** (Python 3.12, numpy 2.5.4, OpenCV 5.0) in an isolated `.movinet-venv`. | `requeriments*.txt`; venv check |
| Input | `image [1,1,172,172,3]` float32 RGB in [0,1], **resized with padding** (letterbox, `tf.image.resize_with_pad`); plus **124 recurrent state tensors**, zero at clip start, fed back each frame | TFLite signature; notebook |
| Output | `logits [1,2]` → softmax. **Index 0 = Fight, 1 = No_Fight.** The file carries no labels; the order comes from upstream `CLASSES = ['Fight','No_Fight']`. The hotel demo checked it on labelled footage. | upstream code; hotel report |
| Training data | **RWF-2000** (surveillance-style fight / non-fight clips, 5 s, 30 fps); the notebook also references an "ActsOfAgression" set | training notebook |
| Training frames | `FrameGenerator(n_frames = num_frames, resolution)` → `frames_from_video_file(..., frame_step=15)`, so **5 frames for A0/A1, 15 source frames apart (0.5 s at 30 fps), about 2 s of action**, random start during training | training notebook |
| Licence | **No LICENSE file** upstream. MoViNet code is Apache-2.0 (tf-models-official), but the trained weights' terms are unknown. RWF-2000 is research-use. **Needs legal review before deployment.** | upstream folder; hotel manifest |

### 2.1 The original inference pipelines

**Upstream** (`movinet_inference.py` / TFLite notebook):
1. Choose **one** clip per video: 12 frames, `frame_step=15`, starting at a **random** frame.
2. Letterbox to 224, save as a **GIF** next to the input video (palette quantisation), reload it, resize
   to 172 (TFLite), divide by 255.
3. Feed the frames one at a time through the streaming model; take the softmax of the **last** frame.
4. Print the top-k labels. There is **no threshold, no sliding window, no smoothing and no event output.**

Defects:
- `movinet_inference.py` cannot run as published: `RESOLUTION`/`FRAMES` are undefined when the module
  loads, `args.fps` is never declared, and the arguments are passed in the wrong order.
- Inference uses 12 frames, but A0/A1 were trained on 5.
- The GIF step quantises colours and **writes a file beside the input video**. That is unacceptable next
  to evidence.

**Hotel demo** (`movinet_violence.py`, 27 Oct 2026), the only working end-to-end use:
- **Independent sliding windows:** 12 frames at 5 fps (2.4 s), stride 1 s, states reset to zero per
  window, letterbox to 172 in OpenCV (no GIF), and the score taken from the last frame.
- **Threshold P(Fight) ≥ 0.9.** A new alert needs **2 positive windows out of the last 3**; any further
  positive window extends an open alert; alerts merge across a 20 s gap.
- **Post-filters:** `fall_suppression.py` relabels to POSSIBLE_FALL using tracks, and
  `contact_disambiguation.py` relabels to POSSIBLE_CONTACT using track motion. Both were tuned on one
  street clip and synthetic tracks, as the hotel report itself states.
- **The hotel report's own findings:** low specificity on its cameras. A calm lecture hall had median
  P(Fight) 0.54, with 104 of 180 windows ≥ 0.5. Falls score 0.955–0.998, a hand on a shoulder 0.955, and
  an all-black window 0.678. "No single threshold separated the demo footage."

---

## 3. Integration audit of the new platform

| Check | Result |
|---|---|
| MoViNet code in `backend/`, `frontend/`, `deploy/`, `docs/` | **Absent** (no match for movinet, tflite, litert, tensorflow or keras) |
| Weights copied | **No** |
| Runtime installed (`tensorflow`, `tflite_runtime`, `ai_edge_litert`) | **No** (none importable in `backend/.venv`) |
| Model loaded at worker start | **No.** `worker/handlers.models()` loads only `YOLODetector` and `AppearanceEmbedder`. |
| Inference during evidence processing | **No.** `VideoAnalyzer.analyze`: sample → YOLO → ByteTrack → per-track heuristics (running, fall, loitering, lines) and per-frame `AltercationAnalyzer` → embeddings |
| Predictions stored | N/A. The `events` table would accept them (`event_type` String(40), `detection_method`, `certainty`, `measurements` JSON). |
| Frontend displays them | N/A. Type lists are hard-coded to running, fall, altercation, loitering, line_crossing and occupancy. |
| Did the rule-based detector *replace* MoViNet? | **No.** It was ported from NewVis because it was the only altercation implementation in the source repos. |
| Silently ignored integration failures | **None for MoViNet**, since nothing tries to load it. Worker exceptions fail the job visibly (`handlers.py:81`), and the existing analysers do not swallow errors. |

Path from ingestion to event today:
```
upload → ingest_upload (hash, store 0440, custody) → probe → Recording
  → POST /recordings/{id}/analyse → Job(analyse_recording) → worker → VideoAnalyzer
     → FrameSampler 5 fps → YOLOv8 → ByteTrack → AltercationAnalyzer (pairwise centroid heuristic)
     → events (detection_method="heuristic", certainty="suspected") → DB → Events/Timeline UI
```
MoViNet has no place in this path. **The gap is "never integrated", not "disconnected".**

---

## 4. Exactly why fight detection does not work

1. **The platform has no learned fight model.** Its only altercation detector is the NewVis heuristic.
   Doc 14 shows that heuristic structurally misses these fights: relative centroid motion peaked around
   1.0 body-heights/s against the required 1.8, it insists that both people move, and tracking fragments
   in scuffles.
2. **MoViNet exists locally but was never part of the source repos we were told to use**, and the
   audit did not look beyond them (§1).
3. **Recovering MoViNet would not, on this evidence, fix the Pune result** (§5). Its scores are high
   almost everywhere in this footage, inside and outside the confrontations.

---

## 5. Pune video: exploratory comparison (no tuning)

The model was run **read-only**, outside the platform, with the hotel demo's unmodified wrapper and the
identical `model.tflite`. The reference intervals (A ≈ 13–46 s, B ≈ 97–108 s, C ≈ 152–160 s ambiguous)
come from doc 14's **unverified** visual review. **These are not formal metrics.**

| Configuration | Basis | Windows | Median P(Fight): A / B / rest | Windows ≥ 0.5: A / B / rest | Windows ≥ 0.9: A / B / rest | Separability AUC (A+B vs rest) | Time |
|---|---|---|---|---|---|---|---|
| 12 frames @ 5 fps, 2.4 s, stride 1 s | Hotel demo default | 174 | 0.79 / 0.81 / 0.78 | 32/35 · 13/13 · 95/116 | 6 · 3 · 20 | **0.57** | 14.9 s |
| 12 frames, every 15th frame, 7.2 s, stride 1 s | Upstream inference spacing | 170 | 0.87 / 0.89 / 0.84 | 40/40 · 18/18 · 93/97 | 10 · 6 · 33 | **0.57** | 13.7 s |
| 5 frames @ 2 fps, 2.5 s, stride 1 s | Matches A0/A1 **training** sampling | 174 | 0.80 / 0.86 / 0.82 | 35/35 · 13/13 · 103/116 | 1 · 5 · 29 | **0.46** | 7.7 s |

Hotel-demo alert logic (≥ 0.9, 2-of-3) applied to the first configuration gives **7 episodes**:

| Episode (media s) | Peak | Relation to reference |
|---|---|---|
| 32.0–36.4 | 0.940 | inside A |
| 69.0–72.4 | 0.947 | outside (argument between the fights) |
| 84.0–88.4 | 0.978 | outside |
| **101.0–104.4** | **0.992** (highest in the video) | inside B; coincides with the reach or strike seen at 101–104 s |
| 115.0–119.4 | 0.909 | outside |
| 138.0–141.4 | 0.905 | outside |
| 167.0–173.4 | 0.945 | outside |

Window map, configuration 1 (one character per 1 s window; `#` ≥ 0.9, `+` ≥ 0.5, `.` < 0.5):
```
   0s |++++....++++++++++#+++#+++++...+###++++++++++#+..+++++++++++|
  60s |+#+++++++##+++#++...+.++###++++++++#+++++##++++++++...+###++|
 120s |+...++#++...++++++##++++#+++..++++++++#+++#++++#####++|
```

**Reading:**
- **Does MoViNet recognise either confrontation?** It produces a confirmed episode inside A and one
  inside B, and B's peak is the highest score in the video. But it gives similar or higher scores across
  the rest of the footage: 95 of 116 windows (82%) outside the fights are ≥ 0.5, and 5 of the 7 confirmed
  episodes are outside them. **It does not distinguish the confrontations from the surrounding crowd
  activity in this scene.**
- Matching the training sampling (5 frames, 0.5 s apart) does **not** improve separation. The problem
  is not frame count or spacing alone; it is most likely **domain shift**: an overhead, wide, crowded
  restaurant front with constant movement, compared with RWF-2000.
- Contrast with the rule-based heuristic: 0 altercation events (no false positives, both misses).
  MoViNet at the hotel setting gives both "hits" plus about 5 false episodes. **Neither is usable as-is
  on this camera.**
- Runtime: ai-edge-litert on CPU (XNNPACK), Apple M4 Max. About 2,100 frame-steps in 14.9 s including
  decode, roughly **11–23× real time** depending on configuration. No errors and no skipped windows.
  Damaged frames (doc 14 §1.2) are fed as-is.
- Runtime sanity: on the 4 unlabelled RWF-2000 test clips bundled upstream, scores range 0.12–0.95, so
  the model responds to content. The bundled `example_videos` are 1–2.2 s long (shorter than one window)
  and unlabelled per frame, so they cannot be used as a check.

Raw outputs (windows, scores, timings) are in the session scratch area, not committed, because they
derive from footage of identifiable people:
`/private/tmp/claude-502/-Users-summie-Downloads-cctv-nlp-main/e7aeae09-9784-49b6-817c-78a792296d65/scratchpad/pune/movinet/`.

### 5.1 Integration-problem checklist (from the task)

| Concern | Finding |
|---|---|
| Enough consecutive frames? | Platform: none (no MoViNet). Hotel: 12 frames at 5 fps. Training: 5 frames at about 2 fps. All three were tried; none separates. |
| Preprocessing matches? | Hotel letterbox, RGB and /255 match training `resize_with_pad` + `convert_image_dtype`. The upstream inference GIF round-trip does **not** match training. |
| Complete temporal windows? | Yes in the hotel wrapper (states reset per window, last-frame score). |
| Class mapping | Index 0 = Fight, consistent across upstream code, hotel code and the hotel's labelled check. |
| Thresholds too restrictive? | The opposite: at 0.5 almost everything is "Fight"; at 0.9 there are still 5 extra episodes. The threshold was **not** tuned here. |
| Invoked for every video? | Not in the platform. In this exploratory run, every window was scored. |
| Positives dropped by tracking or dedup? | Not applicable to MoViNet in the platform. In the hotel demo, post-filters relabel, but never delete. |
| Saved but not displayed? | No; nothing is generated. |
| Skipped for performance? | No; 11–23× real time on CPU. |

---

## 6. Recommended architecture

MoViNet is a clip classifier. It **does not need** YOLO or ByteTrack to run, and making it depend on
them would reintroduce the failure modes seen in doc 14 (fragmented tracks, merged boxes). Recommended:

```
Evidence video ─┬─► Frame sampler (5 fps) ─► YOLOv8 ─► ByteTrack ─► per-track features ─┐
                │                                                                        │ supporting evidence
                └─► Clip sampler (training-matched: N frames, spacing, letterbox 172) ──┐ │ (people present, who is
                                                                                       ▼ ▼ near whom, track ids)
                                       MoViNet scorer (independent windows, raw P(Fight) stored)
                                                        │
                                       Window aggregation (configurable k-of-n, merge gap)
                                                        │
                                       "suspected altercation" event
                                       detection_method = "model:movinet-a0a1-tflite"
                                       certainty = "suspected", raw window scores in measurements,
                                       supporting tracks attached when available (never required)
                                                        │
                                       Investigator review (existing workflow)
```

Responsibilities stay separate:
- **YOLOv8:** detection.
- **ByteTrack:** tracking.
- **ResNet50:** appearance similarity.
- **MoViNet:** clip-level action score.
- **Rule-based altercation:** kept, labelled `heuristic`, for comparison and fallback.

MoViNet scores frame regions, not pairs, so the design never requires "two people moving
simultaneously".

Whether it actually handles one-sided assaults, groups, grappling, short events, occlusion, camera
motion or poor quality is **unknown until measured**. Nothing in this investigation shows that it does.
The Pune result suggests crowded scenes are a weak point.

Optional, later: restrict the clip to the region around a dense person cluster (crop from YOLO boxes)
to reduce background motion. This is a hypothesis to test on dev data. The hotel demo's
fall and contact relabelling layers should **not** be copied: they were tuned on one clip.

---

## 7. Implementation plan (for when it is approved)

The order is chosen so that nothing reaches the stable pipeline untested:

1. **Licence check** of the upstream weights (no LICENSE file) and of RWF-2000's terms. **Blocking.**
2. **Vendor the asset**: copy `model.tflite` into `models/movinet/` (git-ignored, like the YOLO weights)
   with a manifest (hash, source, signature, class order). Verify the hash on load.
3. **Optional dependency** `ai-edge-litert` (`requirements-movinet.txt`), installed into the worker image
   only when enabled. If the runtime is missing → `ModelUnavailable` → the job records "MoViNet
   unavailable" in `analysis_stats`. It is never silently skipped.
4. **`ai_engine/action/movinet.py`**: settings (frames, spacing, stride, threshold, k-of-n), letterbox
   preprocessing, per-window independent inference, raw scores. Read-only on evidence; no files written
   beside it.
5. **Analyzer hook**: a second pass over the same file when `"altercation_model"` is in
   `AnalysisParams.events` (**off by default**). Store every window score in a new `action_windows`
   table (Alembic 0004) so thresholds can be re-evaluated without re-running. Create events of type
   `altercation` with `detection_method="model"`, `certainty="suspected"`, and model id, hash, window
   and threshold in `measurements`. Attach overlapping track ids as supporting context only.
6. **UI**: show "model-based (MoViNet)" vs "rule-based" on events, add a score strip under the player,
   and add the event option to the analysis form, labelled experimental.
7. **Tests**: preprocessing shape/range/letterbox, class order, state reset, window timing, missing
   model/runtime, hash mismatch refusal, event persistence and labelling, end-to-end on a short fixture.
   Keep all existing tests.
8. **Evaluation (doc 07)**, before turning it on for anyone: compare the rule heuristic, MoViNet alone,
   and MoViNet + supporting tracks on **independently labelled** footage. Choose threshold and k-of-n on
   **dev**, freeze, then run **test** once.

---

## 8. Hardware and performance

| | Measured (exploratory) | Expectation |
|---|---|---|
| Model size | 38 MB TFLite | — |
| CPU only (M4 Max, XNNPACK) | 12-frame/5 fps config: 174 windows in 14.9 s (≈ 86 ms/window, ≈ 12× real time); 5-frame config: 7.7 s | Comparable order on a modern x86 server; **unmeasured** |
| GPU | Not used (TFLite CPU delegate) | A GPU is not needed for offline review. Many simultaneous live cameras would need measurement. |
| Memory | Not measured in this investigation | To measure during implementation |
| Live use | 1 s stride means at least 2.4–7.2 s latency before a window completes, plus k-of-n confirmation | Latency must be reported in evaluation |

---

## 9. Testing and evaluation strategy

- **Datasets:** independently labelled CCTV from the department's cameras, with fight / non-fight
  intervals, including crowded non-violent scenes (restaurants, queues), falls, sport, embraces and
  damaged-frame footage. Split by camera and date (doc 07). Pune = dev only.
- **Systems compared:**
  1. Rule-based heuristic.
  2. MoViNet alone (training-matched sampling).
  3. MoViNet + track context.
- **Metrics:** event-level precision, recall and F1 with Wilson CIs (tIoU ≥ 0.1 or start within 2 s);
  FP and FN counts; **false alarms per camera-hour**; detection latency (event start minus annotated
  start); processing FPS; CPU/GPU/RAM; per-camera breakdown; plus window-level ROC/AUC from the stored
  scores. These are already supported by `evaluation/metrics.py`; window AUC is a small addition.
- **Acceptance:** agreed with the department before testing. For example, recall and false alarms per
  camera-hour targets on the held-out camera.

---

## 10. Conclusions

| Question | Answer |
|---|---|
| Did we lose MoViNet in the rebuild? | **No.** `cctv_nlp-main` never contained it. It is in the hotel demo and the upstream repo, which the rebuild was not based on, and the Phase 0 audit did not look there. |
| Is it present but wrongly integrated? | **No.** It is absent: no code, weights or runtime in the platform. There is no silent failure. |
| Are the weights recoverable? | **Yes.** `model.tflite` (SHA-256 `d9a2224f…437ecd`) is present locally in two identical copies, and the hotel demo has a working TFLite runtime. The full TensorFlow checkpoints are not local. |
| Does the original model detect the Pune fights? | **Not distinguishably.** It scores both confrontations high, but also most of the rest of the video. AUC 0.46–0.57 against unverified references across three input configurations. Exploratory only. |
| Does the model need evaluation first? | **Yes.** It should be integrated only as an experimental, off-by-default, clearly labelled model-based detector, after the licence check, and evaluated on labelled department footage before anyone relies on it. |
