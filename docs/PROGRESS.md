# Implementation Progress and Verification Status

Last updated: 2026-11-29 (fight investigation redesign: X3D-M only, AI Detection Analyst, investigator feedback, doc 19).

> **The platform is NOT production-ready.** Live CCTV has not yet been tested against real department
> cameras. AI accuracy has not been measured on department footage. Access control and evidence
> integrity have passed automated and stack-level tests, but have not had an independent security
> review or penetration test.

## Status legend

| Status | Meaning |
|---|---|
| **Verified** | Implemented and tested end to end, with automated tests plus a manual or stack-level check where relevant |
| **Tested** | Implemented and covered by automated tests; not yet exercised in the deployed stack or with real infrastructure |
| **Partial** | Some paths tested, others not (details given) |
| **Unverified** | Implemented, but not yet tested in the conditions that matter |
| **Not implemented** | Planned only (see `09-implementation-plans.md`) |

## Feature status

### Security and access control

| Feature | Status | Evidence |
|---|---|---|
| Argon2id passwords, policy, forced change, lockout | Verified | `test_auth_security.py`; Compose stack login and change flow |
| Server-side sessions, HttpOnly/SameSite cookies, logout revocation, idle/absolute timeouts | Tested | Timeouts unit-checked indirectly (an LLM call exceeding the idle timeout produced a real 401) |
| CSRF on all state changes | Verified | test + stack |
| Global roles; admin has no implicit case access | Verified | test + stack (an unlinked camera is hidden from an investigator) |
| Case isolation (404 for non-members) across 13+ endpoints, assistant and person search | Tested | `test_case_isolation_everywhere`, `test_assistant_never_retrieves_other_cases` |
| TLS, HSTS, CSP, frame-deny, HTTP→HTTPS, API docs off in production | Verified | Compose stack checks 2.1–2.3 |
| Independent security review / penetration test | **Not done** | Required before production |
| MFA, Active Directory | Not implemented | Plans C and D |

### Evidence integrity

| Feature | Status | Evidence |
|---|---|---|
| Streaming SHA-256, read-only originals, no path traversal, type/size validation | Verified | tests + dev and stack uploads |
| Tamper detection (re-verify), custody log, transfers, metadata history | Verified | `test_tampering_is_detected`; custody shown in UI and after restore |
| Hash-chained audit log; DB triggers make logs append-only | Verified | test (including a superuser bypassing the trigger, which is still detected); chain intact after a stack restore |
| Derived clips traceable to source and time range | Verified | e2e test + dev |
| Backup / restore with hash verification; refuses to overwrite | Verified | automated test; manual dev restore; **full Compose disaster-recovery cycle** |
| Retention / disposal workflow | Not implemented | Plan A |

### Video and AI

| Feature | Status | Evidence |
|---|---|---|
| Upload ingestion, probe, playback proxy, recording start/corrections | Verified | tests + dev UI |
| Asynchronous job queue, crash re-queue, failure rollback | Tested | Unit tests. Worker-restart re-queue was not exercised on the stack (5-min lease) |
| YOLOv8 detection, ByteTrack tracking, overlays | Verified (functionally) | Real footage, tests, UI. **Accuracy unmeasured on department footage** |
| ResNet50 appearance candidates + investigator decisions | Verified (functionally) | Real two-camera footage. **Accuracy unmeasured**; see `08-reid-osnet-evaluation.md` |
| Running / fall / altercation heuristics | Partial | Logic tests pass. Reference precision/recall for running was 0/0. **Altercation missed both visible fights in validation sample 1** (exploratory, no verified labels; `14-pune-street-fight-validation-report.md`) |
| Loitering / line / occupancy rules | Tested | Logic tests; loitering seen on real footage |
| AI accuracy evaluation tooling | Tested | `evaluation/` scorer verified against hand-computed answers; runner plumbing run; test-split safeguards tested |
| **AI accuracy on department footage** | **Unverified** | Needs labelled footage (`07-ai-evaluation-framework.md`) |
| MoViNet altercation scores | **Removed** (2026-11-29) | Deleted from the codebase at the user's request; its stored predictions are kept untouched in the database (doc 19). |
| Fight investigation workspace, incident viewer, investigator decisions and missed-fight reports (append-only labels, evaluation dataset export) | Tested (integration) / browser-checked | doc 19; `tests/test_fight_review.py` |
| AI Detection Analyst (measured footage checks only; never detects fights) | Tested (integration) / **Unvalidated** | doc 19; thresholds fixed, not tuned on any clip. Its optional Gemma vision descriptions were switched off on 2026-12-01 (docs/23 §0); the setting refuses them. |
| Second-stage **firearm** verification by local `gemma4:26b` (the only use of that model; fight and item handling are never sent to it) | Tested (integration) / evaluated / **Not reliable enough to act on** | docs/23. Mock Attack: 0 of 30 real guns corroborated, 2 of 30 false alarms removed. Two gun-free UCF clips: 7 of 7 false alarms "insufficient evidence". Shown as a note only. |
| AI Detection Analysis dashboard and Detection Analysis Report (PDF/JSON) | Tested / browser-checked | doc 19; no accuracy metrics without a labelled test set |
| Fight evaluation tool (X3D-M vs rule-based baseline; latency, FP/hour, score distributions, AUC) | Tested (helpers and guards) | `evaluation/altercation_compare.py`; no labelled footage yet |
| X3D-M violence scores (**EXPERIMENTAL**, restored unchanged from the hotel demo; off by default; isolated env torch 2.14.1 / OpenCV 5.0; own tables) | Tested (reproduction + integration) / **Unvalidated (accuracy)** / **licence not cleared** | 13 tests; `video171` reproduces the October scan within 0.05; on Pune it flags fight A's onset with 0 FP and misses B (docs 17, 18) |

### Live CCTV

| Feature | Status | Evidence |
|---|---|---|
| RTSP probe, recording to evidence, live analysis (direct RTSP) | Tested | `test_rtsp.py`: 4/4 against a real MediaMTX RTSP server |
| Same, through the deployed gateway (MediaMTX in Compose, internal credentials, auth hook) | Verified (simulated camera) | Stack checks 2.4, 2.9, 2.11 |
| Live-view authorisation (HLS + WebRTC/WHEP tokens; forged, missing and wrong-camera tokens denied) | Verified | Stack checks 2.6–2.8; the MediaMTX log confirms the backend hook denied them |
| Stop recording early; camera lost mid-recording keeps the captured part | Verified (simulated camera) | Stack checks 2.10, 2.12 |
| WebRTC media actually playing in a workstation browser | **Unverified** | Blocked: the browser does not trust Caddy's internal CA (deployment step: distribute the CA) |
| Real IP cameras (vendor RTSP quirks, long-GOP codecs, clock drift, load) | **Unverified** | Needs department cameras: Level 3 in `10-live-cctv-verification.md` |

### Investigation features, assistant, reports

| Feature | Status | Evidence |
|---|---|---|
| Event review workflow, manual events, timeline with filters and corrections, coverage gaps, side-by-side compare | Verified | e2e tests + dev UI |
| Case-scoped assistant: deterministic cited findings, intents, unverifiable claims | Verified | tests; all 8 example questions on a real case |
| Local LLM narrative with grounding checks and 90 s deadline | Verified | Real Ollama runs; the verifier caught invented times |
| External LLM gate + data minimisation | Tested | Unit test; not run against a real external provider (by design) |
| Versioned PDF reports, export logging | Verified | test + manual PDF review |
| Supervisor approval of reports | Not implemented | Plan B |

### Deployment

| Item | Status | Evidence |
|---|---|---|
| Docker Compose images build; stack starts; migrations run | Verified | Built and run on Docker Desktop, **linux/arm64**, on 2026-11-28 |
| x86-64 Linux server, NVIDIA GPU (CUDA) worker | **Unverified** | No such hardware available |
| Performance at department scale | **Unverified** | Measured only on an M4 Max dev machine (`05-hardware-and-limitations.md`) |

## Changes in this session

1. Diagnosed the Docker pull failure as a transient stall right after Docker Desktop started; no config change was needed.
   RTSP tests now run (previously skipped).
2. **Fixed: live recordings could contain little or no decodable video** when the camera's keyframe
   interval exceeded the requested duration. Found only by testing against real RTSP.
   - The requested duration is now timed from footage actually written.
   - Recordings are fragmented MP4, so a crash or camera loss keeps the captured part.
   - No keyframe within 30 s fails clearly.
   - A stream that ends early is kept, with a warning.
3. **Fixed: camera probe bypassed the gateway**, which reported deployed cameras as offline. All
   server-side reads now go through MediaMTX.
4. **Fixed: HLS fallback was routed to the wrong MediaMTX port** (now `/live-hls/`).
5. Added the AI evaluation framework (`evaluation/`, doc 07), the OSNet assessment (doc 08), four
   implementation plans (doc 09) and the live-CCTV verification procedure (doc 10).
6. Test footage and model weights are excluded from git; `scripts/make_test_fixtures.sh` regenerates the clips.

## Test totals

- **Backend:** 109 passed, 0 skipped (2026-12-01, with a test that reasonable lighting is not listed as an unmet detector sign). Before that, 108 passed (2026-12-01, after the firearm-only change, docs/23 §0: the verification tests were rewritten around firearm detections, and the item-handling verification test was replaced by one proving fight and item handling are never verified). Before that, 108 passed (2026-12-01; 11 second-stage verification tests added, docs/23). Before that, 97 passed (2026-11-30, after docs/22: the 8 vehicle break-in tests were removed with the detector, and 1 firearm display-threshold test was added). Before that, 104 passed, including 8 multi-detector investigation tests (docs/21). Before that, 96 passed, including 8 vehicle break-in, 6 firearm and 3 item-handling (theft) experimental detector tests (docs/20). Before that, 79 passed (2026-11-29). This includes 4 live-RTSP tests, 6 evaluation-metric tests, 6 comparison-tool tests, 14 X3D-M tests and 8 fight-review / analyst tests. The 19 MoViNet tests were removed with MoViNet.
- **Frontend:** typecheck and build clean.

## Next steps (priority order)

1. Distribute or trust the internal CA on one workstation and confirm WebRTC playback (check 2.8 in a real browser).
2. Level 3 site acceptance on real department cameras.
3. Collect and label the evaluation dataset; run the dev evaluation; freeze the config; run test; publish the accuracy register.
4. Independent security review / penetration test; implement MFA (plan C), then AD (plan D).
5. OSNet A/B (after the licence review); report approval (plan B); retention/disposal (plan A).
6. Trim unused packages (`sentence-transformers`, `transformers`) from `requirements.lock.txt` to slim the image.
