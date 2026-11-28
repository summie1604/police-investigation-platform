# Security, Privacy and Evidence Integrity

| Control | Implementation | Verified by |
|---|---|---|
| Password storage | Argon2id (`argon2-cffi` defaults), rehash on login when parameters change | `test_passwords_hashed_with_argon2` |
| Password policy | ≥12 chars, 3 of 4 classes, not containing username; forced change at first login / after reset | `test_must_change_password_blocks_api` |
| Brute force | 5 failures → 15-minute lockout; constant-time verify for unknown users | `test_lockout_after_repeated_failures` |
| Sessions | Server-side; cookie = random 256-bit token, DB stores SHA-256; `HttpOnly; Secure; SameSite=Strict`; 30 min idle / 12 h absolute; revoked on logout, deactivation, password reset | `test_login_sets_httponly_cookie…`, `test_logout_revokes_session` |
| CSRF | Per-session token, required in `X-CSRF-Token` on every non-GET | `test_csrf_required_for_state_changes` |
| Global roles | admin (system only — **no implicit case access**, cannot create cases), investigator, supervisor | `test_role_based_access` |
| Case access | Membership with case role lead/investigator/reviewer/viewer, enforced server-side in one dependency; non-members get 404 | `test_case_isolation_everywhere` (13 endpoints) |
| Evidence files | Opaque server-generated keys; user filenames are metadata only; path resolution confined to the evidence root; originals `chmod 0440`; refuse-to-overwrite; streamed only through authenticated endpoints with `Content-Disposition` and `nosniff` | `test_upload_hash_immutability_and_custody` |
| Upload validation | Extension allowlist (video/image/document), size cap (20 GiB), empty-file rejection, decodability probe (undecodable kept as evidence and flagged, never silently dropped) | `test_rejects_disallowed_types…`, `test_undecodable_video_is_kept…` |
| Integrity | SHA-256 computed while streaming; on-demand and scheduled re-verification; source re-hashed before every derived clip; PDF hash re-checked before each export | `test_tampering_is_detected`, `test_clip_extraction…` |
| Chain of custody | `custody_events` for upload, probe, view, download, verify, mismatch, transfer, metadata change, clip derivation, analysis, live recording (with authorisation reference), report export | e2e tests |
| Audit | Hash-chained `audit_log` (SHA-256 of canonical entry + previous hash), serialised with an advisory lock; PostgreSQL triggers make `audit_log`, `custody_events`, `event_reviews` append-only | `test_audit_chain_verifies_and_db_blocks_tampering` |
| Timestamps | Original/metadata times immutable; investigator start time locks once set; corrections are separate, attributed, revocable rows | `test_metadata_start_lock_and_correction`, `test_timeline_timestamps_and_corrections` |
| Background failures | One transaction per job; failure → rollback, evidence marked failed with message, original untouched, prior results kept; lease expiry re-queues crashed jobs; `SKIP LOCKED` prevents double execution | `test_failed_analysis_does_not_corrupt_evidence`, `test_lease_expiry_requeues_and_skip_locked` |
| Live video | Browser never receives RTSP URLs or credentials; MediaMTX authorises each read via backend hook with a 10-min HMAC token bound to user + camera path; camera URLs encrypted (Fernet, key derived from `PIP_SECRET_KEY`); hook unreachable through the proxy | `test_probe_connect_and_disconnect` (redaction; needs RTSP server) |
| Transport | Caddy TLS (internal CA or department CA), HSTS, strict CSP, `X-Frame-Options: DENY`, no-store on API responses | `test_security_headers` |
| Error handling | Generic 500 body; stack traces only in server logs | — |

## LLM privacy (ADR-006)
- Default provider `auto`: local Ollama if reachable, otherwise deterministic answers only.
- The LLM receives only text of records already retrieved for the authorised case. Never video, images,
  thumbnails or embeddings.
- External provider: requires the server-side URL/key **and** an administrator enabling it with an explicit
  acknowledgement; the UI shows a red banner on the assistant while enabled. Payload is minimised:
  evidence descriptions, filenames and investigator notes are removed (notes only if separately allowed).
  `test_external_llm_requires_explicit_admin_opt_in` verifies the gate and the minimisation.
- Every LLM answer is shown separately, labelled "AI-generated interpretation", with the grounding
  verification result (invented citations, times not in cited records, claim-type mismatches, uncited
  claims, guilt/intent language, identity assertions).

## Known security gaps (future work)
- No MFA / SSO (LDAP/AD) integration yet.
- Evidence encryption at rest relies on the filesystem/volume, not application-level encryption.
- No automated retention/disposal workflow; no legal-hold UI beyond the `retention_hold` flag.
- Rate limiting covers login only (lockout); no global API rate limiting.
- Session listing / remote revocation UI for administrators not built (revocation happens on deactivate/reset).
