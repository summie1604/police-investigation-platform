# 25 · Improvement plan from the benchmark (DRAFT, for approval, 2026-12-04)

Status: **read-only audit complete; no code changed.** Baseline = `benchmark/BENCHMARK_REPORT.pdf` (commit 0c7cf2c).
The original results stay frozen in `benchmark/results/`. Every new run goes to a new folder and is reported next to them.

## 0. A methodological warning first

The root-cause analysis below used the locked 112-clip test set, because that is where the failures were measured.
**No rule or threshold value will be chosen on it.** Candidates are defined by mechanism here, their parameters are
selected only on separate development data (§5), and the locked test set is run **once** at the end. Even so, the
test set is no longer completely untouched by design decisions; the final report will say so. The cleanest fix is
a fresh, second test set (§5.4).

## 1. Root causes (measured, read-only, on stored benchmark outputs)

### 1.1 Fight (X3D-M): false positives are short, single-person bursts

Incidents on the 9 matched fight events vs the 35 false-positive incidents on negative clips (medians; script
`scratchpad/audit/fight_fp.py`, to be moved into `benchmark/analysis/`):

| | duration | windows ≥ 0.7 | share of windows ≥ 0.7 | people in view (max) | frames with 2+ people | frames with people in contact |
|---|---|---|---|---|---|---|
| true fight incidents (n = 9) | 44 s | 18 | 0.76 | 5 | 87% | 62% |
| false positives (n = 35) | 4 s | 1 | 0.33 | 1 | 0% | 0% |

- **23 of 35 false positives never had two people in view; no true fight had fewer than two.**
- **19 of 35 false positives are a single 4 s window; only 1 of 9 true incidents is.**
- Cause 1, aggregation: one window ≥ 0.7 is enough to open an incident (`x3d.episodes`); nothing requires persistence.
- Cause 2, domain: X3D-M was fine-tuned on RWF-2000 (short, close-up, mostly multi-person clips), so any abrupt
  motion of one person (a burglar forcing a door, a sudden movement near the camera) scores like violence. It flagged
  11 of 13 burglaries.
- Cause 3, input: the model sees a **centre square crop** (`CONFIG["crop"] = "centre"`), so on 4:3 CCTV about a
  quarter of the frame width (both edges) is never seen. This affects recall more than precision; it is tested, not assumed.
- Fight detection deliberately ignores tracking today, so the signal that separates the two groups (people count and
  contact) is available in the database but never used.

### 1.2 Firearm (PAWS): the gun is ~11 px and often nobody is tracked

On the 25 labelled shooting intervals (`scratchpad/audit/firearm_miss.py`):
- median tracked-person height **92 px**, so a handgun is roughly **11 px**. The detector's training data (PAWS) is
  far closer and higher resolution; per frame on staged footage it reaches recall 0.55, on these clips almost nothing.
- **4 of 25 intervals have no tracked person at all**, and the detector only looks at crops around tracked people
  (`mode: "crops"`), so those shootings cannot be found whatever the threshold.
- 22 of 25 intervals have **no stored detection at any score ≥ 0.40**: the misses happen at the model, not at the
  display threshold. Only 1 real detection was lost to the 0.77 display threshold (Shooting048).
- Frames are sampled at **2 fps** and an episode needs **3 hits within 4 s**. The median labelled shooting lasts
  7.5 s, and 6 last under 5 s: a brief gun appearance gives at most 8–10 frames.
- Dark (luma < 70) and greyscale/IR clips: 0 of 11 found. The tracker also finds fewer people there.
- Per-frame scores are not stored (only episodes), so a precision-recall curve on video cannot be drawn from the
  benchmark. A development harness that keeps every frame score is needed.

### 1.3 Item handling: the episode is the whole stay, not the handling moment

On the 32 labelled theft events:
- **13 of 32 are in clips with no episode at all.** The rule needs feet to stay still for **≥ 8 s**, while the median
  labelled theft lasts **6.5 s**. Many thefts are grab-and-go.
- When an episode exists, it spans the whole stay (median 13.4 s, against a 6.5 s label), so even a correct overlap has
  a temporal IoU of at most 0.43; the 0.1 IoU / 2 s start tolerance then often fails.
- In 12 of 32 events an episode exists but elsewhere in the clip, mostly **browsing before** the theft (offsets −14 to
  −78 s): the stay is detected, the act is not.
- Motion is summarised as **one median over the whole stay** (`measure_stays`), so the moment of peak hand movement
  is computed but thrown away.
- Track fragmentation is not measured yet. A person whose track breaks during a stay loses the dwell, so this is a
  likely extra cause, checked in phase 3.

### 1.4 Evidence trail on the results page

A results card shows time, title, score and its label, review state, and track numbers, with a Play button. It does **not**
show: the camera, the original file and its SHA-256, the model version and configuration, or the supporting observations
(cues and windows are only in the detector tabs). Nor does it distinguish measured observations from model predictions
and investigator decisions. Fight incidents carry no people at all, because fight detection ignores tracking.

### 1.5 Gemma second-stage check

34 checks: 0 corroborated, 3 not supported, 25 insufficient evidence, 5 uncertain, 1 failed. On 320×240 footage it
mostly answers "can't tell". With 1 true detection among the 34, its value cannot be measured on this data.

### 1.6 Speed

All speed numbers are from the Mac GPU (MPS). The YOLO models obey `PIP_YOLO_DEVICE` (`auto|cpu|…`), but the X3D-M
subprocess always picks its own device (`x3d_infer.py --device auto`), so a CPU-only run is not possible today
without a small, opt-in setting.

## 2. Principles for every change

- **Versioned, opt-in configurations.** Each detector keeps today's logic as `version 1`, which stays the default.
  New logic is `version 2`, chosen by an administrator. Every stored result already records its config hash, so v1
  and v2 results are never mixed. Nothing changes silently.
- Models are not replaced or retrained in phases 1–3. Retraining the firearm detector is a separate decision (§3.2 G).
- Raw model outputs are always stored. A v2 rule changes what becomes an *incident or episode*, never what is recorded.
- Wording stays "possible" or "indication", never an accusation. Only an investigator's review confirms.
- Each phase: dev experiments → chosen candidate → tests (`pytest`) → frontend build → browser check → before/after table.

## 3. Proposed changes and the candidates to compare (on development data only)

### 3.1 Phase 1: fight (X3D-M model unchanged)

| ID | Candidate | Changes | Cost |
|---|---|---|---|
| F0 | baseline v1 | none | – |
| F1 | persistence: incident needs ≥ k windows ≥ 0.7 within it (k = 2, 3) | aggregation | none |
| F2 | people gate: ≥ 2 tracked people in view for ≥ p% of the incident (p = 25, 50) | uses tracks | none |
| F3 | contact gate: two people within d × body height in ≥ q% of frames | uses tracks | none |
| F4 | smoothed score: mean of 3 consecutive windows ≥ 0.7 | aggregation | none |
| F5 | three-crop input (left / centre / right, max score) | model input | 3× X3D compute |
| F6 | best of F1–F4 combined (for example F1 OR strong-F2) | | |

**Decision rule, fixed now:** choose the candidate with the lowest false-positive rate on the development negatives
whose development fight recall is **not lower than the baseline's**. Ties go to the cheapest. Incidents removed by
the rule stay visible in the Fight tab as "brief single-person motion (not listed as a possible fight)", so nothing
measured is hidden.

### 3.2 Phase 2: firearm (PAWS model unchanged unless G is approved)

| ID | Candidate |
|---|---|
| G0 | baseline v1 (crops around people, 2 fps, frame 0.40, 3 hits in 4 s, display 0.77) |
| G1 | store every frame score; choose the frame and display thresholds by a precision-recall sweep on dev (Mock Attack camera 1 + UCF-Crime train Shooting) |
| G2 | sample 4 fps instead of 2 (brief appearances) |
| G3 | full frame at 1280 + crops (finds guns on people the tracker missed) |
| G4 | contrast enhancement (CLAHE) on dark/greyscale crops, and ×2 upscaling of small crops |
| G5 | person detector at 0.25 instead of 0.40 for firearm crops only (more people found in the dark) |
| G6 | episode rule 2 hits in 4 s |
| G (separate decision) | fine-tune on additional labelled CCTV firearm data. Only if G1–G6 do not reach the acceptance criteria; needs a licence review of candidate data |

**Gemma:** evaluated separately on the dev detections (its verdict against the truth: does "not supported" pick out
false alarms?). Reported as its own table; **never used to filter or to compute detector metrics.**

### 3.3 Phase 3: item handling (rules)

| ID | Candidate |
|---|---|
| I0 | baseline v1 |
| I1 | localise inside the stay: motion per 2 s sub-window; the episode's *moment* = the sub-windows where upper-body motion exceeds the sign (start/end from those). The stay is kept as context |
| I2 | dwell minimum 4 s instead of 8 s (grab-and-go) |
| I3 | re-link fragmented tracks (same person, gap ≤ 1.5 s, IoU/appearance) before stay detection |
| I4 | person–object association: hand-region motion next to a bag, shelf or counter (COCO bag classes already detected) as a supporting cue |
| I5 | I1 + I2 + I3 combined |

Each episode keeps its track number, so the moment is tied to one tracked person. Pose keypoints (a new model) are
deliberately **not** proposed now.

### 3.4 Phase 4: evidence trail on every displayed finding

- The overview API adds per item: evidence number, original filename, SHA-256, camera id and label, model name and
  version, config hash, confidence with its scale, the supporting observations, and the review state.
- Supporting observations are tagged **Measured** (computed from pixels or tracks), **Model prediction** (a score), or
  **Investigator decision**. The card shows the three groups separately.
- Fight incidents list the tracked people in view during the incident, as "people in view", never "participants".
- "Open original at 0:42" plays the original (or the browser copy, with its hash relation shown).
- Tests: every listed item has every field; browser check on each detector.

### 3.5 Phase 6: CPU-only benchmark

- New opt-in setting `PIP_X3D_DEVICE` (default `auto` = unchanged behaviour), passed to `x3d_infer.py --device`.
- Run the pipeline benchmark with `PIP_YOLO_DEVICE=cpu`, `PIP_X3D_DEVICE=cpu`, and torch, OMP and MKL threads = 8,
  on this Mac's CPU. Measure the same FPS, per-model latency, CPU and RAM metrics.
- **This is still Apple ARM, not Windows x86.** A `benchmark/run_cpu_windows.ps1` script will be provided so the same
  run can be repeated on the real target. Until then, CPU results are labelled "CPU-only, macOS arm64, 8 threads".

## 4. Acceptance criteria (on the locked test set, single final run; v2 vs v1)

| Capability | Must keep | Must improve to |
|---|---|---|
| Fight | clip recall 8/8, event recall ≥ 8/9 | false-positive rate on negative clips ≤ 0.15 (v1 0.32); false alarms ≤ 5 per hour (v1 10.5) |
| Firearm, frames (Mock Attack held-out) | false-alarm rate ≤ 0.02 at the display threshold | recall at the display threshold ≥ 0.30 (v1 0.10) |
| Firearm, video (UCF Shooting) | negative-clip false-positive rate ≤ 0.17 at display level | displayed shooting clips ≥ 5/23 (v1 2/23) |
| Item handling | clip precision ≥ 0.70 | event recall ≥ 0.35 (v1 0.16), median temporal IoU ≥ 0.40 (v1 0.33) |
| Evidence trail | – | 100% of listed findings carry every field (automated test) |
| CPU | – | measured and reported; no claim beyond what was measured |

With 8–26 positives, confidence intervals will still overlap for some of these. The report will show the
intervals and say when an improvement is not statistically clear.

## 5. Data and annotation work

### 5.1 Development data (never the locked test set)
- **UCF-Crime training split** (disjoint from the test split; video-level labels only):
  - fight: Fighting 45 + Assault 47 (2.7 GB);
  - firearm: Shooting 27 (0.45 GB);
  - item handling: Shoplifting 29 + Stealing 95 (4.9 GB; a fixed 40-clip Stealing subset = 1.2 GB);
  - negatives: Burglary 40 (fixed subset, 1.1 GB).
- **UCF-Crime test-set Normal videos not in the locked benchmark:** 120 (3.6 GB), as dev negatives.
- **Mock Attack camera 1** (already local) for the firearm frame sweep.
- About **10 GB** in total. A smaller option, about 4 GB, keeps all positives and 40 Normal clips.

### 5.2 Annotation (needs people)
UCF-Crime training videos have no time labels, so **temporal ground truth must be annotated by hand**.
- A small local annotation page (mark start and end per event and per tracked person) will be provided.
- Fight and item-handling dev positives take about 3 minutes per clip, so roughly 6–8 hours in total.
- Ideally **two annotators** label independently. Disagreements are recorded and agreement is reported (Cohen's
  kappa for presence, interval IoU for timing).
- The locked test labels are reviewed with the existing review sheet; disagreements are reported, not silently fixed.

### 5.3 Splits and leakage
- UCF-Crime train and test are disjoint by video. Camera or source identity is unknown, so leakage across splits
  cannot be fully ruled out; the report will say so.
- A split manifest (video, SHA-256, split) is committed. The scripts refuse to tune on any file listed as `test`.

### 5.4 Expanding the test set later
- Add a **second locked test set** from footage nobody has looked at, ideally the department's own cameras
  under docs/07, or other public datasets with temporal labels after a licence review.
- Report every number on both test sets.

## 6. Order of work and estimated effort

1. Data download, split manifest, annotation page (needs your annotation time).
2. Phase 1 fight: dev harness and candidates F1–F6 (cheap; no new compute except F5).
3. Phase 2 firearm: per-frame harness, sweeps, G1–G6; Gemma table.
4. Phase 3 item handling: I1–I5.
5. Phase 4 evidence trail: API, UI and tests.
6. Phase 6 CPU setting and CPU benchmark (long run, in the background).
7. Final single run on the locked test set with v2 configurations. Before/after report: `BENCHMARK_REPORT_v2.pdf`,
   with the original report kept unchanged.

## 7. Risks

- **Overfitting to small dev sets:** keep rules simple and mechanism-based; report dev and test separately.
- **The fight people gate depends on tracking:** in dark scenes the tracker may miss people and the gate could
  remove a real fight. The decision rule therefore protects recall, and removed incidents stay visible in the Fight tab.
- **Firearm G3 and G2 raise compute,** 2–3× for the firearm stage. This is measured in the CPU run.
- **Annotation time** is the critical path; without it, temporal localisation can only be judged on the locked test set.
- **Licences:** UCF-Crime has no clear licence (research only) and Mock Attack is CC BY-NC. Neither is redistributed.
