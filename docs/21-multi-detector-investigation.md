# 21 · One investigation across every detection capability

Status: implemented and validated 2026-11-30. Nothing committed.

## Why the platform looked fight-only

These are pipeline and UI problems; no model was at fault.

1. **Upload ran nothing.** Ingest only probed the file. The detection-and-tracking analysis (YOLOv8, ByteTrack, appearance features, and the rule-based events) ran only if someone found "Queue analysis" in the third tab.
2. **The default tab was fight-only.** A recording opened on "Fight investigation". Its empty state offered "Run fight detection", which queues X3D-M alone, because X3D-M does not need tracks. So the usual path ran one detector and reported "X3D-M did not react strongly enough… to any part of this recording", which reads like a verdict on the whole recording.
3. **Other results lived elsewhere.** Rule events were on "People, objects & other detections". The experimental detectors were on their own tab, shown only while one was switched on. Nothing listed which capabilities had checked the footage.
4. **The summaries were partial.**
   - The case assistant saw rule events and tracks, but not X3D-M incidents or experimental-detector results.
   - It answered "fight" questions from the rule-based altercation heuristic, which the platform deliberately does not use for fights.
   - It called guns "undetectable" even while the firearm detector was switched on.
   - The case report listed only rule events.
   - The Detection Analysis Report is X3D-M-specific by design and stays that way.

## Detector inventory (what exists and what runs)

| Capability | Implementation | Runs when | Default |
|---|---|---|---|
| Person and vehicle detection | YOLOv8s (COCO: person, vehicles, bags, phone, umbrella) | Detection-and-tracking analysis | on |
| Tracking and re-identification | ByteTrack, plus appearance features for person search (similarity only) | Same analysis | on |
| Running, falls, loitering | Rules on tracks | Same analysis, if selected (default: all three) | on |
| Line crossing, occupancy limit | Rules on tracks | Same analysis, only with lines or a limit configured | not configured |
| Altercation heuristic | Rule on tracks | Same analysis | **Not used for fights**: hidden in the UI, and now also excluded from the assistant and case report |
| Fight detection | X3D-M (isolated venv, own worker) | Now starts directly with the investigation; still also follows analysis | on |
| AI Detection Analyst | Explains X3D-M's weaknesses; never detects | After X3D-M | on |
| ~~Vehicle break-in~~ | **Removed 2026-11-30** (docs/22) | — | — |
| Firearm detection | PAWS YOLOv8 on person crops (own worker) | After analysis, if switched on | off |
| Item handling (theft check) | Rules and movement measurement (own worker) | After analysis, if switched on | off |
| Live cameras | Same detector and rules on an RTSP stream (`analyse_camera`) | Started per camera | unchanged |

**Not implemented** (shown as "Not available in this platform"):
- knives and other non-firearm weapons;
- area-based intrusion;
- theft as such;
- abandoned objects;
- vandalism and arson;
- licence-plate reading;
- face recognition or identity, which is not provided by design.

No models were added or downloaded.

## What changed

**Backend**
- **`app/services/investigation_overview.py`** (new) builds one read-only view per recording from stored results only. It covers:
  - 12 capability rows, each with one status from this set: `found`, `none`, `queued`, `running`, `waiting`, `not_run`, `not_requested`, `not_configured`, `not_enabled`, `unavailable`, `failed`;
  - a single timeline merging rule events, X3D-M incidents and experimental-detector episodes;
  - "moments", meaning stretches where two or more capabilities produced results at the same time, plus track numbers shared across capabilities;
  - a deterministic plain-language summary with caveats.

  How it treats each case:
  - **Switched-off detectors** are never counted as checked, and their earlier results are not presented.
  - **Failed attempts** keep their error message and make the investigation "Completed with failures".
  - **"None"** is worded as "Checked: nothing qualifying", never "nothing happened".
- **`GET /api/recordings/{id}/investigation`** returns that view.
- **`POST /api/recordings/{id}/investigation/run`** starts every enabled capability that has not processed the footage:
  - detection and tracking, plus X3D-M straight away and independently, so X3D-M runs even if tracking fails;
  - the experimental detectors after tracking (unchanged).
  - Completed results are never re-run.
- **Upload starts the investigation automatically.** This uses the new admin setting `auto_investigate` (`{enabled: bool}`, default on). It never fails the upload. Tests switch it off in `conftest.py` so existing tests keep their explicit flow; one test covers it switched on.
- **Case assistant** (`app/assistant/records.py`, `engine.py`):
  - It gains "detection" records (`[D…]`). These are X3D-M incidents and results from switched-on experimental detectors, each written as "MODEL PREDICTION by …" with its review state.
  - Fight questions are answered from X3D-M, not the altercation heuristic.
  - Gun questions are answerable only while the firearm detector is on. Knives stay unverifiable.
  - Theft stays unverifiable; item-handling results are listed only as observations.
- **Case report** (`app/reports/builder.py`):
  - New section 5a, "Detector coverage and model predictions": per recording, each capability's status and finding, plus the model predictions.
  - The list of categories that are not available.
  - Limitations for X3D-M and the experimental detectors.
  - The altercation heuristic is excluded from the event table.

**Frontend**
- **New default tab, "Investigation results"** (`pages/InvestigationResults.tsx`, `api/investigation.ts`):
  - overall status, the counts and the summary;
  - a "Start investigation" button when something has not run;
  - the player;
  - "Results from different capabilities at the same time";
  - every result in time order, each with a frame, source, review state, score and track numbers, Play, and "Review in its tab", and filterable by source;
  - "What checked this footage", one row per capability;
  - "Not available in this platform";
  - how to read the results.

  Status colours: "Checked: nothing qualifying" is deliberately neutral, never green.
- **"Fight investigation" is renamed "Fight detection".** Its empty message now says it covers fights only and points to Investigation results. Breadcrumbs from the incident and report pages open that tab.
- X3D-M itself, its thresholds, its tables and its review workflow are unchanged.

## Verification (2026-11-30)

- **Backend:** 104 passed, 0 skipped. That is the previous 96 plus 8 in `tests/test_investigation_overview.py`, and it includes the 4 live-RTSP camera tests. The new tests cover:
  - not started, with nothing claimed;
  - every capability reported, with X3D-M and rule results both in the timeline;
  - a switched-off detector not counted as checked;
  - a failed detector visible with its reason;
  - the start action, which never queues anything twice;
  - automatic start on upload;
  - fight and gun questions in the assistant;
  - report coverage and the PDF.
- **Frontend:** builds.
- **Browser (dev):**
  - An uploaded sample clip (`cam1_20s.mp4`) started analysis, X3D-M and the three experimental detectors on its own, and showed "In progress" with live progress, then "Completed": 10 of 12 capabilities checked, plus one item-handling episode.
  - The firearm detector switched off showed as "Did not check this footage".
  - The demo clips show results from fight, vehicle, firearm and item-handling side by side, with overlaps flagged.
  - No horizontal overflow at 375 px.
  - The Fight detection tab, Live Cameras page and case assistant work.
- **Not verified:** a real department camera (no stream available here); the live-camera path is covered by the RTSP tests against a local MediaMTX.
