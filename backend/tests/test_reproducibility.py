"""Roadmap Phase 2: forensic reproducibility. Health reports schema drift, every job records the code that ran it,
and the audit chain is anchored outside the database so a consistent rewrite of the whole chain is detected."""
import json

from tests.conftest import FIXTURES, new_case, run_worker_until_idle


def test_health_checks_schema_and_hides_version(app):
    from fastapi.testclient import TestClient
    r = TestClient(app).get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}          # no version details for anonymous callers


def test_version_needs_sign_in_and_reports_code_and_schema(app, alice):
    from fastapi.testclient import TestClient
    assert TestClient(app).get("/api/version").status_code == 401
    v = alice.get("/api/version").json()
    assert v["code_version"] and v["process_started_at"]
    from app.version import migration_head
    assert v["schema_current"] is True and v["database_revision"] == v["code_revision"] == migration_head()


def test_every_finished_job_records_the_code_version(alice):
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import Job
    from app.version import CODE_VERSION
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam1_20s.mp4").json()
    alice.post(f"/api/recordings/{ev['recording']['id']}/analyse", json={"events": []})
    run_worker_until_idle()
    with session_scope() as db:
        jobs = db.execute(select(Job).where(Job.case_id == case["id"], Job.finished_at.isnot(None))).scalars().all()
        assert jobs and all((j.result or {}).get("code_version") == CODE_VERSION for j in jobs)


def test_anchor_appends_only_when_the_chain_moves(tmp_path):
    from app import audit
    from app.db import session_scope
    path = str(tmp_path / "anchors" / "audit-anchors.jsonl")
    with session_scope() as db:
        first = audit.anchor(db, path)
        assert first and first["entry_hash"] == audit.head(db)["entry_hash"]
        assert audit.anchor(db, path) is None                              # head unchanged: nothing new written
        audit.record(db, "test.anchor_moves")
        db.flush()
        second = audit.anchor(db, path)
        assert second and second["entry_id"] > first["entry_id"]
        ok = audit.verify_anchors(db, path)
        assert ok == {**ok, "configured": True, "ok": True, "anchors_checked": 2}
    assert audit.verify_anchors(None, "") == {"configured": False}


def test_rewritten_or_truncated_chain_fails_against_anchors(tmp_path):
    from app import audit
    from app.db import session_scope
    path = tmp_path / "audit-anchors.jsonl"
    with session_scope() as db:
        h = audit.head(db)
        # what a rewrite looks like from outside: the anchored id now carries a different hash, or no longer exists
        path.write_text(json.dumps({**h, "entry_hash": "f" * 64}) + "\n" +
                        json.dumps({**h, "entry_id": h["entry_id"] + 10_000_000}) + "\n")
        res = audit.verify_anchors(db, str(path))
    assert res["ok"] is False and res["anchors_checked"] == 2
    assert {m["reason"].split(":")[0] for m in res["mismatches"]} == {"anchored hash differs",
                                                                       "anchored entry missing from the database"}


def test_admin_verify_includes_anchor_check(admin):
    r = admin.post("/api/audit/verify").json()
    assert r["ok"] is True and r["anchors"] == {"configured": False}


def test_worker_anchors_on_schedule_only_on_the_standard_worker(tmp_path, monkeypatch):
    from app.config import get_settings
    from worker import runner
    path = tmp_path / "a.jsonl"
    monkeypatch.setenv("PIP_AUDIT_ANCHOR_PATH", str(path))
    get_settings.cache_clear()
    try:
        runner._last_anchor = 0.0
        runner.maybe_anchor(["x3d_analyse"])                 # a specialised worker never anchors
        assert not path.exists()
        runner.maybe_anchor(None)
        assert len(path.read_text().splitlines()) == 1
        runner.maybe_anchor(None)                            # within the period: nothing more
        assert len(path.read_text().splitlines()) == 1
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
