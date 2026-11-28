# Test Results

Run: 2026-11-28, Apple M4 Max, Python 3.12, PostgreSQL 16 (Docker), real YOLOv8n / ByteTrack / ResNet50 on real
CCTV footage (fixtures cut from the reference projects' test videos). Command: `cd backend && .venv/bin/python -m pytest -q`.

**Latest (second session): 51 passed, 0 skipped, 0 failed** — including 4 live-RTSP tests against a real MediaMTX server and 6 evaluation-metric tests. Compose stack checks are recorded in `10-live-cctv-verification.md` / `PROGRESS.md`.

First session: 42 passed, 3 skipped (RTSP), 0 failed. Frontend: `tsc --noEmit` clean, `vite build` succeeds.

(First session) The 3 skipped tests needed a live RTSP server; they now run and pass. Docker Desktop on the build machine routes image pulls through a
proxy that stalled, so the MediaMTX image could not be pulled. They are skipped, not faked. The record/analyse
job paths they cover are exercised by `test_record_and_analyse_jobs_with_simulated_live_source`; only the
RTSP transport and the probe against a real stream remain unverified here.

## Requirement → test mapping

| Requirement | Tests |
|---|---|
| Multiple investigators simultaneously | `test_concurrent_uploads_by_multiple_investigators` (found and fixed a real race in evidence numbering), load test in `05-hardware-and-limitations.md` |
| Case data isolated / unauthorised users cannot access evidence | `test_case_isolation_everywhere`, `test_role_based_access`, `test_person_search_candidates_are_case_scoped`, `test_assistant_never_retrieves_other_cases` |
| Video uploads work; originals unchanged; SHA-256 | `test_upload_hash_immutability_and_custody`, `test_tampering_is_detected` |
| Processing is asynchronous | `analysed` fixture asserts `queued` status before the worker runs |
| AI detection on uploaded footage; tracking stored correctly | `test_detector_tracker_on_real_footage`, `test_analysis_results_stored` |
| Re-ID candidate matching | `test_person_search_candidates_are_case_scoped` |
| RTSP connect / disconnect | `test_probe_connect_and_disconnect` (**skipped — no RTSP server**), simulated source test |
| Timeline timestamps correct | `test_timeline_timestamps_and_corrections`, `test_metadata_start_lock_and_correction` |
| RAG retrieves only authorised case | `test_assistant_never_retrieves_other_cases` |
| Assistant cites actual evidence | `test_assistant_cites_real_records_only`, `test_grounding_verifier_catches_fabrication` |
| Report generation | `test_report_generation_versions_and_pdf` |
| Background failures handled safely | `test_failed_analysis_does_not_corrupt_evidence`, `test_lease_expiry_requeues_and_skip_locked` |
| Backup and restoration | `test_backup_and_restore_round_trip` (+ manual restore of the dev system: 3/3 evidence hashes verified, audit chain intact) |

## Manual end-to-end verification (browser + API, dev deployment)
- Logged in as an investigator; created a case through the UI.
- Uploaded three real CCTV exports through the streaming upload API (two synchronised 1080p cameras, one MPEG-4
  file that needs a browser playback proxy).
- Analysis ran asynchronously in the worker: 18–25 s per 3.6-minute recording.
- Evidence viewer: playback with stored detection overlays, track IDs, confidence and event markers.
- Person search ranked the same cyclist on the second camera first (0.71); an investigator decision was recorded.
- Assistant: all eight example questions from the brief, plus an out-of-scope claim ("was a knife used, who is
  the criminal"), on the real case with the local Ollama `qwen2.5:7b`. Findings were deterministic and cited
  in every case.
  - "Activity near the entrance before the incident" correctly returned *insufficient*: footage starts at
    20:02, after the 19:00–20:00 window.
  - The out-of-scope claim returned *unverifiable* with no supporting events.
  - The grounding verifier caught real LLM errors. One narrative invented a time (20:02:28) that is in no
    cited record. Another stated times in an uncited sentence. The UI shows these as warnings next to the
    AI text.
- A versioned PDF report was generated and reviewed.

Issues found by this manual pass and fixed:
- Rule-based events were labelled "observed" (an overclaim). They are now labelled "rule_based".
- `events.certainty` was too short for `investigator_reported`. Fixed by migration 0003, with a regression test.
- Unrelated events were listed as "supporting" for unanswerable claims.
- Negated allegation terms and bulleted lists triggered false grounding warnings.
- **An unbounded LLM call ran for many minutes on a 32-record chronology and outlived the session idle
  timeout.** The narrative now gets at most 30 records and 400 output tokens, with a hard 90 s deadline. The
  deterministic answer is always returned.
- The registered-camera label was missing on upload.
- The report's evidence-number column wrapped, and the report did not state its timezone.

## Per-test results
| Status | Test |
|---|---|
| PASSED | test_ai_engine.py::test_running_fires_on_sustained_fast_motion_only |
| PASSED | test_ai_engine.py::test_running_ignores_single_jitter_spike |
| PASSED | test_ai_engine.py::test_fall_requires_upright_to_horizontal_transition |
| PASSED | test_ai_engine.py::test_altercation_needs_close_oscillating_relative_motion |
| PASSED | test_ai_engine.py::test_loitering_line_and_occupancy |
| PASSED | test_ai_engine.py::test_video_probe_and_time_sampling |
| PASSED | test_ai_engine.py::test_appearance_histogram_fallback_is_normalised |
| PASSED | test_ai_engine.py::test_detector_tracker_on_real_footage |
| PASSED | test_auth_security.py::test_login_sets_httponly_cookie_and_returns_csrf |
| PASSED | test_auth_security.py::test_bad_password_rejected_and_unauthenticated_blocked |
| PASSED | test_auth_security.py::test_lockout_after_repeated_failures |
| PASSED | test_auth_security.py::test_csrf_required_for_state_changes |
| PASSED | test_auth_security.py::test_logout_revokes_session |
| PASSED | test_auth_security.py::test_passwords_hashed_with_argon2 |
| PASSED | test_auth_security.py::test_must_change_password_blocks_api |
| PASSED | test_auth_security.py::test_role_based_access |
| PASSED | test_auth_security.py::test_security_headers |
| PASSED | test_backup_restore.py::test_backup_and_restore_round_trip |
| PASSED | test_cases_evidence.py::test_case_lifecycle_and_members |
| PASSED | test_cases_evidence.py::test_upload_hash_immutability_and_custody |
| PASSED | test_cases_evidence.py::test_tampering_is_detected |
| PASSED | test_cases_evidence.py::test_rejects_disallowed_types_and_empty |
| PASSED | test_cases_evidence.py::test_undecodable_video_is_kept_and_flagged |
| PASSED | test_cases_evidence.py::test_case_isolation_everywhere |
| PASSED | test_cases_evidence.py::test_concurrent_uploads_by_multiple_investigators |
| PASSED | test_cases_evidence.py::test_metadata_start_lock_and_correction |
| PASSED | test_cases_evidence.py::test_investigator_reported_event |
| PASSED | test_jobs_audit_assistant.py::test_failed_analysis_does_not_corrupt_evidence |
| PASSED | test_jobs_audit_assistant.py::test_lease_expiry_requeues_and_skip_locked |
| PASSED | test_jobs_audit_assistant.py::test_audit_chain_verifies_and_db_blocks_tampering |
| PASSED | test_jobs_audit_assistant.py::test_assistant_never_retrieves_other_cases |
| PASSED | test_jobs_audit_assistant.py::test_grounding_verifier_catches_fabrication |
| PASSED | test_jobs_audit_assistant.py::test_external_llm_requires_explicit_admin_opt_in |
| PASSED | test_jobs_audit_assistant.py::test_grounding_allows_negated_allegation_terms |
| PASSED | test_pipeline_e2e.py::test_analysis_results_stored |
| PASSED | test_pipeline_e2e.py::test_timeline_timestamps_and_corrections |
| PASSED | test_pipeline_e2e.py::test_event_review_workflow |
| PASSED | test_pipeline_e2e.py::test_person_search_candidates_are_case_scoped |
| PASSED | test_pipeline_e2e.py::test_clip_extraction_preserves_source_and_traces_provenance |
| PASSED | test_pipeline_e2e.py::test_assistant_cites_real_records_only |
| PASSED | test_pipeline_e2e.py::test_report_generation_versions_and_pdf |
| PASSED | test_rtsp.py::test_record_and_analyse_jobs_with_simulated_live_source |
| SKIPPED [1] | test_rtsp.py:45: no RTSP server at rtsp://127.0.0.1:58554 |
| SKIPPED [1] | test_rtsp.py:60: no RTSP server at rtsp://127.0.0.1:58554 |
| SKIPPED [1] | test_rtsp.py:80: no RTSP server at rtsp://127.0.0.1:58554 |
