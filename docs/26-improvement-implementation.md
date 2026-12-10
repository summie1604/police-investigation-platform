# 26. Improvement project: what was built and what it achieved

Follows the plan in [docs/25](25-improvement-plan.md). Results are in `benchmark/results_v2/BENCHMARK_REPORT_v2.pdf`
(before/after), `benchmark/results_v2/COMPARISON.md` and `benchmark/dev/RESULTS.md` (development choices). The
original benchmark (`benchmark/results/`, `BENCHMARK_REPORT.pdf`) is unchanged.

## 1. Principles kept

- **No model was replaced or retrained.** X3D-M, PAWS and YOLOv8s are unchanged. MoViNet was not introduced.
- **v1 stays the default for every detector.** Every change is opt-in, chosen by an administrator, and recorded on
  each run (the config is frozen into the `DetectorRun` row, with its version and hash).
- **Nothing measured is hidden or deleted.** A fight incident the filter does not list stays in the Fight tab with the
  measurements that decided it. An investigator's review always keeps an incident listed.
- **Gemma is reported separately.** It never filters detections and is never used to compute a detector metric.
- **The locked test set was not used to make any choice.** Choices came from 142 development clips (UCF-Crime training
  split, database `pip_devset`), each with a decision rule written down before it ran. The 112 test clips were run
  once at the end.
- **Results are indications for review.** Nothing is presented as a finding of fact.

## 2. Changes by capability

### 2.1 Fight: corroboration filter (Phase 1)

| What | Where |
|---|---|
| Pre-registered candidate rules (persistence, two people in view, physical contact, smoothing, combinations) and the measurement of each incident from stored person tracks | `backend/app/services/fight_corroboration.py` |
| `fight.incidents()` attaches `corroboration` {rule, passed, measures, observations} to every incident | `backend/app/services/fight.py` |
| Investigation results lists `passed or reviewed` incidents and says how many brief bursts were not listed | `backend/app/services/investigation_overview.py` |
| Setting `experimental_x3d.corroboration` (default `"none"` = original behaviour); validated against the candidate list | `backend/app/services/experimental_x3d.py` |
| Fight tab shows a "Not corroborated" badge with the measurements | `frontend/src/components/fight.tsx`, `frontend/src/api/fight.ts` |

Chosen on development: `F6_persist2_or_contact10`: a burst is listed if it lasts at least two 4-second windows, or the
people in view are in contact for at least 10% of it. To switch it on in an installation, set
`experimental_x3d.corroboration` to that value. It is not switched on by this change.

### 2.2 Firearm (Phase 2): no change

The development harness (`benchmark/dev/firearm_candidates.py`, `firearm_video_analysis.py`) compared:
- frame enhancement (CLAHE);
- a full-frame pass at 1280;
- a lower person-detector threshold;
- 4 fps sampling;
- a 2-hit vote;
- display thresholds.

None met the false-alarm limit with a meaningful gain, so firearm stays at v1. Fine-tuning on labelled CCTV firearm
data remains a separate decision. It needs a licence review and approval first.

### 2.3 Item handling (Phase 3): Version 2

| What | Where |
|---|---|
| `CONFIGS = {1: CONFIG, 2: CONFIG_V2}`; v2 = v1 with a 4 s minimum stay instead of 8 s | `backend/app/services/detectors/theft.py` |
| Localising the moment inside a stay and rejoining broken tracks, implemented and tested but in **no** version (`DEV_OPTIONS`) | same |
| Per-detector `config_version` setting, `config_for()`, the config frozen into each run | `backend/app/services/detectors/__init__.py` |
| Admin "Version 1 (original) / Version 2" selector | `frontend/src/pages/Admin.tsx` |

The manual time labels came from one annotator, using the offline tool in `benchmark/annotate/`. The handoff package
is built by `benchmark/annotate/make_handoff.py`.

### 2.4 Evidence trail on every listed finding (Phase 4)

`attach_trail()` in `investigation_overview.py` adds a `trail` to every item on Investigation results:
- the original video (evidence number, filename, SHA-256, recording id);
- the camera, the time span and the people involved (with the basis for that count);
- the model and the confidence, with its scale;
- the observations, each typed as measured, model prediction or not measured;
- the review state;
- the classification "indication for review, not a finding of fact".

It is shown by "Show evidence trail" on each result (`frontend/src/pages/InvestigationResults.tsx`). An automated test
checks that every listed item carries every field.

### 2.5 CPU operation (Phase 6)

- `PIP_X3D_DEVICE` (`x3d_device`, default `auto`) is passed to the X3D-M subprocess. With `PIP_YOLO_DEVICE=cpu`, every
  model runs on the CPU.
- `benchmark/run_cpu.sh` measures CPU-only performance on this machine.
- `benchmark/run_cpu_windows.ps1` runs the same measurement on the Windows target.

## 3. Results on the locked test set (112 clips, single run)

| | v1 | v2 | Target | Met? |
|---|---|---|---|---|
| Fight: fights found | 8/8 clips, 8/9 events | same | keep | yes |
| Fight: false alarms per hour | 10.5 | 6.6 | 5 or fewer | no |
| Fight: normal clips with an alert | 22/69 | 14/69 | 0.15 or less | no |
| Firearm: shooting clips shown | 2/23 | 2/23 | 5/23 or more | no (unchanged) |
| Item handling: thefts found | 5/32 | 11/32 | 0.35 or more | no (by under 1 event) |
| Item handling: clip precision | 0.75 | 0.69 | keep 0.70 or more | no (by 1 clip) |
| Item handling: false alarms per hour | 7.5 | 13.3 | – | worse |
| Processing speed (Apple GPU) | 2.9× real time | 2.9× real time | – | same |

Fight improved clearly without losing a fight. Item handling is a trade-off: it finds more than twice as many thefts but
raises more false alarms. No acceptance target was fully met. With 8 fight clips and 32 theft events, the confidence
intervals of v1 and v2 overlap for every measure.

## 4. Tests and verification

- Backend: 115 tests pass.
- New tests cover:
  - the corroboration opt-in;
  - the config version being frozen into each run;
  - the localise and rejoin functions;
  - the evidence-trail fields;
  - the X3D device setting.
- Tests restore every setting they change; conftest starts with the detectors off.
- The frontend builds.
- After a backend change, restart the API and the workers: a stale API process caused "Internal Server Error" on
  Investigation results pages during this work.

## 5. Not done / open

- Fight corroboration and item-handling v2 are not switched on in any installation; that is an administrator's choice.
- The item-handling labels come from one person. A second annotator would give an agreement figure and better
  moment-level labels, which are needed before localisation can be judged.
- CPU only on this Mac (23 clips, 8 threads): 1.7× real time (median per clip) against 2.7× on the Apple GPU; 0.57 h to process
  0.79 h of footage; peak memory about 3.6 GB. 5 of the 23 clips ran slower than real time on CPU. X3D-M runs at the same
  speed on both; the slowdown comes from person detection/tracking and the firearm detector.
- The Windows CPU measurement has not been run on the target machine.
- Nothing from this work has been committed or pushed.
