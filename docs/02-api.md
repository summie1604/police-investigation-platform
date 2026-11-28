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
| GET | `/api/users/directory` | Minimal list of active users (for assigning investigators to cases). |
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
| POST | `/api/cases/{case_id}/evidence` | Raw streaming upload: body = file bytes, `X-Filename` = URL-encoded original filename. |
| GET | `/api/cases/{case_id}/evidence` | List Evidence |
| GET | `/api/evidence` | Evidence across every case the user is a member of (never other cases). |
| GET | `/api/evidence/{evidence_id}` | Get Evidence |
| GET | `/api/evidence/{evidence_id}/content` | Content |
| GET | `/api/recordings/{recording_id}/playback` | Browser-playable video: the original if it is already H.264/MP4, else the derived proxy. |
| POST | `/api/evidence/{evidence_id}/verify` | Verify |
| GET | `/api/evidence/{evidence_id}/custody` | Custody Log |
| POST | `/api/evidence/{evidence_id}/transfer` | Transfer |
| PATCH | `/api/evidence/{evidence_id}/metadata` | Descriptive metadata only. The file, hash, size and original filename can never be changed. |
| GET | `/api/recordings/{recording_id}` | Get Recording |
| GET | `/api/recordings/{recording_id}/timestamp-corrections` | Corrections |
| POST | `/api/recordings/{recording_id}/timestamp-corrections` | Record an investigator-approved clock offset. The original reported time is preserved. |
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
| GET | `/api/recordings/{recording_id}/overlay` | Bounding boxes for a media-time window (for drawing detection overlays on the player). |
| GET | `/api/cases/{case_id}/events` | Case Events |
| POST | `/api/cases/{case_id}/events` | An investigator-reported event (observed by a human in the footage). |
| POST | `/api/events/{event_id}/review` | Review Event |
| GET | `/api/events/{event_id}/reviews` | Event Reviews |
| GET | `/api/cases/{case_id}/timeline` | Timeline |
| GET | `/api/cases/{case_id}/coverage` | Coverage |
| POST | `/api/tracks/{track_id}/similar` | Similar |
| POST | `/api/reid-candidates/{candidate_id}/decision` | Reid Decision |
| GET | `/api/cases/{case_id}/person-matches` | Person Matches |

## cameras

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/cameras` | List Cameras |
| POST | `/api/cameras` | Create Camera |
| GET | `/api/cameras/registry` | All registered cameras (names/locations only) so investigators can link one to a case. |
| PATCH | `/api/cameras/{camera_id}` | Update Camera |
| POST | `/api/cameras/{camera_id}/probe` | Connect to the RTSP stream, read one frame, disconnect. Updates connection status. |
| POST | `/api/cameras/{camera_id}/live-token` | Live Token |
| POST | `/api/mediamtx/auth` | HTTP auth hook called by MediaMTX for every read/publish/API request (authMethod: http). |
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
| POST | `/api/reports/{report_id}/versions` | Snapshot the case into a new immutable report version and render its PDF. |
| GET | `/api/report-versions/{version_id}` | Get Version |
| GET | `/api/report-versions/{version_id}/pdf` | Export Pdf |

## admin

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/dashboard` | Dashboard |
| GET | `/api/audit` | Audit Log |
| POST | `/api/audit/verify` | Audit Verify |
| GET | `/api/settings` | Get Settings  |
| PUT | `/api/settings/{key}` | Put Setting |

## other

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health |
