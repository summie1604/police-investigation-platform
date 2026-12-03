# 20 · Experimental theft, weapon and vehicle break-in detectors: plan

> **Update 2026-12-01:** the local vision model (Gemma) is now used **only** for second-stage firearm verification (docs/23 §0). The firearm and item-handling detectors' Gemma descriptions are switched off and the settings refuse them. The text below is kept as the record of what was built and measured at the time.

> **Update 2026-11-30 (docs/22):** the vehicle break-in ("car theft") detector was **removed** at the user's request; its past results stay in the append-only tables but are no longer read. The firearm detector now hides episodes below a configurable display threshold (default 0.77). The vehicle sections below are kept as history.

Status: plan approved 2026-11-30. **All three phases implemented and validated** (vehicle break-in, firearms, item handling / theft; see the end of this document). All three are experimental and off by default.

## Ground rules (apply to all three)

- X3D-M stays the only fight detector. Its code, venv, worker, tables (`x3d_runs`, `x3d_predictions`, `fight_labels`) and UI are not touched. MoViNet stays out.
- Each detector is **experimental and off by default**:
  - it has its own setting (`experimental_theft`, `experimental_weapon`, `experimental_vehicle`, each `{enabled: false}`);
  - it has its own job type and worker, and is added to `EXPERIMENTAL_JOB_TYPES` so the standard worker never runs it;
  - it is never queued automatically while disabled.
- **Weights** are copied by hand into `backend/models/experimental/<detector>/`. Each is pinned by SHA-256 in config and checked at start-up, and is never downloaded automatically. If weights are missing or don't match, the detector reports "unavailable" and does nothing else. There is no retraining and no weight changes.
- **Local only:** no CCTV frame leaves the machine. Gemma runs through the analyst's existing `_local_only` Ollama guard, its vision step is optional, and it only writes descriptions. It never changes a score or a decision.
- **Reuse before adding:**
  - the stored YOLOv8 + ByteTrack `tracks` and `track_observations`, which already hold person, car, truck, motorcycle and bus;
  - the frame cache, job queue, review pattern, report builder and analyst measurements.
- **Wording:** every result is labelled "Experimental, not validated". There are no accuracy figures until labelled data exists, the same rule as fight detection.

## Shared foundation (built once)

**Storage.** Migration `0007` adds three tables, keyed by detector:
- `detector_runs`: recording, detector, model id, weights hash, config and config hash, status, timings.
- `detector_detections`: run, detector, start and end time, score, label, linked track ids, boxes, cues (JSON), evidence frame times. Append-only.
- `detector_reviews`: decision (confirmed / not it / uncertain / insufficient footage), comment, and `supersedes_id`. Append-only, with a frozen snapshot of the detection, the same pattern as `fight_labels`.

Every row carries its `detector`. No query, count or UI element mixes detectors with each other or with X3D-M.

**Service.** `services/experimental_detectors.py` holds the common run lifecycle, the settings, an availability check and a review API. Each detector is one module with a `run(db, rec, cfg) -> detections` function.

**API.**
- `GET /POST /api/recordings/{id}/experimental/{detector}` and `…/reviews`
- an admin toggle for each detector

**UI.** A separate "Experimental detections" tab in the evidence viewer:
- one section per detector, with a timeline strip, cards, the review buttons and Gemma descriptions behind a disclosure;
- the Fight investigation tab is unchanged.

**Tests.**
- Synthetic tracks give deterministic detections.
- Each detector is checked to be off by default, isolated from the others, and append-only.
- The existing tests, including X3D-M's, must still pass unchanged.

## 1 · Vehicle break-in (first: needs no new model)

```
stored tracks ─► parked vehicles ─► person–vehicle pairs ─► interaction features ─► fixed rules ─► episodes ─► (opt) Gemma frames ─► review
```

1. **Parked vehicle:** a car, truck or motorcycle track that moves less than 3% of its box size over at least 20 s.
2. **Pairs:** a person track whose box is within half a vehicle-width of a parked vehicle.
3. **Features, all measured:**
   - time spent beside the vehicle;
   - how many parked vehicles the same person approached within 3 minutes (testing doors);
   - movement concentrated in the vehicle's door and window area while the person is beside it (frame difference inside the box);
   - repeated circling;
   - low light (from the analyst's brightness measurement);
   - whether the person entered or left with the vehicle.
4. **Rules:** fixed and versioned thresholds that produce an episode with a plain-language reason, for example "Person #12 stayed beside parked car #4 for 48 s and approached 3 parked cars in 2 min". Owners loading their cars will trigger it (the local parking-lot test clips show exactly that). This is why investigators review every episode and the wording never asserts a crime.
5. **Gemma:** for each episode, describes three stills (before, during, after; a crop of the vehicle and person plus the full frame).

**Work:** one module, the shared foundation, and synthetic-track tests. No weights or dependencies.

## 2 · Weapon detection (firearms only)

```
recording ─► frames at 2 fps ─► PAWS gun detector (YOLOv8m) on [full frame + zoomed person crops] ─► link to person track
          ─► temporal vote per track (≥ k hits in N s) ─► episodes ─► (opt) Gemma on crops ─► review
```

- **Model:** the PAWS `cctv_gun_detector.pt`, sha256-pinned, in its own worker (`weapon_analyse`). It reuses the main venv's existing Ultralytics, so nothing new is installed. Its weights carry the same AGPL-3.0 licence question as the YOLOv8 the platform already uses.
- **Small-object options:** these will be compared offline only, on the research gun dataset already downloaded (licensed for research only), before choosing defaults. No training.
  - person-crop zoom, which reuses the stored person boxes (PAWS's own method);
  - tiled 1280 px inference;
  - a higher input size;
  - temporal voting.
  - No super-resolution: it can invent detail, which is unacceptable for evidence.
- **Firearm only:** knife detection is not offered and the UI says so. Any detection must sit on or next to a person track, which cuts false alarms on signs and shoes. There is no link or fusion with X3D-M.

## 3 · Theft / shoplifting

```
stored person tracks ─► "handling" episodes (dwell + low travel + high in-box motion, optional reach-height cue)
                     ─► person-centred clip ─► pluggable temporal classifier ─► episode score ─► (opt) Gemma ─► review
```

- **Candidate episodes** come from tracks and pixel measurements alone, so this part works with no classifier at all. It flags "Person #7 handled items at one spot for 35 s".
- **Classifier slot:** pluggable. **OPear VideoMAE-large is NOT part of the application in any form** (decision
  2026-11-30): its CC BY-NC 4.0 licence makes it unsuitable for the intended deployment without permission, so it
  stays in the research folder (`~/Downloads/police-model-research`) as an offline baseline only. The commercially
  compatible route is a fine-tuned Apache-2.0 backbone (PyTorchVideo X3D-S / SlowFast) on person-centred clips; no
  commercially licensed pretrained theft model was found. Fine-tuning would be a separate, manual, approved project.
- **Gemma** describes three stills, for example whether an item goes into a bag or clothing. Its output is a description, never a verdict.

## Order and checkpoints

| Phase | What ships | New weights | Rough size |
|---|---|---|---|
| 0 | Shared foundation (tables, settings, workers, API, tab, tests) | none | M |
| 1 | Vehicle break-in rules + Gemma review | none | S–M |
| 2 | Weapon worker with PAWS + person-crop zoom + voting; offline crop/tiling comparison script | PAWS gun (52 MB, already downloaded) | M |
| 3 | Theft episode extraction; OPear behind the research-only flag | OPear (already downloaded) | M |

After each phase:
- the full test suite runs and the frontend builds;
- I do a short browser check with every detector off (the platform must look and behave as it does today) and one turned on.

Nothing is committed without your go-ahead.

## Decisions (2026-11-30)

1. **Storage:** one shared set of `detector_*` tables; every row carries its detector id. Separation is enforced by
   detector-filtered queries, detector-specific routes, validation, a CHECK constraint and a database trigger.
2. **OPear:** research folder only; never exposed in the application.
3. **Order:** vehicle break-in → weapon → theft, one phase at a time, each validated before the next.

## Phase 1 · vehicle break-in: what was built

| Part | Where |
|---|---|
| Tables `detector_runs`, `detector_detections` (append-only), `detector_reviews` (append-only, `supersedes_id`); CHECK on detector id; trigger `pip_detector_match` rejects a detection or review whose detector differs from its parent | `migrations/versions/0007_experimental_detectors.py`, `app/models.py` |
| Shared lifecycle, settings (`experimental_<name>`, default `{enabled: false, vision_enabled: false}`), auto-queue after analysis only when switched on, local-only Gemma descriptions, reviews | `app/services/detectors/__init__.py` |
| The rules | `app/services/detectors/vehicle.py` |
| API: `GET /api/experimental-detectors`, `GET/POST /api/recordings/{id}/experimental-detectors/{detector}[/run]`, `POST /api/experimental-detectors/{detector}/detections/{id}/reviews` | `app/routers/detectors.py` |
| Job type `vehicle_interaction_analyse` (excluded from the standard worker); handler | `app/services/jobs.py`, `worker/handlers.py` |
| Admin switch (with optional local vision) | `/api/settings/experimental_vehicle`, Admin → System Settings |
| "Experimental detections" tab: shown only while a detector is on | `frontend/src/pages/ExperimentalDetections.tsx`, `EvidenceViewer.tsx` |
| Own worker: `PIP_WORKER_JOB_TYPES=vehicle_interaction_analyse` | `deploy/docker-compose.yml` (`worker-vehicle`) |
| Tests (8) | `backend/tests/test_experimental_vehicle.py` |

Nothing in the detector code reads or writes X3D-M, fight-label, event or analyst tables (a test checks the source and
the row counts). No model weights, no new dependencies.

### Rule changes made during development (disclosed)

Version 1 was checked on two dev parking-lot recordings (c1test, c2test). *(Update 2026-12-03: these clips and their case 2026/CR/0412 were removed from the dev install at the user's request; the notes below are kept as history.)* Two **geometric** faults were found by
looking at the footage and at the local vision model's descriptions, and fixed in v2:

1. *Proximity* used half the vehicle's **width** as the margin, so background pedestrians counted as "beside" a large
   foreground car (all 5 c2test v1 episodes; Gemma described each as "walking in the background, not interacting").
   v2 judges depth from the person's feet relative to the vehicle's ground line, scaled by vehicle **height**.
2. *Parked vehicles* were missed when ByteTrack split a parked car into many short tracks (people walking in front,
   boots open). v2 groups still fragments at one spot before applying the 20-second rule, using the median (not 95th
   percentile) movement so occlusion jitter doesn't disqualify a parked car.

No threshold values were changed. Because the fixes were made after looking at c1test/c2test, **those two clips are
no longer unbiased test data** for this detector; any future evaluation must use other, independently labelled footage.

### Validation (2026-11-30)

- Backend suite **87 passed** (79 existing + 8 new). Frontend type-checks and builds.
- Browser, all detectors off: evidence viewer shows the original three tabs; fight workspace, incident viewer and AI
  Detection Analysis dashboard load with no failed API calls; `?tab=experimental` falls back as any unknown tab did.
  The only visible addition is the detector's card on the admin System Settings page (needed to switch it on).
- Browser, switched on (with local Gemma): ran from the tab on c1test → 5 episodes (people loading parked cars, i.e.
  expected innocent episodes), outlines on stills, measured signs with evidence pills, Gemma descriptions, a review
  saved and counted, phone width without overflow. Switched off again afterwards (dev is back to the default).

### Known limitations

- Unvalidated: no labelled break-in footage exists yet; the dev clips contain no break-ins.
- Depends entirely on the stored tracks: a vehicle or person the tracker misses cannot raise an episode.
- The depth rule assumes an elevated camera looking down at the ground; top-down or very low cameras will behave
  differently.
- Distant vehicles produce small stills; investigators should open the moment in the player.
- Ownership is invisible to the rules: owners loading, waiting or leaving produce the same signs.

## Phase 2 · firearm detection: what was built (2026-11-30)

| Part | Where |
|---|---|
| Detector: PAWS `cctv_gun_detector.pt` (YOLOv8m, class 1 "weapon"), pinned SHA-256 `b51fdc4c…72c3`, copied by hand to `backend/models/experimental/weapon/` (git-ignored); missing or altered weights → "unavailable" | `app/services/detectors/weapon.py`, `app/config.py` (`weapon_weights`) |
| Setting `experimental_weapon` (off by default), job type `weapon_analyse`, own worker | shared service, `worker/handlers.py`, `deploy/docker-compose.yml` (`worker-weapon`) |
| Offline settings check (research only, not part of the app) | `backend/evaluation/weapon_check.py` |
| UI: same experimental tab; firearm wording, decisions (Firearm visible / No firearm / Uncertain / Insufficient footage) and a close-up crop of the original frame at the strongest moment | `frontend/src/api/detectors.ts`, `pages/ExperimentalDetections.tsx` |
| Tests (6, one uses the real checkpoint when installed) | `backend/tests/test_experimental_weapon.py` |

**Firearms only.** No knife detection is offered or implied anywhere: no candidate detected knives usefully on real CCTV.

**How it decides.** At 2 frames per second, each tracked person (from the stored analysis tracks) is cropped with a
25% margin and the crop is passed to the gun detector at 640 px, which enlarges small firearms. A detection must sit
on or next to that person. A person's track needs 3 hits within 4 s to raise an episode. No image enhancement or
super-resolution is applied. Optional local Gemma describes the stills (description only).

### How the settings were chosen (and what was held out)

Data: University of Seville "Mock Attack" CCTV set (real ceiling cameras, staged armed attack; CC BY-NC 4.0, academic
research only, never bundled). Protocol fixed before running: choose on **camera 1 only** (605 frames) among
full-frame 640 / person crops / full + crops 640 / full 1280 + crops, each at thresholds 0.15 (PAWS author), 0.25 and
0.40; rule = highest firearm-frame recall with ≤ 5% false alarms on frames labelled empty, else the lowest
false-alarm rate. No candidate met 5%; the fallback chose **person crops at 0.40** (camera 1: recall 46%, false alarms
5.3%). Cropping roughly halved false alarms compared with scanning the whole frame at the same recall.

**Held-out result, measured once (cameras 5 + 7, 4,530 frames), frame level, before the 3-in-4-s vote:**

| | value |
|---|---|
| Frames showing a firearm in which it was found | **54.6%** (of 1,235) |
| Frames labelled empty in which something was flagged | **7.9%** (of 3,295; upper bound: some "empty" frames show unlabelled weapons) |
| Time per frame (M4 Max, MPS) | about 18-34 ms plus person tracking already done |

### On this platform's own footage (no firearms known to be present)

Run on the four analysed dev recordings (12.4 min): **26 episodes, every one a false alarm on visual inspection**
(shoes, hair, hands, a dog lead, a phone, food, chair legs). That is roughly 125 per hour of busy footage. The settings
were **not** re-tuned on these clips. With local Gemma on, it described all 4 c1test episodes as "no firearm, nothing
visible in the hands"; Gemma's ability to recognise real firearms has **not** been measured, so its description must
never be used to dismiss an episode automatically (and the code does not).

### Known limitations

- Too many false alarms on ordinary busy footage for unattended use; useful only as a reviewed, experimental aid.
- Misses about half of visible firearms frame by frame on held-out CCTV; small, partly hidden or dark firearms worst.
- Depends on the tracker finding the person; firearms on untracked people are never checked.
- Training data of the checkpoint is undocumented; AGPL-3.0 applies to Ultralytics fine-tunes.
- Recommended next step (separate approval): fine-tune on a properly licensed CCTV firearm dataset with hard negatives
  (phones, bags, hands) and re-evaluate on held-out cameras.

## Phase 3 · item handling (theft check): what was built (2026-11-30)

| Part | Where |
|---|---|
| Rules (no model weights) | `app/services/detectors/theft.py` |
| Setting `experimental_theft` (off by default), job type `theft_analyse`, own worker | shared service, `worker/handlers.py`, `deploy/docker-compose.yml` (`worker-theft`) |
| Offline check (research only, not part of the app) | `backend/evaluation/theft_check.py` |
| UI: same experimental tab; decisions Suspected theft / Not theft / Uncertain / Insufficient footage; close-up crop of the person | `frontend/src/api/detectors.ts`, `pages/ExperimentalDetections.tsx` |
| Tests (3, including a synthetic video with known movement) | `backend/tests/test_experimental_theft.py` |

**What it does, honestly named.** It does not recognise theft. It points out *item-handling episodes*: a tracked
person whose feet stay within 0.6 × body height for at least 8 s while the upper 60% of their box keeps changing
(median frame difference ≥ 0.03 and ≥ 1.5 × the lower body). Supporting signs: left the view within 15 s; dark scene.
The score is the number of signs met. OPear VideoMAE is not in the application (a test checks the code cannot load
it). A future, commercially compatible classifier would be a separate approved fine-tuning project.

**Engineering note.** The first version measured movement by seeking to each sampled frame, which took 4-9 minutes on
a 3-minute 1080p clip; it now reads the video once for all people (about 7 s). Rules and thresholds unchanged.

### Measured once on held-out public footage (rules fixed beforehand)

The platform's own analysis + these rules on UCF-Crime **test** clips (research use only, never added to the
platform): all 21 Shoplifting test clips (25 annotated incidents, 42 min) and the first 10 of our 30 sampled Normal
test clips (17 min).

| | value |
|---|---|
| Annotated shoplifting incidents overlapped by an episode | **4 of 25 (16%)** |
| Episodes on normal clips | 8 in 0.29 h = **27.6 per hour** |
| Episodes outside the incidents in shoplifting clips | 11 = 15.6 per hour |

On this platform's dev footage (parking lots, a street fight, 12 min): 12 episodes, all people standing at cars or in
groups; local Gemma described the 4 c2test ones as "not interacting with any objects".

### Known limitations

- **Weak.** It misses most shoplifting (quick, hidden or out-of-view concealment; people the tracker loses) and
  flags ordinary browsing, waiting and phone use. Use only as an experimental aid to find "someone handled things
  here"; never as an indicator of theft.
- No store layout: it cannot tell shelves from tills or exits. Per-camera zones (shelf / till / exit) would be the
  most useful rule-based improvement and need site configuration.
- UCF-Crime clips are low-resolution and of unclear licence; numbers on real store CCTV will differ.
- Recommended next step (separate approval): collect and label site footage, then fine-tune an Apache-2.0 video
  backbone (PyTorchVideo X3D-S / SlowFast) on person-centred clips and evaluate on held-out cameras.
