"""Roadmap Phase 3: queue correctness and recording reliability.

Duplicates are impossible by constraint (not by a read-then-write check), camera recordings run on their own worker,
several at once and alongside evidence analysis, a shutdown saves what was recorded, and dead workers' jobs are
re-queued by one janitor at a time."""
import threading
import time
import uuid
from datetime import timedelta

import pytest

from tests.conftest import FIXTURES, new_case


def _job_count(key):
    from sqlalchemy import func, select

    from app.db import session_scope
    from app.models import Job
    with session_scope() as db:
        return db.execute(select(func.count()).select_from(Job).where(Job.dedupe_key == key,
                                                                      Job.status.in_(["queued", "running"]))).scalar()


def test_fifty_identical_requests_at_once_create_one_job():
    from app.db import session_factory
    from app.services import jobs
    key = jobs.dedupe_key("make_playback", uuid.uuid4())
    barrier, outcome, lock = threading.Barrier(50), [], threading.Lock()

    def go():
        db = session_factory()()
        try:
            barrier.wait()
            jobs.enqueue(db, "make_playback", {"recording_id": "none"}, case_id=None, created_by=None, dedupe=key)
            db.commit()
            r = "created"
        except jobs.DuplicateJob:
            db.rollback()
            r = "duplicate"
        finally:
            db.close()
        with lock:
            outcome.append(r)

    ts = [threading.Thread(target=go) for _ in range(50)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert outcome.count("created") == 1 and outcome.count("duplicate") == 49
    assert _job_count(key) == 1
    from app.db import session_scope
    from app.models import Job
    with session_scope() as db:                              # once finished, the same work may be queued again
        j = db.query(Job).filter(Job.dedupe_key == key).one()
        j.status = "succeeded"
    with session_scope() as db:
        jobs.enqueue(db, "make_playback", {"recording_id": "none"}, case_id=None, created_by=None, dedupe=key)
    assert _job_count(key) == 1


def test_a_race_past_the_api_check_returns_409_and_saves_nothing(alice, monkeypatch):
    from app.services import jobs
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam1_20s.mp4").json()
    rid = ev["recording"]["id"]
    assert alice.post(f"/api/recordings/{rid}/analyse", json={"events": []}).status_code == 202
    monkeypatch.setattr(jobs, "active_job_for", lambda *a, **k: None)      # as if both requests passed the check
    r = alice.post(f"/api/recordings/{rid}/analyse", json={"events": []})
    assert r.status_code == 409 and r.json()["job_id"]
    assert _job_count(jobs.dedupe_key("analyse_recording", rid)) == 1


def _file_cameras(alice, case, n):
    """Cameras whose source is a local clip read at real-time speed: a stand-in for live streams in tests."""
    from app.db import session_scope
    from app.models import Camera, User
    from app.services import cameras as cam_svc
    ids = []
    with session_scope() as db:
        uid = db.query(User.id).filter(User.username == "alice").scalar()
        for k in range(n):
            cam = Camera(name=f"Sim cam {k}", stream_path=f"sim{uuid.uuid4().hex[:12]}", created_by=uid,
                         rtsp_url_encrypted=cam_svc.encrypt_url(str(FIXTURES / "cam1_20s.mp4")))
            db.add(cam)
            db.flush()
            ids.append(str(cam.id))
    for cid in ids:
        alice.post(f"/api/cases/{case['id']}/cameras/{cid}")
    return ids


def _start_recording(alice, case, cid, seconds):
    r = alice.post(f"/api/cameras/{cid}/recording/start",
                   json={"case_id": case["id"], "duration_s": seconds, "authorisation": "Test warrant 2026/1"})
    assert r.status_code == 202, r.text
    return r.json()["id"]


def test_four_cameras_record_at_once_while_analysis_runs(alice):
    from app.db import session_scope
    from app.models import Job
    from worker.recorder import fill_slots
    from worker.runner import run_one
    case = new_case(alice)
    cams = _file_cameras(alice, case, 4)
    job_ids = [_start_recording(alice, case, c, 6) for c in cams]
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    assert alice.post(f"/api/recordings/{ev['recording']['id']}/analyse", json={"events": []}).status_code == 202
    assert run_one("standard-worker") in (True, False)       # make_playback etc.; the standard worker never records
    active = {}
    assert fill_slots("test-recorder", active, 4) == 4       # all four start together, none waits for another
    while run_one("standard-worker"):                        # evidence analysis runs at the same time
        pass
    for t in active.values():
        t.join(120)
    with session_scope() as db:
        jobs = [db.get(Job, uuid.UUID(j)) for j in job_ids]
        assert [j.status for j in jobs] == ["succeeded"] * 4, [j.message for j in jobs]
        starts = sorted(j.started_at for j in jobs)
        assert (starts[-1] - starts[0]) < timedelta(seconds=5)          # concurrent, not one after another
        assert all(j.result["recorded_s"] >= 6 for j in jobs)
    evs = alice.get(f"/api/cases/{case['id']}/evidence").json()
    assert sum(e["acquisition"] == "live_recording" for e in evs) == 4
    assert next(e for e in evs if e["id"] == ev["id"])["processing_status"] == "analysed"


def test_standard_worker_never_takes_camera_jobs(alice):
    from app.db import session_scope
    from app.services import jobs
    case = new_case(alice)
    cid = _file_cameras(alice, case, 1)[0]
    jid = _start_recording(alice, case, cid, 6)
    with session_scope() as db:
        j = jobs.claim_next(db, "standard", None)
        assert j is None or str(j.id) != jid
        if j is not None:                                    # put back anything else it claimed
            j.status, j.attempts, j.worker_id = "queued", j.attempts - 1, None
    from worker.recorder import fill_slots
    active = {}
    fill_slots("test-recorder", active, 1)
    for t in active.values():
        t.join(60)


def test_shutdown_stops_and_saves_running_recordings(alice):
    from worker import handlers
    from worker.recorder import fill_slots
    case = new_case(alice)
    cid = _file_cameras(alice, case, 1)[0]
    jid = _start_recording(alice, case, cid, 60)
    active = {}
    try:
        assert fill_slots("test-recorder", active, 1) == 1
        time.sleep(6)                                        # some footage is written
        handlers.SHUTDOWN.set()
        for t in active.values():
            t.join(60)
    finally:
        handlers.SHUTDOWN.clear()
    job = alice.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "succeeded"
    ev = next(e for e in alice.get(f"/api/cases/{case['id']}/evidence").json() if e["acquisition"] == "live_recording")
    custody = alice.get(f"/api/evidence/{ev['id']}/custody").json()
    assert custody[0]["details"]["stop_reason"] == "worker_shutdown"


def test_dead_worker_jobs_requeue_or_fail_and_recordings_are_not_retried():
    from app.db import session_scope
    from app.models import Job, utcnow
    from app.services import jobs
    with session_scope() as db:
        a = Job(job_type="make_playback", payload={}, status="running", attempts=1, max_attempts=2,
                lease_expires_at=utcnow() - timedelta(minutes=1))
        b = Job(job_type="record_camera", payload={}, status="running", attempts=1, max_attempts=1,
                lease_expires_at=utcnow() - timedelta(minutes=1))
        db.add_all([a, b])
        db.flush()
        ids = (a.id, b.id)
    with session_scope() as db:
        jobs.requeue_expired(db)
    with session_scope() as db:
        a, b = db.get(Job, ids[0]), db.get(Job, ids[1])
        assert a.status == "queued" and "re-queued" in a.message
        assert b.status == "failed" and "lease expired" in b.message     # a recording is never restarted later


def test_requeue_janitor_runs_once_at_a_time(monkeypatch):
    from sqlalchemy import text

    from app.db import session_factory
    from app.services import jobs
    holder = session_factory()()
    try:
        holder.execute(text("SELECT pg_advisory_lock(7340003)"))          # another worker is running the janitor
        jobs._last_requeue = 0.0
        db = session_factory()()
        called = []
        monkeypatch.setattr(jobs, "requeue_expired", lambda d: called.append(1) or 0)
        assert jobs.maybe_requeue_expired(db) == 0 and not called
        db.close()
    finally:
        holder.execute(text("SELECT pg_advisory_unlock(7340003)"))
        holder.close()
    db = session_factory()()
    jobs._last_requeue = 0.0
    jobs.maybe_requeue_expired(db)
    assert called == [1]
    jobs.maybe_requeue_expired(db)                                         # within 30 s: not again
    assert called == [1]
    db.close()


@pytest.mark.parametrize("workers", [4])
def test_verification_cap_holds_when_workers_claim_at_once(workers, monkeypatch):
    from sqlalchemy import select

    from app.db import session_factory, session_scope
    from app.models import Job
    from app.services import jobs, verification
    monkeypatch.setattr(verification, "setting", lambda db: {**verification.DEFAULTS, "max_concurrent": 1})
    with session_scope() as db:
        db.query(Job).filter(Job.job_type == "verify_detection", Job.status.in_(["queued", "running"])).update(
            {"status": "cancelled"})
        db.add_all([Job(job_type="verify_detection", payload={}) for _ in range(workers)])
    barrier, claimed, lock = threading.Barrier(workers), [], threading.Lock()

    def go(k):
        db = session_factory()()
        try:
            barrier.wait()
            j = jobs.claim_next(db, f"verify-{k}", ["verify_detection"])
            with lock:
                claimed.append(j.id if j else None)
        finally:
            db.close()

    ts = [threading.Thread(target=go, args=(k,)) for k in range(workers)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert sum(c is not None for c in claimed) == 1
    with session_scope() as db:
        assert db.execute(select(Job).where(Job.job_type == "verify_detection", Job.status == "running")).scalars().all().__len__() == 1
        db.query(Job).filter(Job.job_type == "verify_detection", Job.status.in_(["queued", "running"])).update(
            {"status": "cancelled"})
