# Implementation Plans: Retention/Disposal, Report Approval, 2FA, Active Directory

Each plan below is independent and can ship separately. All four follow the existing patterns:
- Alembic migration.
- Server-side enforcement in `app/security/deps.py`-style dependencies.
- Hash-chained audit entries.
- Tests on PostgreSQL.

Order recommended for risk reduction: **2FA → AD → Report approval → Retention/Disposal.**

---

## A. Evidence retention and disposal

**Goal.** Evidence is kept for a legally defined period and then disposed of only through an authorised,
two-person, fully audited process. Holds override everything. Nothing is ever silently deleted.

**Policy model** (configurable; values come from the department's records schedule, not from us):

| Table | Key fields |
|---|---|
| `retention_policies` | id, name, applies_to (case category / offence class), retain_days_after_closure, review_required, legal_basis |
| `cases` (+cols) | category, retention_policy_id, closed_at, retention_due_at (computed), legal_hold (bool), legal_hold_reason, legal_hold_set_by |
| `disposal_requests` | id, case_id, scope (whole case / listed evidence), requested_by, requested_at, reason, status (requested → approved → executed / rejected / cancelled), approved_by (≠ requested_by), approved_at, executed_at, certificate_sha256 |
| `disposal_items` | request_id, evidence_id, sha256_before, storage_keys_removed, result |

**Rules.**
1. `retention_due_at` = `closed_at` + the policy period. Reopening a case clears it.
2. A legal hold blocks every request: case-level or evidence-level, with a reason, settable by a lead or supervisor.
3. Disposal needs a **request by the case lead** and **approval by a different supervisor/admin**.
   Self-approval is blocked server-side.
4. Execution is a worker job:
   1. Re-verify each hash.
   2. Write a **disposal certificate** PDF listing case number, evidence numbers, hashes, authorities and
      timestamps. Store it outside the disposed set (`retained/certificates/`).
   3. Securely delete originals, derived clips, thumbnails and embeddings. Deletion is crypto-shredding
      when the volume is per-case encrypted; otherwise unlink plus filesystem-level guarantees.
   4. Mark DB rows `disposed_at`, keeping metadata, hashes and the custody log. Rows are tombstoned, not deleted.
5. The audit log and custody log are **never** disposed. They are append-only by trigger.
6. Backups: disposal is recorded in the ledger. Restore tooling refuses to restore disposed evidence
   unless a documented override is supplied. Backup rotation must expire copies within the stated window.

**API.**
- `GET /api/retention/due`
- `POST /api/cases/{id}/legal-hold`
- `DELETE /api/cases/{id}/legal-hold`
- `POST /api/cases/{id}/disposal-requests`
- `POST /api/disposal-requests/{id}/approve|reject|cancel`
- `GET /api/disposal-requests/{id}/certificate`

**UI.** An admin "Retention" queue showing cases due, holds, pending approvals and certificates; and a case
banner when disposal is pending.

**Tests.**
- Holds block disposal; self-approval is refused.
- Hash re-verification runs before delete.
- The certificate lists every item.
- Custody and audit logs survive.
- Disposed evidence returns 410 Gone with certificate reference.
- A restore of a pre-disposal backup flags the conflict.

**Dependencies / open questions.** The department's retention schedule and offence categories; legal sign-off on the secure-deletion method.

**Effort.** About 5–7 days.

---

## B. Supervisor approval of reports

**Goal.** A report version can be marked *final* only after a reviewer or supervisor who did not author it
approves it. The approved version, and its PDF hash, become immutable and citable.

**Model.** Add to `report_versions`:
- `status` (draft → submitted → approved / changes_requested / withdrawn)
- `submitted_by`, `submitted_at`
- `reviewed_by`, `reviewed_at`, `review_comment`
- `approval_signature` (HMAC over pdf_sha256 + reviewer id + timestamp, keyed by a server signing key)

**Rules.**
1. Only `lead`/`investigator` can submit.
2. Only case `reviewer`/`lead` members holding the global `supervisor` role can approve, and the approver
   must not be the submitter.
3. An approved version is immutable: a DB trigger rejects UPDATEs to content, pdf_key and pdf_sha256 once
   status = approved.
4. A new version is needed after any change.
5. An approved PDF gets an approval page stamped in: approver name/badge, time, signature hash and
   "AI-generated sections reviewed: yes/no". The stamped PDF is a **new** derived file with its own hash;
   the draft stays as it was.
6. Exporting a non-approved version watermarks it "DRAFT – NOT APPROVED".
7. Case status `pending_review → closed` requires an approved final report (configurable).

**API.**
- `POST /api/report-versions/{id}/submit|approve|request-changes|withdraw`
- `GET /api/report-versions/{id}/review-history`

**UI.**
- A "Submit for approval" button.
- A reviewer queue on the dashboard.
- A side-by-side diff of report content between versions, using the JSON content snapshot.

**Tests.**
- Self-approval is refused.
- Non-supervisors are refused.
- An approved version is immutable at the DB level.
- The watermark appears on drafts.
- Closure is blocked without approval.
- The signature verifies.

**Effort.** About 3–4 days.

---

## C. Two-factor authentication (TOTP, offline-capable)

**Goal.** A second factor for every account, mandatory for admins and supervisors. It works on an
air-gapped LAN, with no SMS or cloud services.

**Choice.** TOTP (RFC 6238), using standard authenticator apps or hardware TOTP tokens. FIDO2/WebAuthn
security keys come as phase 2: strongest and phishing-resistant, and they work offline too, but need key
procurement.

**Model.**
- `user_mfa`: user_id, totp_secret_encrypted (Fernet, key derived from `PIP_SECRET_KEY`, or a dedicated
  `PIP_MFA_KEY`), confirmed_at, last_used_step (replay protection).
- `mfa_recovery_codes`: user_id, code_hash (Argon2), used_at.
- `sessions` (+col): `mfa_verified_at`.

**Flow.**
1. The password succeeds: if MFA is enrolled, return `{"mfa_required": true}` with a short-lived
   **pre-auth** token, not a full session.
2. `POST /api/auth/mfa/verify` with the code: create the session.
3. Enrolment: `POST /api/auth/mfa/enroll` returns the secret and an otpauth URI; the QR code is rendered
   client-side. Confirm with the first code. Show 10 one-time recovery codes once.
4. Policy setting `mfa_required_roles` (default: admin, supervisor; recommended: all). Users in those roles
   without MFA can only reach the enrolment page.
5. Admin reset of a user's MFA: allowed, audited, revokes all of that user's sessions and forces
   re-enrolment. The admin cannot reset their own MFA (needs a second admin).
6. Replay and brute force:
   - Accept the ±1 time step.
   - Reject a reused step.
   - Lock MFA after 5 failures (same lockout as passwords).
7. Step-up: require a fresh MFA (< 10 min) for sensitive actions:
   - evidence disposal approval;
   - external-LLM enablement;
   - user role changes;
   - report approval.

**Dependencies.** `pyotp` (MIT). Server clock must be NTP-synchronised, which is documented in the deployment guide.

**Tests.**
- Login without a code gives no session.
- A wrong code fails; a replayed code fails.
- A recovery code works once.
- A role-enforced user is blocked until enrolled.
- Step-up is required on sensitive endpoints.
- Admin reset revokes sessions.

**Effort.** About 3 days (TOTP); 3–4 more for WebAuthn.

---

## D. Active Directory / LDAP integration

**Goal.** Investigators sign in with department AD credentials. Account lifecycle (leavers, transfers)
follows AD. Case-level permissions stay inside the platform.

**Choice.** LDAPS bind against domain controllers.
- Kerberos/SPNEGO SSO is phase 2: it needs a domain-joined host and keytab.
- If the department runs AD FS / Entra ID on-prem, OIDC is the cleaner alternative. Decide with department IT.

**Design.**
1. Config: `PIP_LDAP_URL` (ldaps://dc1,ldaps://dc2), `PIP_LDAP_CA_FILE`, `PIP_LDAP_BIND_DN` and secret
   (service account, read-only), `PIP_LDAP_USER_BASE`, `PIP_LDAP_USER_FILTER`
   (`(&(sAMAccountName={u})(objectClass=user))`), and group DN mapping:
   - `PIP-Admins` → admin
   - `PIP-Supervisors` → supervisor
   - `PIP-Investigators` → investigator
2. Login:
   1. Look up the user DN with the service account.
   2. Bind as the user with the supplied password, over **LDAPS only**, with certificate validation.
   3. Read `memberOf` (nested groups via `LDAP_MATCHING_RULE_IN_CHAIN`) and `userAccountControl` (disabled flag).
   4. Upsert the local `users` row: `auth_source='ldap'`, `external_id=objectGUID`, name/badge from AD
      attributes, role from groups. Password hash unused.
   5. Then MFA (plan C) unless AD-side MFA is enforced via AD FS.
3. Local break-glass admin accounts remain, with MFA mandatory and alerts on use.
4. A nightly sync job:
   - deactivates local users who are disabled in AD or removed from all PIP groups, and revokes their sessions;
   - logs role changes in the audit log.
5. Case memberships are not derived from AD. They are case-level decisions and stay in the platform.
   A deactivated user's memberships remain for history.
6. Security:
   - No anonymous binds.
   - Bind failures are rate-limited by the same lockout.
   - The service account password is in the environment/secret store, never in the DB.
   - Prevent LDAP injection by escaping filter values.

**Dependencies.**
- `ldap3` (LGPL; check licence acceptability) or `python-ldap`.
- Department IT: service account, groups, CA certificate, firewall from server to DCs on 636/tcp.

**Tests.**
- Run against a containerised OpenLDAP/Samba-AD test directory: bind success/failure, disabled account,
  group-to-role mapping, nested groups, injection characters in the username, a sync deactivating a
  removed user, and fallback to break-glass.
- Then a staging test against the real AD.

**Effort.** About 4–5 days plus department IT lead time.
