# AI Accuracy Evaluation Framework

**Purpose:** measure how well each AI component performs **on this department's cameras**, before any
output is relied on. This produces numbers with confidence intervals per camera, without letting tuning
leak into the reported results.

**Implemented:**
- `backend/evaluation/metrics.py`: scoring, unit-tested against hand-computed answers.
- `backend/evaluation/run_eval.py`: the runner, with test-set safeguards.

**Not yet done:** collecting and labelling footage. That needs department data, authorisation and annotators.

## 1. What is measured

| Component | Unit of matching | Metrics | Breakdown |
|---|---|---|---|
| Detection (YOLOv8) | box, IoU ≥ 0.5, one-to-one, greedy by confidence | TP, FP, FN, precision, recall, F1 (+ Wilson 95% CI) | per class × per camera × condition tag |
| Event flags (running, fall, altercation, loitering) | time interval; temporal IoU ≥ 0.1 or start within 2 s | TP, FP, FN, P/R/F1 (+ CI), **false positives per camera-hour** | per event type × per camera |
| Re-identification (appearance similarity) | track ↔ labelled identity (majority IoU vote); queries against other recordings only | CMC rank-1/5/10, mAP, P/R/F1 of "score ≥ t" for t = 0.5…0.9 | per camera pair (extension), per condition |
| Tracking (ByteTrack) | per-identity continuity | ID switches, fragmentation, IDF1 | per camera — **planned**, needs continuous-segment labels (§3c) |

Duplicate detections count as false positives:
- A second alert on the same incident is an FP, because it costs reviewer time.
- A second box on the same person is an FP.

When the denominator is zero, a metric is reported as `null`, never as 0 or 1.

## 2. Dataset design

**Sources.** Footage comes from the department's real cameras. Collect it under written authority and a
data-protection impact assessment. Store it only on the evidence server or an encrypted evaluation volume,
and never in git or cloud storage.

**Coverage matrix.** Plan the dataset before labelling and tag every video with its conditions.

| Tag | Values |
|---|---|
| Camera | camera id, plus mounting height (low / mid / high) |
| Scene | indoor / outdoor |
| Lighting | day / dusk / night-IR / mixed |
| Weather | clear / rain / fog |
| Density | 0–2 / 3–10 / > 10 people in view |
| Distance | near / mid / far |
| Compression | DVR export bitrate |

Minimum per camera for the first round:
- 30 annotated frames for detection.
- 2 hours of continuous footage with complete event annotation.
- At least 10 identities that appear in two or more cameras.

**Positive events are rare.** Real falls and fights are scarce.
- Include staged scenarios recorded on the department's own cameras (consenting officers, documented).
- Include historical case footage where legally permitted.
- Report staged and real results separately, never pooled.

**Splits (the rule that prevents tuning against test data):**

1. Split by **recording date and incident**, never by frame. Frames from one recording are highly
   correlated, and splitting by frame leaks.
2. **dev** (about 40%) may be used for any tuning: confidence thresholds, heuristic thresholds, sampling
   fps, choosing a Re-ID backend.
3. **test** (about 60%) is sealed:
   - The manifest stores SHA-256 hashes of every video and annotation, and the runner refuses mismatches.
   - The test split runs only with `--frozen config.json`, which pins detector-weights hash and all thresholds.
   - Each test run is appended to `results/test_ledger.jsonl` (user, time, config hash, git commit).
   - A reviewer checks that the ledger shows one run per frozen config.
   - If tuning changes after looking at test results, that test set is "spent": report it as such and
     label a fresh test set.
4. Keep at least one **held-out camera** that appears in neither dev nor test tuning. This measures
   generalisation to new installations.

## 3. Annotation protocol

Annotations are written per video in JSON: `frames[]` holding boxes, classes, identities and ignore
regions, plus `events[]` holding `type`, `start` and `end`.

**a. Detection.**
- Sample frames uniformly in time, never chosen by looking at model output. Seed the sampler and record the seed.
- Label every visible person or vehicle at least 20 px tall.
- Mark ignore regions (reflections, screens, posters).
- Two annotators per frame; disagreements go to an adjudicator.
- Report inter-annotator agreement (box F1 between annotators) as the ceiling for the model.

**b. Events.** Annotators watch the full video, not just model alerts, and mark every real occurrence.
- **running:** sustained running gait for at least 1 s. Cycling and jogging-in-place are labelled separately as negatives.
- **fall:** an unintended transition to the ground.
- **altercation:** physical contact with aggression, using written criteria with examples.

Set `events_complete: true` only when the whole video has been reviewed. Recall is not computed otherwise.

**c. Identities and tracking.**
- Give each person the same identity label across cameras, using the context of time and route.
- Label everyone who appears in an annotated frame.
- For tracking metrics, label continuous 10–30 s segments frame by frame. Prepare these independently;
  pre-filling them with the tracker's own output invalidates them.
- The reference project's tracking "ground truth" was a copy of tracker output. That must not be repeated.

**Bias guard.** Annotators must not see model predictions while labelling.

## 4. Running it

```bash
cd backend
python -m evaluation.run_eval --manifest /secure/eval/manifest.json --split dev --weights models/yolov8m.pt --out /secure/eval/results
# after all tuning decisions are made on dev:
python -m evaluation.run_eval ... --split test --frozen /secure/eval/frozen_v1.json --out /secure/eval/results
```

The output is a JSON report with:
- the config and its hash, the git commit and the manifest hash;
- per task × label × camera rows, each with TP/FP/FN, P/R/F1, 95% CI and FP per hour;
- Re-ID CMC, mAP and threshold tables.

## 5. Acceptance criteria (proposed; agree with stakeholders before measuring)

| Component | Minimum to stay enabled | Notes |
|---|---|---|
| Person detection | recall ≥ 0.85 and precision ≥ 0.90 per camera, lower CI bound reported | Below this, mark the camera "low reliability" in the UI |
| Each heuristic event | precision ≥ 0.5 **and** ≤ 2 FP per camera-hour; recall reported | Otherwise disable that event type by default; it stays "suspected" either way |
| Re-ID | rank-5 ≥ 0.7 on cross-camera queries | Otherwise show only as "appearance browsing" without scores |

Results are published in an internal accuracy register:
- versioned by config hash, and linked from the System Settings page;
- included in the limitations section of every report.

## 6. What the evaluation does not establish

- Behaviour on cameras and conditions that are not in the dataset.
- Any fairness or demographic analysis. Re-ID and detection performance can differ across groups.
  Measuring that needs a dedicated, legally reviewed protocol and is out of scope here.
- Legal admissibility. Accuracy evidence supports, but does not replace, expert testimony and procedure.
