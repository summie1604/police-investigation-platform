# API Reference

Generated from the OpenAPI schema (`/api/openapi.json`, interactive docs at `/api/docs` in non-production).
All endpoints except `/api/auth/login`, `/api/health` and the internal `/api/mediamtx/auth` hook require a session cookie;
every non-GET request also requires the `X-CSRF-Token` header returned at login. Case-scoped objects return **404** to non-members.

## auth

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/login` | Login |
| POST | `/api/auth/logout` | Logout |
| GET | `/api/auth/me` | Me |
| POST | `/api/auth/change-password` | Change Password |
| GET | `/api/users/directory` | Directory |
| GET | `/api/users` | List Users |
| POST | `/api/users` | Create User |
| PATCH | `/api/users/{user_id}` | Update User |
| GET | `/api/users/{user_id}/activity` | User Activity |

## cases

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/cases` | List Cases |
| POST | `/api/cases` | Create Case |
| GET | `/api/cases/{case_id}` | Get Case |
| PATCH | `/api/cases/{case_id}` | Update Case |
| GET | `/api/cases/{case_id}/members` | Members |
| POST | `/api/cases/{case_id}/members` | Add Member |
| DELETE | `/api/cases/{case_id}/members/{user_id}` | Remove Member |
| GET | `/api/cases/{case_id}/notes` | Notes |
| POST | `/api/cases/{case_id}/notes` | Add Note |
| GET | `/api/cases/{case_id}/history` | History |
| GET | `/api/cases/{case_id}/cameras` | Case Cameras |
| POST | `/api/cases/{case_id}/cameras/{camera_id}` | Link Camera |

## evidence

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/cases/{case_id}/evidence` | Upload |
| GET | `/api/cases/{case_id}/evidence` | List Evidence |
| GET | `/api/evidence` | Evidence Library |
| GET | `/api/evidence/{evidence_id}` | Get Evidence |
| GET | `/api/evidence/{evidence_id}/content` | Content |
| GET | `/api/recordings/{recording_id}/playback` | Playback |
| POST | `/api/evidence/{evidence_id}/verify` | Verify |
| GET | `/api/evidence/{evidence_id}/custody` | Custody Log |
| POST | `/api/evidence/{evidence_id}/transfer` | Transfer |
| PATCH | `/api/evidence/{evidence_id}/metadata` | Update Metadata |
| GET | `/api/recordings/{recording_id}` | Get Recording |
| GET | `/api/recordings/{recording_id}/timestamp-corrections` | Corrections |
| POST | `/api/recordings/{recording_id}/timestamp-corrections` | Add Correction |
| POST | `/api/timestamp-corrections/{correction_id}/revoke` | Revoke Correction |
| POST | `/api/evidence/{evidence_id}/clips` | Create Clip |
| GET | `/api/cases/{case_id}/clips` | List Clips |
| GET | `/api/clips/{clip_id}/content` | Clip Content |

## investigation

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/recordings/{recording_id}/analyse` | Analyse |
| GET | `/api/jobs/{job_id}` | Get Job |
| POST | `/api/jobs/{job_id}/cancel` | Cancel Job |
| GET | `/api/cases/{case_id}/jobs` | Case Jobs |
| GET | `/api/recordings/{recording_id}/tracks` | Tracks |
| GET | `/api/cases/{case_id}/tracks` | Case Tracks |
| GET | `/api/tracks/{track_id}` | Get Track |
| GET | `/api/tracks/{track_id}/thumbnail` | Thumbnail |
| GET | `/api/recordings/{recording_id}/overlay` | Overlay |
| GET | `/api/cases/{case_id}/events` | Case Events |
| POST | `/api/cases/{case_id}/events` | Manual Event |
| POST | `/api/events/{event_id}/review` | Review Event |
| GET | `/api/events/{event_id}/reviews` | Event Reviews |
| GET | `/api/cases/{case_id}/timeline` | Timeline |
| GET | `/api/cases/{case_id}/coverage` | Coverage |
| POST | `/api/tracks/{track_id}/similar` | Similar |
| POST | `/api/reid-candidates/{candidate_id}/decision` | Reid Decision |
| GET | `/api/cases/{case_id}/person-matches` | Person Matches |
| GET | `/api/recordings/{recording_id}/investigation` | Investigation Overview (every capability's status and one timeline; docs/21) |
| POST | `/api/recordings/{recording_id}/investigation/run` | Investigation Run (start every enabled capability not yet run; docs/21) |

## cameras

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/cameras` | List Cameras |
| POST | `/api/cameras` | Create Camera |
| GET | `/api/cameras/registry` | Registry |
| PATCH | `/api/cameras/{camera_id}` | Update Camera |
| POST | `/api/cameras/{camera_id}/probe` | Probe |
| POST | `/api/cameras/{camera_id}/live-token` | Live Token |
| POST | `/api/mediamtx/auth` | Mediamtx Auth |
| POST | `/api/cameras/{camera_id}/recording/start` | Start Recording |
| POST | `/api/cameras/{camera_id}/analysis/start` | Start Analysis |
| POST | `/api/cameras/{camera_id}/{operation}/stop` | Stop |

## assistant

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/cases/{case_id}/assistant/ask` | Ask |
| GET | `/api/cases/{case_id}/assistant/messages` | Messages |
| GET | `/api/assistant/status` | Assistant Status |
| GET | `/api/cases/{case_id}/reports` | List Reports |
| POST | `/api/cases/{case_id}/reports` | Create Report |
| POST | `/api/reports/{report_id}/versions` | New Version |
| GET | `/api/report-versions/{version_id}` | Get Version |
| GET | `/api/report-versions/{version_id}/pdf` | Export Pdf |

## admin

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/dashboard` | Dashboard |
| GET | `/api/audit` | Audit Log |
| POST | `/api/audit/verify` | Audit Verify |
| GET | `/api/settings` | Get Settings  |
| PUT | `/api/settings/{key}` | Put Setting. `verification.categories` accepts only `firearm`. `detection_analyst`, `experimental_weapon` and `experimental_theft` refuse `vision_enabled: true` (422): the local vision model is used only for firearm verification. |

## experimental

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/experimental/x3d/status` | Status |
| POST | `/api/recordings/{recording_id}/experimental/x3d` | Start |
| GET | `/api/recordings/{recording_id}/experimental/x3d/runs` | Runs |
| GET | `/api/experimental/x3d/runs/{run_id}` | Run Detail |
| POST | `/api/experimental/x3d/runs/{run_id}/cancel` | Cancel |
| POST | `/api/experimental/x3d/runs/{run_id}/retry` | Retry |
| GET | `/api/experimental/x3d/runs/{run_id}/comparison` | Compare |

## fight-detection

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/recordings/{recording_id}/fight-detection` | Overview |
| POST | `/api/recordings/{recording_id}/fight-detection/run` | Run Detector |
| POST | `/api/recordings/{recording_id}/fight-detection/reviews` | Review |
| POST | `/api/recordings/{recording_id}/fight-detection/missed` | Report Missed |
| POST | `/api/fight-labels/{label_id}/withdraw` | Withdraw |
| GET | `/api/recordings/{recording_id}/frame` | Frame |
| GET | `/api/recordings/{recording_id}/detection-analysis` | Analysis |
| POST | `/api/recordings/{recording_id}/detection-analysis` | Run Analysis |
| POST | `/api/analyst-findings/{finding_id}/review` | Review Finding |
| GET | `/api/detection-analysis/overview` | Dashboard |
| GET | `/api/detection-analysis/dataset` | Dataset |
| POST | `/api/recordings/{recording_id}/detection-reports` | Make Report |
| GET | `/api/recordings/{recording_id}/detection-reports` | List Reports |
| GET | `/api/detection-reports/{report_id}` | Get Report |
| GET | `/api/detection-reports/{report_id}/pdf` | Report Pdf |
| GET | `/api/detection-reports/{report_id}/json` | Report Json |

## experimental-detectors

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/experimental-detectors` | List Detectors |
| GET | `/api/recordings/{recording_id}/experimental-detectors/{detector}` | Overview |
| POST | `/api/recordings/{recording_id}/experimental-detectors/{detector}/run` | Run |
| POST | `/api/experimental-detectors/{detector}/detections/{detection_id}/reviews` | Review |

## verification

Second-stage **firearm** verification by a local vision model (`gemma4:26b`, docs/23). Firearm detections only: fight (X3D-M) and item-handling detections are never verified. Never changes a detection or a review.

| Method | Path | Summary |
|---|---|---|
| GET | `/api/recordings/{recording_id}/verifications` | Latest visual check per firearm detection of this recording |
| POST | `/api/recordings/{recording_id}/verifications` | Queue firearm checks (optional `category`, which must be `firearm`, any other value is 422; `target_key`; `force` to re-check); 403 when switched off |
| GET | `/api/verifications/{verification_id}/history` | Every check of the same detection, oldest first |
| GET | `/api/verifications/{verification_id}/frames/{n}` | Frame n exactly as the model was shown it (JPEG; nothing enhanced) |

## other

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health |
