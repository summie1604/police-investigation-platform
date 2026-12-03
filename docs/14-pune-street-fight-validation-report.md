# 14 — Validation sample 1: Pune street-fight video (altercation detector)

| | |
|---|---|
| Date run | 2026-11-29 (IST); platform timestamps are UTC, 2026-11-28 18:59–19:04 |
| Classification | **Exploratory test. Not a formal accuracy evaluation.** |
| Why exploratory | There are no verified ground-truth annotations. The "reference observations" below come from an unverified visual review of the frames by the AI assistant that ran this test. A human must confirm them before they are used as labels. |
| Purpose | Find out whether, and why, the altercation heuristic misses the fight in this footage |
| Platform version | git `40dde24` plus uncommitted dev-only login prefill (no AI code changed) |
| Code or thresholds changed for this test | **None.** Platform defaults were used throughout. Nothing was tuned on this video. |

> **Use of this video in future evaluation.** This video has now been inspected in detail. Under the
> rules in `07-ai-evaluation-framework.md` it may only go into the **dev** split, never the **test**
> split. Any change to the altercation detector motivated by this report must be measured on other,
> independently labelled footage.

---

## 1. Source file

### 1.1 Metadata

| Field | Value |
|---|---|
| Path | `/Users/summie/Downloads/CCTV Footage Of A Street Fight In Pune Maharastra - Pandurang Waghole (1080p).mp4` |
| Size | 59,398,147 bytes |
| File times (macOS) | created 2026-11-27 17:41:29 +0530; modified 17:41:34 +0530 |
| Container | MP4 (`isom`), written by `Lavf62.12.102`, handler "ISO Media file produced by Google Inc." |
| Video | H.264 High, 1920×1080, SAR 1:1, 25 fps CFR, yuv420p bt709, ~2.56 Mb/s |
| Audio | AAC-LC 44.1 kHz stereo (ignored by the platform) |
| Duration | 176.36 s; 4,406 frames |
| Keyframes | Every 5.12 s (128 frames), 35 in total |
| Camera on-screen display | `Camera 05`; clock `04-11-2022 Mon 10:44:52` at media time 0 s |
| Overlays added after recording | `Codestore Technologies` watermark, top right |

### 1.2 Provenance and limitations

- **This is a web download, not an original CCTV export.** The macOS download attributes show it was
  fetched on 2026-11-27 through a third-party YouTube download site. The encoder tags show it was
  re-encoded by Google/YouTube and by FFmpeg.
- The chain of custody before the download is unknown. The full URLs contain access tokens and are not
  recorded here.
- The file is suitable for testing the detector's behaviour. It is not suitable as evidence or for
  formal accuracy claims.
- **The source contains damaged frames.** About 1 s of corrupted, washed-out or blocky picture appears
  at roughly 5.2–6.0 s, 16.2–17.0 s, 78.0–79.0 s, 113.2–114.0 s, about 122.2 s (partial), about
  131 s, about 158 s (partial) and about 166.8 s. They match the scene-change spikes ffmpeg reports at
  5.04, 16.04, 48.04, 78.04, 113.04, 122.04, 131.04 and 166.8 s. They look like transmission or
  recording damage, not editing (see §6).

### 1.3 SHA-256

| When | SHA-256 |
|---|---|
| Before processing (`shasum -a 256`) | `5d1dfd050cfc5427c1a7040c0d560bc014601c339802c188e0dbdf0301c41579` |
| Platform ingest (EV-0001) | `5d1dfd050cfc5427c1a7040c0d560bc014601c339802c188e0dbdf0301c41579` ✔ |
| Platform re-verification of its stored copy (19:03:37Z) | `ok: true`, same hash ✔ |
| Original file after all processing | `5d1dfd050cfc5427c1a7040c0d560bc014601c339802c188e0dbdf0301c41579` ✔. Size and modification time are also unchanged. |

---

## 2. Models and configuration (as run)

| Component | Value |
|---|---|
| Detector | YOLOv8s (COCO), `yolov8s.pt`, SHA-256 `1f47a78bf100391c2a140b7ac73a1caae18c32779be7d310658112f7ac9aa78a` |
| Detector settings | confidence ≥ 0.40, imgsz 640, device `mps` (Apple M4 Max); classes person, bicycle, car, motorcycle, bus, truck, backpack, handbag, suitcase, umbrella, cell phone |
| Production default | The deployed stack defaults to `yolov8m.pt` (SHA-256 `5d4a90cd…4fe5`). The dev server uses `yolov8s` (set in `.devdata/dev.env`). The diagnostic in §5.3 was repeated with `yolov8m` and gave the same outcome. |
| Tracker | ByteTrack (`supervision` 0.29.1): activation 0.45, lost-track buffer 5 s (25 sampled frames), matching 0.8, frame rate 5 |
| Sampling | 5 frames/s analysed out of 25 (every 5th frame) |
| Event analysers | running, fall, altercation, loitering (platform defaults; loitering 60 s, full frame) |
| Altercation heuristic | `ai_engine/events/altercation.py`, a port of NewVis `anomaly_detector.py`, defaults unchanged (table below) |
| Appearance | ResNet50 ImageNet features (not used for events) |
| Libraries | ultralytics 8.4.220, torch 2.15.0 (MPS), opencv 5.1.0, numpy 2.5.5, Python 3.12 |

Altercation heuristic thresholds (all `AltercationConfig` defaults):

| Parameter | Value | Meaning |
|---|---|---|
| `proximity_factor` | 1.6 | Centroid distance must be ≤ 1.6 × average box width |
| `min_samples` | 3 | Both tracks must have at least 3 samples |
| `move_floor` | 0.4 | **Each** person's smoothed speed must be ≥ 0.4 body-heights/s |
| `rel_motion_thresh` | 1.8 | Relative velocity of the pair must be ≥ 1.8 body-heights/s |
| `ema_alpha` | 0.4 | Velocity smoothing (exponential moving average) |
| `streak` / `min_duration_s` | 4 / 2.0 s | All of the above must hold for ≥ 4 consecutive samples and ≥ 2 s |
| `min_flips` | 2 | Relative-velocity direction must reverse at least twice (oscillation) |
| `cooldown_s` | 8.0 | Minimum gap between events for the same pair |

---

## 3. Processing (the platform's real workflow)

All steps went through the platform's HTTP API on the dev server, as user `insp.rao`, in a dedicated
case **VAL/2026/001** ("Exploratory validation: Pune street-fight video"). This keeps the test separate
from investigative cases.

| Step | Result |
|---|---|
| Upload (streaming, hashed on ingest) | EV-0001, hash matches the source; stored read-only |
| Probe | Recording created: 1920×1080, 25 fps, 176.36 s, 4,406 frames. Start time **unknown** (no trustworthy metadata), so the platform shows media time only. |
| Analysis job `76a096bb…` | Succeeded. 882 frames analysed in 16.96 s (52 analysed frames/s); 27 s including queueing |
| Tracks | 154 created; 126 kept (≥ 3 observations); 10,413 observations stored |
| Events | **6**, all `loitering`; **0 altercation, 0 running, 0 fall** |
| Clips (platform clip tool) | 4 derived clips, each linked to the source hash (§7) |
| Custody log | uploaded → probed → analysed → 4 × clip_derived → hash_verified |

---

## 4. What the platform detected (detection timeline)

Media time is seconds from the start of the file. The **OSD** column is the camera's on-screen clock
(see §6).

| # | Type | Media time | OSD (approx.) | Track | Confidence class | Measurements | Assessment |
|---|---|---|---|---|---|---|---|
| 1 | loitering | 0.0 → 60.0 | 10:44:52 → 10:45:52 | T6 | medium (rule) | dwell 60.0 s, full frame | Rule behaved as defined. T6 is a seated diner at the left-hand table. Not related to the fight. |
| 2 | loitering | 13.6 → 73.6 | 10:45:06 → 10:46:06 | T18 | medium (rule) | dwell 60.0 s | **Unreliable.** T18 begins in the fight-A group and has an identity jump at 43.2 s (§8). Its 60 s may join two different people. |
| 3 | loitering | 41.8 → 102.0 | 10:45:34 → 10:46:34 | T39 | medium (rule) | dwell 60.2 s | Rule behaved as defined. A man in a light shirt in the standing group (centre left). In his best crop (66.6 s) his arm is raised toward another man's face, during the argument between the two fights. Not flagged by any rule other than loitering. |
| 4 | loitering | 61.4 → 121.4 | 10:45:53 → 10:46:53 | T57 | medium (rule) | dwell 60.0 s | Rule behaved as defined. A seated man at the left edge. |
| 5 | loitering | 79.0 → 139.0 | 10:46:11 → 10:47:11 | T67 | medium (rule) | dwell 60.0 s | Rule behaved as defined. A man in a white shirt, centre foreground. |
| 6 | loitering | 110.0 → 170.0 | 10:46:42 → 10:47:42 | T104 | medium (rule) | dwell 60.0 s | Rule behaved as defined. A man with a cap and a backpack, left background. |

"Confidence class" for rule events is the rule's fixed label. It is **not** a probability. No
detection-confidence score is attached to events. Track-level detector confidences are stored per
track: for example, mean confidence in fight window A was about 0.63–0.76 per frame.

### Reference observations (unverified visual review; NOT ground truth)

From 1 frame/s contact sheets of every second of 13–46 s, 96–127 s and 140–171 s, plus 1 frame per 4 s
for the rest:

| Segment | Media time | OSD | What the frames appear to show | Platform output |
|---|---|---|---|---|
| **A** | ≈ 13–46 s | 10:45:05–10:45:38 | A man lunges at and grapples with another (14–17 s), followed by blows or shoves with raised arms (18–21 s). A group of about 5–6 then scuffles and pushes in a tight cluster against the shop-front wall (22–45 s). | **Missed.** No altercation event. |
| **B** | ≈ 97–108 s | 10:46:29–10:46:40 | A second confrontation at the wall: a man in dark clothing reaches or strikes toward a person in a red and black top (101–104 s), then a scuffle at the wall (104–107 s) with a bystander in yellow nearby. | **Missed.** No altercation event. |
| C (ambiguous) | ≈ 152–160 s | 10:47:24–10:47:32 | An agitated group gathers at the wall again. Possible pushing; not clearly violent at 1 frame/s. | No event. Cannot be classed as miss or correct rejection without human review. |
| Other | 0–13, 47–96, 109–151, 161–176 s | | Customers seated or standing, groups talking and gesturing. No clear physical violence seen. | No altercation events, so no altercation false positives. |

The video title calls it a "street fight". The scene is actually the open front of a restaurant
facing a street, with seated diners throughout.

---

## 5. Missed detections: why the heuristic did not fire

### 5.1 Representative misses

| Miss | Platform clip (derived evidence) | Representative moments |
|---|---|---|
| Segment A | `83ecb7a6…` media 10.0–48.0 s, sha256 `214dc46f…96ac` | 14 s lunge; 15 s grapple; 19–20 s strike toward the person in red; 24–41 s cluster scuffle at the wall |
| Segment B | `6b52aac7…` media 95.0–110.0 s, sha256 `b70856b3…c95a` | 102–104 s reach or strike at the wall; 104–107 s scuffle |
| Segment C (ambiguous) | `8192434d…` media 150.0–162.0 s, sha256 `7f5f9b24…0ac2` | 153–159 s agitated group |

### 5.2 Diagnostic method

The platform's exact detector, tracker and `AltercationAnalyzer` (unchanged defaults) were replayed
outside the platform. For every person pair in every analysed frame, the script recorded which check
of the heuristic stopped the pair. It was a diagnostic only: no threshold was changed, and its event
output matched the platform's (zero altercation events). The script is kept outside the repository in
the session scratch area, because it is a one-off.

### 5.3 Result: the pairs never get near the motion thresholds

Pair-frames stopped at each check (YOLOv8s; YOLOv8m in brackets):

| Window | 1 not close | 2 track too new | **3 one person "not moving" (< 0.4 bh/s)** | **4 relative motion < 1.8 bh/s** | 5 not sustained | 6 no oscillation | Passed all |
|---|---|---|---|---|---|---|---|
| A 13–46 s | 2,499 [3,741] | 84 [86] | **818 [916]** | 3 [4] | 0 | 0 | **0** |
| B 97–108 s | 3,764 [5,145] | 56 [38] | **782 [839]** | 1 [3] | 0 | 0 | **0** |
| C 152–160 s | 1,885 [2,138] | 22 [20] | **373 [424]** | 1 [3] | 0 | 0 | **0** |

Closest-to-firing pairs (maximum over the window; YOLOv8s):

| Window | Pair | Frames close | Max relative motion (needs 1.8) | Max of the slower person's speed (needs 0.4) |
|---|---|---|---|---|
| A | T3–T5 | 4 | 0.97 | 0.24 |
| A | T18–T20 | 25 | 0.79 | 0.59 |
| B | T77–T79 | 9 | 0.68 | 0.26 |
| B | T18–T67 | 46 | 0.61 | 0.18 |
| C | T6–T67 | 29 | 0.99 | 0.26 |

With YOLOv8m the maxima were 0.95 (A), 1.22 (B) and 1.26 (C), all still below 1.8.

**Interpretation:**
1. **The heuristic measures the wrong signal for this kind of fight.** It uses the movement of each
   person's bounding-box *centre*, smoothed, in body-heights per second. Punches, grabs and shoves move
   arms and torsos; the box centre barely moves. In the cluster scuffle the people are pressed
   together, so their centres move *together*. Relative motion stays below about 1 bh/s, half the
   threshold.
2. **The "both people must be moving" check rejects one-sided assaults.** In A (14–21 s) and B
   (101–104 s) one person is largely stationary while being struck or pushed. The slower person's
   speed rarely reaches 0.4 bh/s.
3. **Sampling and smoothing damp the motion further.** At 5 frames/s with α = 0.4 smoothing, a
   0.2–0.4 s strike lasts 1–2 samples before it is averaged away. This was not tested by changing the
   rate (that would be tuning on this video). It is a hypothesis for dev-set work.
4. **Tracking breaks in exactly these moments** (§8). Fresh track IDs inside the scuffle reset the
   2 s / 4-sample persistence counters, even when the motion checks would pass.
5. **Damaged frames remove about 1 s of detections** at the onset of A (16.2–17.0 s: 2–3 people
   detected instead of 7–10).

The heuristic's own docstring says it is "not a trained fight classifier" and "deliberately
conservative". On this footage it behaves as designed and misses both visible fights.

### 5.4 Earlier "missed a real fight" note

The earlier smoke-test fixture `tests/fixtures/street_25s.mp4` is media time **60–85 s of this same
video** (frame correlation 0.998 at 60.0 s). By the visual review above, that span falls **between**
segments A and B and shows mostly standing and arguing. So the earlier statement "did not fire on a
real 25-second street-fight clip" rested on a clip that largely lacks the fight. This run is the first
test on the actual fight segments, and it confirms the misses.

---

## 6. Timestamp correspondence

| Check | Method | Result |
|---|---|---|
| Platform media time vs original frames | For the 12 longest person tracks, re-cropped the **original** file (sequential decode, no seeking) at the platform's `best_media_t` ± 0.4 s and ± 1.0 s, and correlated the crop with the platform's stored thumbnail | **11/12** match best at offset 0 (correlation 0.63–0.84). T18 was inconclusive (flat scores, about 0.42; the subject is partly hidden against the wall). No time offset was found. |
| Derived clip start and length | Downloaded each clip via the API and compared its frame 0 with the original frame at `media_start` | All 4: correlation **1.000**, duration exactly as requested (38.0 / 15.0 / 12.0 / 8.0 s), file hash matches the platform record. Clips are frame-accurate re-encodes, not keyframe-snapped copies. |
| Camera on-screen clock | Read the OSD at 0, 14, 30, 45, 60, 96, 127 and 175 s | OSD = 10:44:52 + media time, within ±1 s over the whole file. **No gaps or jumps**, so the video appears continuous and unedited despite the damaged frames. |
| Wall-clock time in the platform | Recording `start_source = unknown` | The platform correctly shows media time only. An investigator could enter the OSD start (`10:44:52`) as a timestamp correction. That was **not** done: the camera clock is unverified. |

The OSD date `04-11-2022 Mon` is a Monday only if read as **11 April 2022** (MM-DD-YYYY); 4 November
2022 was a Friday. Either the recorder uses MM-DD-YYYY or its weekday setting is wrong. This has not
been verified.

---

## 7. Extracted clips (all stored as derived evidence in VAL/2026/001)

| Clip id | Media range | Purpose | SHA-256 | Size |
|---|---|---|---|---|
| `83ecb7a6-edfe-439e-88b7-03634b6e430c` | 10.0–48.0 s | Missed fight A | `214dc46ff5d4bde085419a976187653f35e23280f4b33d7ef5ba3381b26e96ac` | 13.3 MB |
| `6b52aac7-ecc8-402a-a61f-7121ed2ce6ed` | 95.0–110.0 s | Missed fight B | `b70856b30d3923fd0649a742335a288bc883499fcd796830c0561496b9d9c95a` | 6.5 MB |
| `8192434d-fdaa-4972-b07c-7b727daf6c96` | 150.0–162.0 s | Ambiguous segment C | `7f5f9b246eb3653e2622474eb2591f4c85b2536319bfb9f1aa3dfe3123690ac2` | 5.7 MB |
| `b3119be5-0617-4e71-83d4-a7847795a788` | 68.0–76.0 s | Moment loitering fired on T18 (73.6 s) | `6e09178ef9ff398b6ac20f219d82756d4e94e013193fb279aebd73fde1d8c8f6` | 3.3 MB |

Every clip records `source_sha256 = 5d1dfd05…1579`.

---

## 8. False positives and tracking observations

### 8.1 False positives

- **Altercation: 0 false positives.** No altercation events at all.
- **Loitering: 6 events.** None is a false *detection* of presence. Each tracked box really was present
  for 60 s. However:
  - Operationally all six are **nuisance alerts**. A restaurant with seated diners will always trigger a
    60 s full-frame loitering rule. That is a configuration issue: use a zone, a longer threshold, or
    turn it off for this camera type.
  - **Event 2 (T18) is unreliable**, because its 60 s dwell spans a probable identity switch.

### 8.2 Tracking

| Observation | Value |
|---|---|
| Person tracks created | 111 (plus 11 motorcycle, 2 bicycle, 1 backpack, 1 cell phone) |
| Person track lifetimes | 48 under 5 s, 47 of 5–30 s, 16 of 30 s or more |
| New person tracks starting inside fight A (13–46 s) | **22**, for roughly 6–8 people involved: heavy fragmentation during the scuffle |
| New person tracks starting inside fight B (97–108 s) | 9 |
| Identity switches (centre jump > 120 px between 0.2 s samples) | **T6**: a seated diner from 0 s; at 151.6–154.6 s it jumps onto a man in red walking past (its thumbnail shows him). **T18**: jumps at 43.2 s inside the scuffle. |
| Mean person detections per analysed frame | 10.8 (yolov8s), 11.8 (yolov8m) |
| Frames with zero detections | 6, at 5.2, 5.4, 78.2, 78.6, 113.2 and 166.8 s (all inside damaged-frame bursts) |
| Detection dropout in damaged frames | 5.2–6.0 s, 16.2–17.0 s, about 78 s and 113.2–114.0 s fall to 0–3 detections; ByteTrack's 5 s buffer re-associates some tracks afterwards |

Track IDs are per-recording labels, not identities. Nothing here identifies any person.

---

## 9. Technical limitations of this test

1. **No verified ground truth.** The fight segments are an AI-assisted visual reading at 1 frame/s,
   which can be wrong about who did what and about exact start and end times. Precision and recall are
   therefore **not** reported.
2. **One video, one camera, one scene type**, overhead and wide angle. Says nothing about other cameras.
3. **Re-encoded web copy** with damaged frames and an added watermark. Real exports may be cleaner, or
   worse.
4. The dev run used YOLOv8s; production defaults to YOLOv8m. Only the altercation diagnostic was
   repeated with YOLOv8m (same outcome); the full platform job was not.
5. Run on Apple MPS. Detections can differ slightly on CUDA or CPU.
6. The diagnostic replays the analyser outside the platform. Its zero-event result matches the
   platform's, but small detection differences between runs are possible.
7. The faces and identities of the people shown are not analysed and must not be. The footage is used
   only to test detector behaviour.

---

## 10. Recommendations for improving altercation detection

These are hypotheses to test on **separate, labelled dev footage**. Do not tune on this video and
then cite this video as a result.

1. **Build the labelled set first** (doc 07): fight and no-fight segments from several cameras,
   including crowded, non-violent scenes (restaurants, queues, markets) to measure false positives per
   camera-hour. Add this video to **dev** only, after a human has annotated it.
2. **Replace centroid motion with limb and pose motion.** Use YOLOv8-pose keypoints and measure wrist
   and elbow speed relative to the torso, and reach toward another person's torso or head. Strikes and
   shoves show up there even when box centres barely move.
3. **Add a group-level "scuffle" signal**: a dense cluster (≥ 3 people within about 1 body-width) with
   high *internal* motion energy (optical-flow magnitude inside the cluster's union box). Today's
   pairwise check cannot see a pile-on.
4. **Drop or relax the "both must move" requirement** for one-sided assaults. Validate that this does
   not flood dev with false positives.
5. **Evaluate a trained action-recognition model** as a second stage on candidate clips, for example
   X3D, SlowFast or VideoMAE fine-tuned on violence datasets such as RWF-2000. Check licences first, as
   with OSNet in doc 08. Keep the output labelled *suspected*.
6. **Sample faster around candidates**: run the altercation check at 10–15 frames/s when a dense
   cluster is detected. Measure the cost.
7. **Handle damaged frames explicitly**: detect corrupt or washed-out frames (sudden loss of edges or
   detections), mark them as coverage gaps on the timeline, and do not age out tracks during them.
8. **Make loitering zone-based by default** for cameras with seating, to remove the nuisance alerts
   seen here.
9. Keep the current heuristic as one input, but do **not** present "no altercation events" as evidence
   that no altercation occurred. The UI and assistant already label heuristic output as *suspected*.
   This test shows its **misses** need the same caveat.

---

## 11. Summary

| | Result |
|---|---|
| Original evidence unchanged | ✔ Hash, size and mtime identical before and after; the platform copy re-verified |
| Platform ingest, analysis and clip workflow | ✔ Worked end to end; custody log complete |
| Timestamps | ✔ Media times match the original; clips frame-accurate; OSD continuous (10:44:52 + t) |
| Altercation detection | ✘ **Missed both visible fights** (A ≈ 13–46 s, B ≈ 97–108 s). 0 events, 0 false positives. Relative motion peaked at about 1.0 bh/s against the 1.8 required. |
| Other events | 6 loitering alerts, all nuisance in this scene; 1 (T18) unreliable due to an identity switch |
| Tracking | Heavy fragmentation in the scuffles (22 new tracks in segment A); 2 identity switches found |
| Status | Exploratory. The altercation heuristic should be treated as **not fit for detecting fights of this kind** until a replacement is validated on labelled data. |
