"""Background job safety, audit chain integrity, assistant case isolation and grounding checks."""

import hashlib
import os
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from tests.conftest import FIXTURES, new_case, run_worker_until_idle


def test_failed_analysis_does_not_corrupt_evidence(alice, tmp_path, monkeypatch):
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam1_20s.mp4").json()
    rid = ev["recording"]["id"]
    job = alice.post(f"/api/recordings/{rid}/analyse", json={"events": ["loitering"]}).json()

    import worker.handlers as h

    class Boom:
        def __init__(self, *a, **k):
            pass

        def analyze(self, *a, **k):
            raise RuntimeError("simulated GPU out of memory")

    monkeypatch.setattr(h, "VideoAnalyzer", Boom)
    monkeypatch.setattr(h, "models", lambda: (None, None))
    run_worker_until_idle()
    j = alice.get(f"/api/jobs/{job['id']}").json()
    assert j["status"] == "failed" and "simulated GPU" in j["message"] and j["attempts"] == 2  # retried once
    e = alice.get(f"/api/evidence/{ev['id']}").json()
    assert e["processing_status"] == "failed" and e["sha256"] == ev["sha256"]
    assert alice.post(f"/api/evidence/{ev['id']}/verify").json()["ok"] is True
    assert alice.get(f"/api/recordings/{rid}/tracks").json() == []  # no half-written results


def test_lease_expiry_requeues_and_skip_locked(alice):
    from app.db import session_factory
    from app.models import Job
    from app.services import jobs
    db1, db2 = session_factory()(), session_factory()()
    try:
        a = jobs.enqueue(db1, "noop_test", {}, case_id=None, created_by=None)
        b = jobs.enqueue(db1, "noop_test", {}, case_id=None, created_by=None)
        db1.commit()
        j1 = jobs.claim_next(db1, "w1", ["noop_test"])
        j2 = jobs.claim_next(db2, "w2", ["noop_test"])
        assert j1 and j2 and j1.id != j2.id  # two workers never get the same job
        j1.lease_expires_at = j1.started_at - timedelta(seconds=1)  # simulate a crashed worker
        db1.commit()
        assert jobs.requeue_expired(db1) == 1
        assert db1.get(Job, j1.id).status == "queued"
        for j in (j1, j2):
            jobs.finish(db1, db1.get(Job, j.id), jobs.JobStatus.cancelled)
        db1.commit()
    finally:
        db1.close()
        db2.close()


def test_audit_chain_verifies_and_db_blocks_tampering(admin, alice):
    new_case(alice)
    v = admin.post("/api/audit/verify").json()
    assert v["ok"] is True and v["entries_checked"] > 5
    from app.db import get_engine
    with pytest.raises(Exception, match="append-only"):
        with get_engine().begin() as c:
            c.execute(text("UPDATE audit_log SET action='x' WHERE id=(SELECT min(id) FROM audit_log)"))
    # Even a DB superuser who bypasses the trigger is detected by the hash chain.
    with get_engine().begin() as c:
        target, original = c.execute(text("SELECT id, action FROM audit_log ORDER BY id LIMIT 1 OFFSET 2")).one()
        c.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_append_only"))
        c.execute(text("UPDATE audit_log SET action = :a WHERE id = :i"), {"a": original + ".tampered", "i": target})
    try:
        bad = admin.post("/api/audit/verify").json()
        assert bad["ok"] is False and bad["reason"] == "entry content altered" and bad["broken_at_id"] == target
    finally:
        with get_engine().begin() as c:
            c.execute(text("UPDATE audit_log SET action = :a WHERE id = :i"), {"a": original, "i": target})
            c.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_append_only"))
    assert admin.post("/api/audit/verify").json()["ok"] is True


def test_assistant_never_retrieves_other_cases(alice, bob):
    from app.assistant.records import build_records
    from app.db import session_factory
    mine = new_case(alice, incident_start="2026-11-21T10:00:00Z")
    theirs = new_case(bob, incident_start="2026-11-21T10:00:00Z")
    alice.post(f"/api/cases/{mine['id']}/notes", json={"body": "ALICE-ONLY-NOTE witness saw blue van"})
    bob.post(f"/api/cases/{theirs['id']}/notes", json={"body": "BOB-SECRET-NOTE informant name"})
    a = alice.post(f"/api/cases/{mine['id']}/assistant/ask",
                   json={"question": "Construct a chronological summary of the available evidence"}).json()
    assert "BOB-SECRET" not in str(a)
    db = session_factory()()
    try:
        texts = " ".join(r.text for r in build_records(db, uuid.UUID(mine["id"])))
        assert "ALICE-ONLY-NOTE" in texts and "BOB-SECRET" not in texts
    finally:
        db.close()


def test_grounding_verifier_catches_fabrication():
    from app.assistant.grounding import verify
    from app.assistant.records import Record
    recs = [Record("E1", "event", "Possible running (heuristic) — SUSPECTED; time 2026-11-20 20:05:12.",
                   event_type="running"),
            Record("A1", "appearance", "Person visible on North Entrance from 2026-11-20 20:05:00 to 20:05:20.")]
    good = verify("A person was flagged as possibly running at 20:05:12 [E1]. A person was visible [A1].", recs)
    assert good["passed"], good
    assert verify("Running was flagged [E9].", recs)["unknown_citations"] == ["E9"]
    assert verify("Running was flagged at 21:30 [E1].", recs)["times_not_in_cited_records"] == ["21:30"]
    assert verify("A fight broke out [E1].", recs)["claim_type_mismatches"]
    assert verify("The suspect committed the assault.", recs)["allegation_language"]
    assert verify("There was a fight near the gate.", recs)["uncited_claims"]
    assert verify("The person in [A1] is the same person as in [E1].", recs)["identity_assertions"]


def test_external_llm_requires_explicit_admin_opt_in(admin, alice):
    assert admin.put("/api/settings/llm", json={"value": {"provider": "external"}}).status_code == 422
    assert alice.put("/api/settings/llm", json={"value": {"provider": "none"}}).status_code == 403
    assert admin.put("/api/settings/llm", json={"value": {"provider": "none"}}).status_code == 200
    from app.assistant.llm import build_context
    from app.assistant.records import Record
    recs = [Record("N1", "note", "Investigator note: informant John Smith"),
            Record("V1", "evidence", "Evidence EV-0001: shopcam.mp4"),
            Record("E1", "event", "Possible fall (export_cam3.mp4) at 20:01")]
    ctx = build_context(recs, "external", include_notes=False)
    assert "John Smith" not in ctx and "shopcam" not in ctx and "export_cam3.mp4" not in ctx and "[E1]" in ctx


def test_grounding_allows_negated_allegation_terms():
    from app.assistant.grounding import verify
    r = verify("The records do not identify any individual as the criminal.", [])
    assert r["allegation_language"] == [] and r["passed"]
