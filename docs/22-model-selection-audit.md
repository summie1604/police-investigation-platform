# 22 · Model selection audit and detector changes

> **Update 2026-12-01:** the local vision model (Gemma) is now used **only** for second-stage firearm verification (docs/23 §0). Gemma descriptions on detector episodes are switched off; the "KEEP as an optional review aid" verdict below is superseded. The text below is kept as the record of what was built and measured at the time.

Status: 2026-11-30. Part 1 changes implemented and validated. The Part 2 audit is research only: **no model was replaced or downloaded**. Nothing committed.

How to read the evidence. Every number below is tagged with where it comes from:
- **[P]** published by the model's own authors or vendor;
- **[I]** reported by an independent paper or benchmark;
- **[O]** measured by us on this platform.

Numbers from different papers use different data splits and are **not directly comparable**. None of the [P] or [I] numbers were measured on police CCTV. Where nobody has measured something, the report says so.

**Deployment target.** Windows, CPU only, about 8 cores; several cameras and users at once. Our CPU timings [O] are from the M4 Max development machine limited to 8 threads. An 8-core x86 production server will usually be slower, so treat them as **best case** and re-measure on the real hardware before sizing.

---

## Part 1 · Changes made

### 1.1 Firearm display threshold (0.77)

- **How the score works.**
  - The PAWS detector outputs a confidence from **0 to 1**, not a percentage, for each object in each sampled frame.
  - A frame counts as a hit at **0.40 or more** (the per-frame cut-off, unchanged).
  - An episode needs at least 3 hits within 4 s, and its score is its **highest** frame confidence, stored to 4 decimals (`detector_detections.score`).
- **What changed.** A configurable **display threshold**, default **0.77**, set as `experimental_weapon.min_score` on the admin page. It must be a number from 0.40 to 1.0; `77` is rejected so a percentage can't be entered by mistake.
- **Where it applies.** It is applied in one place, `detectors.overview()`, which everything reads through: the detector tab, Investigation results, the case assistant and the case report.
- **What happens to episodes below it:**
  - They are **stored unchanged for audit**.
  - They are not shown, not counted as results, not described by the local vision model (this saves Gemma time), and never cited by the assistant.
  - The detector tab and Investigation results state how many were hidden.
  - An episode an investigator has already reviewed is never hidden, so no human decision disappears.
- **Effect on firearm detections.** Raising or lowering the threshold takes effect immediately on stored results; no re-run is needed. Nothing is ever presented as a confirmed detection: only an investigator's review confirms.
- **Effect on dev footage [O]:** 31 firearm episodes before, 23 shown after; 8 hidden, 6 of them on the Mock Attack gun clip.
- **Effect on recall [O]:** on the held-out Mock Attack cameras, frame-level recall falls from **54.6% to 9.5%** while false alarms fall from 7.9% to 0.3% (3.2a). The threshold buys precision at a large cost in missed guns.
- **Display rounding.** Scores display to 2 decimals, so a stored 0.7679 shows as "0.77" although it is below the threshold. It is visible only because it was reviewed.

### 1.2 Car-theft (vehicle break-in) detector removed

The only car-theft capability was the experimental rule-based "Vehicle break-in" detector (`vehicle_interaction`), so removing car theft meant removing it entirely (user decision, 2026-11-30).

- **Removed:**
  - the rules module and its tests;
  - its job type and worker registration;
  - the `experimental_vehicle` setting (migration **0008** deletes the row and cancels any queued or running work);
  - the Compose `worker-vehicle` service;
  - its UI (decisions, wording, outline colour, admin card);
  - its assistant vocabulary;
  - its Investigation-results row.
- **Kept, deliberately:**
  - normal **vehicle detection and tracking** (YOLO + ByteTrack): untouched, and still shown as "Vehicle detection";
  - past vehicle detections and reviews: 16 rows in dev, kept because the tables are **append-only evidence-handling records** and deleting them would break that guarantee;
  - the `vehicle_interaction` value in the DB CHECK constraints, so those old rows stay valid.

  The application no longer reads any of this data.
- `vehicle_interaction_analyse` stays in the list of job types the standard worker refuses, so a stray old job can never run.
- The platform no longer lists car theft or vehicle break-in as a capability.

---

## Part 2 · Current model inventory

| Capability | Current model / method | Weights and licence | Our evidence [O] | CPU cost [O, 8 threads, M4 Max] |
|---|---|---|---|---|
| Person and vehicle detection | YOLOv8 (COCO); dev uses `yolov8s`, Compose defaults to `yolov8m` | Ultralytics, **AGPL-3.0** | Reference: precision 0.97 / recall 0.89 on 30 frames; recall 0.77 in a crowd (docs/06) | v8s 35 ms/frame, v8m 66 ms/frame (1080p input, 640 inference) |
| Tracking | ByteTrack (`supervision` 0.29.1) | MIT | No identity-switch measurement yet | negligible |
| Appearance / person search | **ResNet50 ImageNet** features (not Re-ID-trained); OSNet evaluated as an option in docs/08 | torchvision BSD; ImageNet terms | Weak by design: a ranking aid only | about 4 GFLOPs per crop |
| Fight detection | X3D-M fine-tune, isolated runtime | Model card: **research and non-commercial use**; RWF-2000 data: no commercial use without approval (docs/18) | Pune: caught fight A, **missed fight B**; 0 false positives outside; window AUC 0.72–0.76 on 2 dev videos (docs/17–18), exploratory only | **278 ms per 4-s window** (one window every 2 s per camera) |
| Running, falls, loitering, line crossing, occupancy | Rules on tracks | own code | Running: **0% precision and recall** in the reference evaluation (n = 6). Falls: no measurement. Loitering fires as defined (6 true-presence events on Pune) | negligible |
| Altercation heuristic | Rule on tracks | own code | Missed both Pune fights; hidden and unused | negligible |
| Firearm (experimental) | PAWS YOLOv8m gun fine-tune on person crops | **AGPL-3.0** (Ultralytics fine-tune); training data undocumented | Held-out Mock Attack: **54.6% recall, 7.9% false-alarm frames** at 0.40; about 125 false alarms per hour on dev footage | **67 ms per person crop**, at 2 fps, so 5 people in view ≈ 0.67 s of CPU per second of video |
| Item handling (experimental theft check) | Rules: stay still ≥ 8 s + upper-body motion | own code | UCF-Crime: **4 of 25 incidents** found (16%), 27.6 false episodes per hour on normal clips | low (one video pass) |
| Visual descriptions | Gemma 4 26B via local Ollama | Gemma terms | Agreed "no firearm" on false alarms in spot checks; recall not measured | 10–20 s per episode (M4 Max GPU); **not feasible on an 8-core CPU** at volume |

---

## Part 3 · Capability by capability

### 3.1 Fight detection: X3D-M → **IMPROVE**, and **RESEARCH** a licence-clean successor

**Is X3D-M still a strong choice?**
- **Efficiency is its strength.** X3D-M is about 6.2 GFLOPs per view and 3.8M parameters, with 76.0% top-1 on Kinetics-400 [P] ([X3D, Feichtenhofer, CVPR 2020](https://arxiv.org/pdf/2004.04730)). On our CPU test it takes 278 ms per window [O], about 14% of 8 threads per camera. That makes it one of the few video models that is realistic for several cameras on CPU.
- **Accuracy is behind transformers on the standard benchmark.** On RWF-2000, CUE-Net's comparison table lists X3D at 84.75% and its own UniFormerV2-based model at **94.0%** [I] ([CUE-Net, CVPRW 2024](https://arxiv.org/pdf/2404.18952)). The RWF-2000 paper's own best was 87.25% [P] ([RWF-2000](https://arxiv.org/pdf/1911.05913)). However:
  - UniFormerV2 and VideoMAE-class models are ViT backbones at **tens to hundreds of GFLOPs per clip**: roughly 10–50× X3D-M.
  - None publishes CPU latency.
  - RWF-2000 is short, mostly close-range clips, not wide CCTV with small people.
- **Our failure mode is not mainly the backbone.** On Pune, X3D-M missed fight B mainly because of the **centre crop** (the fight is off-centre) and **small subjects** (docs/17). A heavier backbone fed the same centre crop would miss it the same way.
- **Licence risk (important).** The X3D-M weights we use are marked for **research and non-commercial use**, and RWF-2000 also restricts commercial use. For a police deployment this needs legal sign-off, or a model trained on licence-clean data.

**Would replacing it improve results?** There is no evidence yet: no candidate has been measured on our footage.

**Recommendation:**
1. **IMPROVE the pipeline** before changing the model:
   - person-centred crops (run X3D-M on crops around clusters of tracked people instead of one centre crop);
   - a 2-of-3 window confirmation;
   - then measure on a labelled CCTV set (docs/07 protocol).
2. **RESEARCH** in parallel: a pose-based (skeleton) fight classifier, which handles small, crowded and off-centre people better per pixel and is cheap on CPU; and one transformer baseline (UniFormerV2-B or VideoMAE-S) **for accuracy reference only**. Both are measured on the same labelled set.
3. Do not replace X3D-M until a candidate beats it on our footage at a CPU cost we can afford.

### 3.2 Firearm detection: PAWS → **IMPROVE** now, **RESEARCH** a replacement

**Our current results [O]:**
- Held-out Mock Attack cameras 5 and 7 at the 0.40 frame cut-off: recall 54.6%, false-alarm frames 7.9%.
- **At 0.77 (frame level, same cameras): see 3.2a.**
- Dev footage: about 125 false-alarm episodes per hour before the display threshold.
- Gemma described the café clip's 3 flags as "nothing visible".

**What the literature says:**
- **Small objects are the core problem.** CCTV handguns average about 40×50 px in 1080p frames [I] ([ACF dataset](https://pmc.ncbi.nlm.nih.gov/articles/PMC9572610/)). Mock Attack's authors call real-time CCTV gun detection an "open problem"; their Faster R-CNN with FPN ran at about 90 ms per frame on a GTX 1080 Ti [P] ([Salazar González et al.](https://core.ac.uk/download/334817787.pdf)).
- **Phones and wallets are the known false alarm.** The SOHAS hard-negative set exists for exactly this. A multi-level temporal confirmation stage (CNN + LSTM) is published specifically to cut handgun false alarms [P] ([MULTICAST](https://arxiv.org/pdf/2104.11653)).
- **There is a dedicated benchmark.** [CCTV-Gun](https://arxiv.org/html/2303.10703v3) benchmarks handgun detectors across CCTV datasets.
- **Published precision figures (90–97%) are mostly per-dataset, often on random splits** where the same camera appears in training and test. They are not comparable to our held-out-camera numbers [I] ([survey](https://www.mdpi.com/2079-9292/14/23/4609)).

**Candidates:**

| Candidate | Architecture | Training data | CCTV relevance | Licence | CPU | Weights |
|---|---|---|---|---|---|---|
| PAWS (current) | YOLOv8m | undocumented | claims CCTV | AGPL-3.0 | 67 ms per crop [O] | yes (pinned) |
| Own fine-tune on documented CCTV data (Mock Attack, ACF, CCTV-Gun sets, plus SOHAS hard negatives) | YOLO11s/m (AGPL) or D-FINE / RT-DETR-S (Apache-2.0) | documented | high | depends on base | YOLO11 ONNX CPU faster than v8 [P, vendor] ([Ultralytics](https://docs.ultralytics.com/compare/yolov8-vs-yolo11)); D-FINE/RT-DETR CPU unmeasured | must train |
| Temporal confirmation stage | small CNN + LSTM on tracked person crops | hard negatives | high | own | small | must train |

**Recommendation:**
- **IMPROVE now:**
  - the 0.77 display threshold (done);
  - local vision review on the episodes that remain;
  - tell investigators the measured recall at the chosen threshold: about 10% of gun frames at 0.77 (3.2a);
  - **reduce CPU cost**: run the gun model only on people whose crops are big enough to show a gun, at most N people per frame. At 67 ms per crop, crop mode is the most expensive model on the platform.
- **RESEARCH:** a fine-tune on documented CCTV data with phone and wallet hard negatives and a temporal confirmation stage, evaluated on held-out cameras. Prefer an Apache-licensed detector (D-FINE or RT-DETR) if its CPU speed is acceptable; that still has to be measured. Mock Attack data is CC BY-NC (research only), so a production model needs licence-clean training data.

#### 3.2a Held-out effect of the 0.77 threshold [O]

Mock Attack cameras 5 and 7: 1,235 frames with a firearm and 3,295 labelled empty. Same crop pipeline; the only change is the frame cut-off. The cameras were held out, and 0.77 was chosen by the user, not tuned on this data.

| Frame cut-off | Firearm frames caught (recall) | Empty frames flagged (false alarms) |
|---|---|---|
| 0.40 (detector cut-off) | **54.6%** | 7.9% |
| 0.77 (new display threshold) | **9.5%** | 0.3% |

**The trade-off is steep.** At 0.77, false alarms fall about 26-fold, but **about 5 in 6 of the gun frames the detector used to catch are no longer caught**.

Episode-level recall will be somewhat higher than 9.5%: an episode needs only its single best frame at 0.77 or more (plus 3 hits at 0.40 or more). But most real guns in this footage never score that high.

This makes the firearm check a **high-precision, low-recall** pointer: rarely wrong, and silent about most guns. Investigators must not read "no firearm episode" as "no gun". The threshold stays configurable; moving it down trades back recall for false alarms. A better model (3.2) is the only way to get both.

### 3.3 Shoplifting: item handling → **RESEARCH** (keep off; do not advertise as theft detection)

**Can the current approach tell these activities apart?** No. It measures only "stood still ≥ 8 s while the upper body moved".

| Activity | Visible signal needed | Current rules see it? |
|---|---|---|
| Ordinary handling (browsing) | hands at shelf | yes, but cannot separate it from the others |
| Picking up merchandise | hand-object contact, object leaves shelf | **no**: no object or hand model |
| Examining merchandise | object held near torso or face | **no** |
| Concealing merchandise | object moves into a bag, pocket or clothing and is no longer visible | **no**: the decisive cue |
| Leaving without paying | path from shelf to exit avoiding the till zone | **no**: no zones |
| Suspected shoplifting | concealment, then an exit that bypasses payment | **no** |

That is why it found 4 of 25 UCF incidents and fires on ordinary standing [O].

**What exists:**
- **Pose-based anomaly detection.**
  - [PoseLift](https://github.com/TeCSAR-UNCC/PoseLift) is a real-store shoplifting pose dataset (WACV 2025 workshop; 153 instances, 43 shoplifting) [P] ([paper](https://arxiv.org/pdf/2501.06591)).
  - The best published detector on it, [Shopformer](https://arxiv.org/pdf/2504.19970), reaches **69.15% AUC-ROC** [P]. That is useful research, but far from reliable alerting.
  - A 2026 follow-up adds a larger training set and periodic adaptation [P] ([arXiv 2603.04723](https://arxiv.org/pdf/2603.04723)).
  - Related store dataset: [RetailS](https://github.com/TeCSAR-UNCC/RetailS).
- **Fine-grained shelf actions.** [MERL Shopping](https://merl.com/research/downloads/MERL_Shopping_Dataset) labels reach to shelf, retract, hand in shelf, inspect product and inspect shelf. It uses overhead cameras, about 100 two-minute videos, and is **non-commercial research only** [P]. It is the closest public data for "picking up vs examining", not for concealment.
- **Weakly supervised and vision-language video anomaly detection on UCF-Crime** (all 13 crime types, frame AUC, GPU-class models):
  - [VadCLIP](https://arxiv.org/abs/2308.11681): 88.02% AUC [P];
  - Holmes-VAD: about 84.6–85.9 [I];
  - training-free [LAVAD](https://openaccess.thecvf.com/content/CVPR2024/papers/Zanella_Harnessing_Large_Language_Models_for_Training-free_Video_Anomaly_Detection_CVPR_2024_paper.pdf): 80.28 [I, from [VERA](https://arxiv.org/pdf/2412.01095)].

  These say "something abnormal happens in this stretch", not "this person concealed an item". None reports shoplifting-only accuracy, and none is CPU-practical at our scale.
- **No public model detects concealment reliably on ordinary CCTV.** Concealment is often hidden by the body itself, and at typical store-camera resolution the item is a few pixels.

**Recommended direction: a multi-stage pipeline, not a single classifier.** Detection stays evidence-led and each stage explains itself:
1. **Site configuration:** shelf, till and exit zones per camera (no model).
2. **Tracking (existing) + pose** with [RTMPose](https://arxiv.org/pdf/2303.07399): 75.8 COCO AP at 90+ FPS on an i7 CPU for the m size [P]; ONNX runtime; licence of code and weights to be confirmed.
3. **Hand-object interaction:** wrist keypoints entering a shelf zone, an object detector for the held item where it is large enough.
4. **Temporal state machine:** pick up → (examine) → hand to bag, pocket or torso with the item no longer visible → leaves through the exit without a till-zone visit. Each step is a cue with its evidence status, as today.
5. **Local vision-model review** of the short clip for the investigator. Not an automatic verdict.
6. Optionally, later: a learned pose model (Shopformer-style) as one extra cue, trained and calibrated **on site footage**.

**What would make it viable:** labelled footage from the stores where it will run; at least a few hundred normal and a few dozen theft events. Without that, the honest answer is that it cannot be validated. Until then: keep it **off by default, labelled "item handling", never "theft"**. If no site data can be obtained, **REMOVE** it rather than ship an alarm with about 28 false episodes per hour.

### 3.4 Person detection: YOLOv8 → **KEEP**; **IMPROVE** by measuring before any swap

- **Working and measured:** precision 0.97 / recall 0.89 on our reference frames [O]; weaker in crowds (0.77 recall).
- **YOLO11** reports higher COCO mAP at every size (for example 11l 53.4 vs v8l 52.9) and faster ONNX CPU inference (nano 56.1 vs 80.4 ms) [P, vendor] ([Ultralytics](https://docs.ultralytics.com/compare/yolov8-vs-yolo11)). It is the same AGPL licence and a near drop-in change, but vendor numbers need confirming on our footage.
- **D-FINE** (54.0 AP for L) [P] ([paper](https://arxiv.org/pdf/2410.13842)) and **RT-DETR** are **Apache-2.0**, which matters if AGPL-3.0's network clause is a problem for the deployment. Their CPU latency is unpublished and unmeasured.
- **Recommendation:**
  - keep YOLOv8;
  - benchmark YOLO11s and D-FINE-S on our labelled frames and on the target CPU;
  - switch only for a clear recall gain in crowds, or for licence reasons;
  - get a licence decision on AGPL-3.0 for a police deployment either way.

### 3.5 Tracking: ByteTrack → **IMPROVE** (evaluate BoT-SORT / OC-SORT)

- **Published comparisons:**
  - On MOT20 with shared detections, OC-SORT reports HOTA 62.1 / IDF1 75.9 vs ByteTrack 61.3 / 75.2, with the largest gains under occlusion [P] ([OC-SORT](https://arxiv.org/pdf/2203.14360)).
  - BoT-SORT-ReID reports MOT17 HOTA 65.0 / IDF1 80.2 [P] ([BoT-SORT](https://arxiv.org/pdf/2206.14651)).
  - A 2025 survey's weighted average puts ByteTrack at HOTA 60.0, BoT-SORT 62.4 and OC-SORT 63.9 [I] ([survey](https://arxiv.org/pdf/2506.13457)).
- These are small gains on pedestrian benchmarks.
- **Recommendation:** measure identity switches on our footage. OC-SORT (motion-only, cheap) is the first candidate for occlusion. BoT-SORT's Re-ID variant costs an appearance model per box.

### 3.6 Re-identification (person search) → **REPLACE** the ImageNet features with a Re-ID-trained model

- The running system uses **ResNet50 ImageNet** features, which were never trained for re-identification.
- **OSNet** is lightweight and Re-ID-trained: Market-1501 rank-1 94.8 / mAP 84.9 [P] ([OSNet](https://arxiv.org/pdf/1905.00953)). Its code is in [deep-person-reid](https://github.com/KaiyangZhou/deep-person-reid).
- docs/08 already has the evaluation plan. Its accuracy across cameras on our footage is unmeasured.
- **Licence:** confirm the licence of Market-1501 / MSMT17-trained weights.
- **Recommendation:** run the docs/08 evaluation, and replace if it beats ResNet50 on our split.

### 3.7 Running, falls, loitering → **hybrid**

- **Loitering: KEEP.** A dwell rule is the right tool: "in view longer than N s" is a definition, not a recognition problem. **IMPROVE** with per-camera zones so it fires only where dwelling matters.
- **Running: IMPROVE or REMOVE.** It measured **0% precision and recall** (n = 6) [O]. Speed from box centres is distorted by perspective and track jitter. Normalising speed by person height and requiring leg motion from pose may fix it. If it still fails the docs/07 bar (precision ≥ 0.5, ≤ 2 false positives per camera-hour), disable it by default.
- **Falls: IMPROVE → hybrid.**
  - The box-shape rule confuses sitting, bending and partial occlusion.
  - Skeleton models report about 99% on Le2i / UR Fall [P] ([pose + ST-GCN](https://link.springer.com/doi/10.1007/s11554-023-01377-6)). But those are scripted single-room datasets, and papers note failures on new viewpoints and occlusion, plus a "simulation-reality gap" [P] ([arXiv 2511.14620](https://arxiv.org/pdf/2511.14620v1)).
  - So: pose keypoints (RTMPose, CPU-feasible) + a rule on torso angle and time on the ground. Try a learned model only if labelled CCTV falls are available.
- **Altercation heuristic: REMOVE.** It is already unused, and it missed both Pune fights.

---

## Part 4 · CPU feasibility (per camera, 8 threads) [O, M4 Max best case]

| Stage | Work per second of video | CPU time per second of video |
|---|---|---|
| YOLOv8s at 5 fps | 5 frames × 35 ms | ≈ 0.18 s |
| YOLOv8m at 5 fps | 5 × 66 ms | ≈ 0.33 s |
| X3D-M (window every 2 s) | 0.5 × 278 ms | ≈ 0.14 s |
| Firearm crops at 2 fps, 5 people | 10 × 67 ms | ≈ 0.67 s |
| Firearm crops at 2 fps, 1 person | 2 × 67 ms | ≈ 0.13 s |
| Gemma descriptions | 10–20 s per episode on the M4 GPU | not CPU-feasible at volume |

**Reading.** With YOLOv8s + X3D-M, one 8-core server can process roughly **3 cameras in real time** on this best-case estimate. Adding firearm crops in busy scenes can **halve** that. Uploaded footage simply takes longer.

Recommendations from this:
- use YOLOv8s (or YOLO11s) rather than m in production;
- limit firearm crops;
- keep Gemma optional and off the critical path.

---

## Part 5 · Recommendations

| Capability | Verdict | Next step |
|---|---|---|
| Fight detection (X3D-M) | **IMPROVE** + **RESEARCH** | Person-centred crops and confirmation; labelled CCTV evaluation; resolve the non-commercial licence; benchmark a pose-based alternative |
| Firearm (PAWS) | **IMPROVE** (threshold done; recall at 0.77 is about 10% of gun frames, 3.2a) + **RESEARCH** | Decide the threshold knowing that trade-off; cap crops; fine-tune on documented CCTV data with hard negatives and a temporal stage; Apache-licensed base preferred |
| Shoplifting (item handling) | **RESEARCH** (keep off) | Multi-stage pipeline (zones + pose + hand-object + state machine + VLM review); needs site footage; REMOVE if none can be obtained |
| Car theft / vehicle break-in | **REMOVE** | Done (1.2) |
| Person and vehicle detection (YOLOv8) | **KEEP** | Benchmark YOLO11s / D-FINE-S on our frames and target CPU; AGPL licence decision |
| Tracking (ByteTrack) | **IMPROVE** | Measure identity switches; try OC-SORT, then BoT-SORT |
| Re-ID features (ResNet50 ImageNet) | **REPLACE** | OSNet Re-ID-trained via the docs/08 plan |
| Loitering | **KEEP** (+ zones) | Per-camera zones |
| Running | **IMPROVE**, else disable | Height-normalised speed + pose; docs/07 acceptance bar |
| Falls | **IMPROVE** (hybrid) | RTMPose keypoints + torso-angle rule; learned model only with labelled data |
| Altercation heuristic | **REMOVE** | Delete the unused code path |
| Local vision model (Gemma) | **KEEP** as an optional review aid | Measure its agreement with investigator decisions |

**Recommended final architecture:**
1. One person and vehicle detector (YOLO-s class) plus tracker.
2. One pose model (RTMPose) shared by falls, running, shoplifting cues and a fight research track.
3. X3D-M for fights on person-centred crops.
4. A firearm detector on large-enough person crops with temporal confirmation.
5. Rules and state machines on top, each emitting cues with evidence status.
6. The unified Investigation timeline.
7. Local vision-model review for the few episodes that pass.

Every model has to pass the docs/07 acceptance bar on labelled site footage before it is shown by default.

## Part 6 · Phased migration and validation plan

1. **Ground truth first.** Label a sealed CCTV evaluation set to the docs/07 protocol: fights, falls, running, firearms (staged), shoplifting (site footage), plus hours of normal footage to measure false positives per hour. Nothing else is decidable without it.
2. **Cheap wins, no new models:**
   - X3D-M person-centred crops;
   - firearm crop cap;
   - loitering zones;
   - running height normalisation.

   Measure each against phase 1.
3. **Pose stage:** add RTMPose (ONNX, CPU) and rebuild the falls and running rules on keypoints. Measure.
4. **Re-ID and tracking:** OSNet (docs/08), then OC-SORT. Measure identity switches and person-search rank-1.
5. **Firearm research:** fine-tune on documented, licence-clean CCTV data with hard negatives and a temporal stage; held-out-camera evaluation.
6. **Shoplifting pipeline** if site footage is available: zones + pose + interaction + state machine; evaluate per stage; otherwise remove.
7. **Licences:** decisions on AGPL-3.0 (YOLO and PAWS) and the X3D-M non-commercial weights before any production use.

Each phase changes one thing, is measured on the sealed set, and is kept only if it beats the current version. No step downloads a large model without a stated reason and approval.

## Sources

[X3D](https://arxiv.org/pdf/2004.04730) ·
[CUE-Net](https://arxiv.org/pdf/2404.18952) ·
[RWF-2000](https://arxiv.org/pdf/1911.05913) ·
[ACF dataset](https://pmc.ncbi.nlm.nih.gov/articles/PMC9572610/) ·
[Real-time gun detection in CCTV: an open problem](https://core.ac.uk/download/334817787.pdf) ·
[MULTICAST](https://arxiv.org/pdf/2104.11653) ·
[CCTV-Gun](https://arxiv.org/html/2303.10703v3) ·
[Weapon detection survey 2016–2025](https://www.mdpi.com/2079-9292/14/23/4609) ·
[PoseLift](https://github.com/TeCSAR-UNCC/PoseLift) ·
[PoseLift paper](https://arxiv.org/pdf/2501.06591) ·
[Shopformer](https://arxiv.org/pdf/2504.19970) ·
[Periodic adaptation for pose-based shoplifting detection](https://arxiv.org/pdf/2603.04723) ·
[RetailS](https://github.com/TeCSAR-UNCC/RetailS) ·
[MERL Shopping](https://merl.com/research/downloads/MERL_Shopping_Dataset) ·
[VadCLIP](https://arxiv.org/abs/2308.11681) ·
[LAVAD](https://openaccess.thecvf.com/content/CVPR2024/papers/Zanella_Harnessing_Large_Language_Models_for_Training-free_Video_Anomaly_Detection_CVPR_2024_paper.pdf) ·
[VERA](https://arxiv.org/pdf/2412.01095) ·
[YOLO11 vs YOLOv8](https://docs.ultralytics.com/compare/yolov8-vs-yolo11) ·
[YOLO11 vs RT-DETR](https://docs.ultralytics.com/compare/yolo11-vs-rtdetr) ·
[D-FINE](https://arxiv.org/pdf/2410.13842) ·
[OC-SORT](https://arxiv.org/pdf/2203.14360) ·
[BoT-SORT](https://arxiv.org/pdf/2206.14651) ·
[MOT survey 2025](https://arxiv.org/pdf/2506.13457) ·
[OSNet](https://arxiv.org/pdf/1905.00953) ·
[RTMPose](https://arxiv.org/pdf/2303.07399) ·
[Pose + ST-GCN fall detection](https://link.springer.com/doi/10.1007/s11554-023-01377-6) ·
[Fall detection simulation-reality gap](https://arxiv.org/pdf/2511.14620v1)
