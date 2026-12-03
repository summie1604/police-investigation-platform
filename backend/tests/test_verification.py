"""Second-stage FIREARM verification (docs/23), against a FAKE local Ollama so every path is deterministic:
off by default; firearm frame selection; structured outcomes; guards against invented frames, times and unsupported
corroboration; invalid answers, Ollama unavailable, timeouts, partial failure; duplicate prevention; read-only
finished rows; the original detection and human review never change; automatic queueing only when switched on;
local-only images. Fight (X3D-M) and item-handling detections are never verified and the local vision model is never
used for them (no analyst or detector descriptions)."""

from __future__ import annotations

import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select, text

from tests.conftest import FIXTURES, new_case, run_worker_until_idle

SCORES = [0.05, 0.95, 0.80, 0.20, 0.10, 0.05, 0.02, 0.01]


class FakeOllama:
    """Local stand-in for Ollama: lists one vision model and answers /api/chat from a scripted queue."""

    def __init__(self):
        self.replies: list = []
        self.requests: list = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, obj, code=200):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                self._send({"models": [{"name": "fakevision:1b"}, {"name": "textonly:1b"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                if self.path == "/api/show":
                    caps = ["completion", "vision"] if body["model"] == "fakevision:1b" else ["completion"]
                    return self._send({"capabilities": caps})
                outer.requests.append(body)
                r = outer.replies.pop(0) if outer.replies else {"error": 500}
                if isinstance(r, dict) and "sleep" in r:
                    time.sleep(r["sleep"])
                    r = r.get("then", {"error": 500})
                if isinstance(r, dict) and "error" in r:
                    return self._send({"error": "boom"}, r["error"])
                content = r if isinstance(r, str) else json.dumps(r)
                self._send({"message": {"content": content}, "prompt_eval_count": 100, "eval_count": 20})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def fire_reply(outcome="corroborated", frames=(2, 3), resembles="yes", explanation="A dark handgun in the right hand."):
    return {"outcome": outcome, "explanation": explanation, "supporting_frames": list(frames),
            "observations": {"object_visible": "yes", "resembles_firearm": resembles, "likely_object": "handgun",
                             "consistent_across_frames": "yes", "held_by_person": "yes"}, "limitations": ["low resolution"]}


@pytest.fixture(scope="module")
def ollama():
    from app.config import get_settings
    from app.services import verification
    fake = FakeOllama()
    s = get_settings()
    old = s.analyst_ollama_url
    s.analyst_ollama_url = fake.url
    verification._avail.clear()
    yield fake
    s.analyst_ollama_url = old
    verification._avail.clear()
    fake.srv.shutdown()


def _set(admin, **v):
    value = {"enabled": True, "model": "fakevision:1b", "timeout_s": 30, "max_attempts": 2, "max_concurrent": 1,
             "categories": {"firearm": True}, **v}                                         # every field: updates merge
    r = admin.put("/api/settings/verification", json={"value": value})
    assert r.status_code == 200, r.text


def _verify_worker(n=10):
    from worker.runner import run_one
    k = 0
    while k < n and run_one("verify-worker", ["verify_detection"]):
        k += 1
    return k


@pytest.fixture(scope="module")
def rec(alice, users):
    """An analysed recording with a completed X3D-M run (one incident at 2-8 s)."""
    from app.db import session_scope
    from app.models import Recording, User, X3dPrediction, X3dRun
    from app.services import experimental_x3d as x3d
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    rid = ev["recording"]["id"]
    alice.post(f"/api/recordings/{rid}/analyse", json={"events": ["running"]})
    run_worker_until_idle()
    with session_scope() as db:
        r = db.get(Recording, uuid.UUID(rid))
        uid = db.execute(select(User.id).where(User.username == "alice")).scalar_one()
        run = X3dRun(case_id=r.case_id, evidence_id=r.evidence_id, recording_id=r.id, model_name=x3d.MODEL_NAME,
                     model_version=x3d.MODEL_VERSION, weights_sha256=x3d.EXPECTED_SHA256, config=x3d.CONFIG,
                     config_hash=x3d.config_hash(), evidence_sha256=r.evidence.sha256, status="completed",
                     windows_scored=len(SCORES), created_by=uid)
        db.add(run)
        db.flush()
        for k, p in enumerate(SCORES):
            db.add(X3dPrediction(run_id=run.id, case_id=r.case_id, evidence_id=r.evidence_id, recording_id=r.id,
                                 model_name=run.model_name, weights_sha256=run.weights_sha256, config_hash=run.config_hash,
                                 window_index=k, window_start=2.0 * k, window_end=2.0 * k + 4, frame_start=0, frame_end=0,
                                 violent_score=p, class_scores={"violent": p, "non-violent": 1 - p}, flagged=p >= 0.7))
        track = db.execute(text("SELECT id, track_number FROM tracks WHERE recording_id = :r AND class_name = 'person' "
                                "ORDER BY observation_count DESC LIMIT 1"), {"r": r.id}).first()
    return {"case": case, "rid": rid, "uid": uid, "track": track}


def _detection(rec, detector, score, boxes=True, track=True, kind="possible_firearm"):
    from app.db import session_scope
    from app.models import DetectorDetection, DetectorRun, Recording
    from app.services import detectors
    with session_scope() as db:
        r = db.get(Recording, uuid.UUID(rec["rid"]))
        m = detectors.get(detector)
        run = DetectorRun(detector=detector, case_id=r.case_id, evidence_id=r.evidence_id, recording_id=r.id,
                          status="completed", model_name=m.MODEL_NAME, model_version=m.MODEL_VERSION, config=m.CONFIG,
                          config_hash=detectors.config_hash(detector), evidence_sha256=r.evidence.sha256,
                          detections_count=1, created_by=rec["uid"])
        db.add(run)
        db.flush()
        tid, tn = rec["track"]
        bx = {f"{t:.1f}": [{"role": "person", "x1": 100, "y1": 80, "x2": 180, "y2": 300}]
              + ([{"role": "weapon", "x1": 150, "y1": 160, "x2": 175, "y2": 185}] if detector == "weapon" else [])
              for t in (3.0, 5.0, 7.0)} if boxes else None
        d = DetectorDetection(run_id=run.id, detector=detector, case_id=r.case_id, evidence_id=r.evidence_id,
                              recording_id=r.id, number=1, media_start=3.0, media_end=7.0, kind=kind, score=score,
                              title="test", explanation="test",
                              track_ids=[{"track_id": str(tid), "track_number": tn, "class_name": "person"}] if track else [],
                              cues=[], frame_times=[3.0, 5.0, 7.0], boxes=bx)
        db.add(d)
        db.flush()
        return str(d.id)


def _rows(rid):
    from app.db import session_scope
    from app.models import Verification
    with session_scope() as db:
        return [(v.category, v.status, v.outcome, v.target_key) for v in db.execute(
            select(Verification).where(Verification.recording_id == uuid.UUID(rid)).order_by(Verification.created_at)).scalars()]


def _fire(admin, rec, score=0.95):
    """Switch the firearm detector on and add a new firearm detection run (the latest run is the one verified)."""
    admin.put("/api/settings/experimental_weapon", json={"value": {"enabled": True}})
    return _detection(rec, "weapon", score)


def _weapon_off(admin):
    admin.put("/api/settings/experimental_weapon", json={"value": {"enabled": False}})


def test_off_by_default_and_settings_validated(alice, admin, rec):
    from app.db import session_scope
    from app.services import verification
    with session_scope() as db:
        st = verification.setting(db)
    assert st["enabled"] is False and st["categories"] == {"firearm": True}
    assert alice.post(f"/api/recordings/{rec['rid']}/verifications", json={}).status_code == 403
    for bad in ({"enabled": True, "model": "x; rm -rf"}, {"enabled": True, "timeout_s": 5},
                {"enabled": True, "categories": {"fight": True}}, {"enabled": True, "categories": {"item_handling": True}},
                {"enabled": "yes"}, {"enabled": True, "extra": 1}):
        assert admin.put("/api/settings/verification", json={"value": bad}).status_code == 422, bad
    o = alice.get(f"/api/recordings/{rec['rid']}/investigation").json()
    assert o["verification"]["enabled"] is False


def test_firearm_corroborated_with_frames_and_nothing_else_changes(alice, admin, rec, ollama):
    from app.db import session_scope
    _set(admin)
    try:
        det = _fire(admin, rec)
        with session_scope() as db:
            before = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar()
                      for t in ("x3d_predictions", "fight_labels", "events", "detector_detections", "detector_reviews")}
        ollama.replies = [fire_reply()]
        r = alice.post(f"/api/recordings/{rec['rid']}/verifications", json={"category": "firearm"})
        assert r.status_code == 202 and len(r.json()["queued"]) == 1
        assert alice.post(f"/api/recordings/{rec['rid']}/verifications", json={"category": "firearm"}).json()["queued"] == []
        assert _verify_worker() == 1
        req = ollama.requests[-1]
        imgs = req["messages"][0]["images"]
        assert len(imgs) == 6 and req["options"]["temperature"] == 0 and req["format"]["type"] == "object"
        assert "Do not state clock times" in req["messages"][0]["content"]
        latest = alice.get(f"/api/recordings/{rec['rid']}/verifications").json()["latest"]
        v = latest[det]
        assert v["category"] == "firearm" and v["outcome"] == "corroborated"
        assert v["state_label"] == "Corroborated by visual check"
        roles = [f["role"] for f in v["frames"]]
        assert roles[0] == "before" and roles[-1] == "after" and "peak" in roles
        assert v["supporting_frames"] == [2, 3] and v["supporting_times"] == [f["t"] for f in v["frames"] if f["n"] in (2, 3)]
        assert v["detector_score"] == 0.95 and "not confirmation" in v["note"]
        img = alice.get(f"/api/verifications/{v['id']}/frames/1")
        assert img.status_code == 200 and img.content[:2] == b"\xff\xd8"
        assert alice.get(f"/api/verifications/{v['id']}/frames/99").status_code == 404
        o = alice.get(f"/api/recordings/{rec['rid']}/investigation").json()
        (item,) = [i for i in o["timeline"] if i["id"] == det]
        assert item["verification"]["outcome"] == "corroborated" and item["state"] == "potential"   # no human decision
        assert any("Independent visual check (fakevision:1b): 1 corroborated" in line for line in o["summary"]["lines"])
        with session_scope() as db:
            assert {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in before} == before
    finally:
        _set(admin, enabled=False)
        _weapon_off(admin)


def test_finished_rows_are_read_only_and_history_is_kept(alice, admin, rec, ollama):
    from sqlalchemy.exc import DBAPIError

    from app.db import session_factory
    _set(admin)
    try:
        det = _fire(admin, rec)
        for reply in (fire_reply(), fire_reply(outcome="not_supported", frames=(1,), resembles="no",
                                               explanation="The object is a phone.")):
            ollama.replies = [reply]
            assert len(alice.post(f"/api/recordings/{rec['rid']}/verifications",
                                  json={"target_key": det, "force": True}).json()["queued"]) == 1
            _verify_worker()
        v = alice.get(f"/api/recordings/{rec['rid']}/verifications").json()["latest"][det]
        assert v["outcome"] == "not_supported" and v["earlier_attempts"] == 1
        assert [h["outcome"] for h in alice.get(f"/api/verifications/{v['id']}/history").json()] == ["corroborated", "not_supported"]
        db = session_factory()()
        try:
            for sql in ("UPDATE verifications SET outcome = 'corroborated' WHERE id = :i", "DELETE FROM verifications WHERE id = :i"):
                with pytest.raises(DBAPIError):
                    db.execute(text(sql), {"i": uuid.UUID(v["id"])})
                    db.flush()
                db.rollback()
        finally:
            db.close()
    finally:
        _set(admin, enabled=False)
        _weapon_off(admin)


def test_guards_against_invented_frames_times_and_unsupported_corroboration(ollama):
    from app.services import verification
    frames = [{"n": i, "t": float(i), "role": "peak", "kind": "frame"} for i in range(1, 5)]
    r = verification.validate("firearm", json.dumps(fire_reply(frames=(9, 0), explanation="At 12:31 he draws a gun.")), frames)
    assert r["outcome"] == "uncertain" and r["supporting_frames"] == []
    assert any("not provided" in x for x in r["limitations"]) and any("mentions a time" in x for x in r["limitations"])
    r = verification.validate("firearm", json.dumps(fire_reply(resembles="unclear")), frames)
    assert r["outcome"] == "uncertain" and any("resembles_firearm" in x for x in r["limitations"])
    for bad in ("not json", json.dumps({"outcome": "confirmed_crime"}), json.dumps({"outcome": "uncertain"})):
        with pytest.raises(verification.InvalidResponse):
            verification.validate("firearm", bad, frames)
    for removed in ("fight", "item_handling"):                     # no prompt, schema or validation for them
        with pytest.raises(verification.InvalidResponse):
            verification.validate(removed, json.dumps(fire_reply()), frames)
        assert removed not in verification.CATEGORIES and removed not in verification.OBS_SCHEMA


def test_firearm_frames_threshold_and_auto_queue(alice, admin, rec, ollama):
    from app.db import session_scope
    from app.models import Recording
    from app.services import verification
    _set(admin)
    try:
        low = _fire(admin, rec, 0.50)
        high = _fire(admin, rec, 0.90)
        with session_scope() as db:
            keys = {t["target_key"] for t in verification.targets(db, db.get(Recording, uuid.UUID(rec["rid"])), "firearm")}
        assert high in keys and low not in keys                       # hidden below 0.77: not verified either
        ollama.replies = [fire_reply(outcome="not_supported", frames=(2, 4), resembles="no",
                                     explanation="The object is a phone held to the ear.")]
        alice.post(f"/api/recordings/{rec['rid']}/verifications", json={"category": "firearm"})
        _verify_worker()
        v = alice.get(f"/api/recordings/{rec['rid']}/verifications").json()["latest"][high]
        assert v["outcome"] == "not_supported" and v["observations"]["likely_object"] == "handgun"
        kinds = [f["kind"] for f in v["frames"]]
        assert kinds.count("close-up") == 3 and kinds.count("frame") == 3
        o = alice.get(f"/api/recordings/{rec['rid']}/investigation").json()
        assert any(i["id"] == high and i["verification"]["state"] == "not_supported" for i in o["timeline"])  # not deleted
    finally:
        _set(admin, enabled=False)
        _weapon_off(admin)


def test_fight_and_item_handling_are_never_verified_and_gemma_is_firearm_only(alice, admin, rec, ollama):
    """X3D-M stays independent: fight incidents and item-handling episodes are never sent to the vision model, and
    the analyst and detectors cannot switch their vision-model descriptions back on."""
    from app.db import session_scope
    from app.models import Recording
    from app.services import verification
    _set(admin)
    admin.put("/api/settings/experimental_theft", json={"value": {"enabled": True}})
    try:
        theft = _detection(rec, "theft", 2.0, kind="item_handling")
        for cat in ("fight", "item_handling"):
            assert alice.post(f"/api/recordings/{rec['rid']}/verifications", json={"category": cat}).status_code == 422
        n_requests = len(ollama.requests)
        alice.post(f"/api/recordings/{rec['rid']}/verifications", json={})
        _verify_worker()
        assert len(ollama.requests) == n_requests                          # nothing (no firearm detection) was sent
        with session_scope() as db:
            r = db.get(Recording, uuid.UUID(rec["rid"]))
            assert all(t["category"] == "firearm" for t in verification.targets(db, r))
            assert verification.maybe_queue(db, r, "fight", rec["uid"]) == []
            assert verification.maybe_queue(db, r, "item_handling", rec["uid"]) == []
        o = alice.get(f"/api/recordings/{rec['rid']}/investigation").json()
        fights = [i for i in o["timeline"] if i["source"] == "fight"]
        assert fights and all(i["verification"] is None for i in fights)
        assert all(i["verification"] is None for i in o["timeline"] if i["id"] == theft)
        for key, value in (("detection_analyst", {"enabled": True, "vision_enabled": True}),
                           ("experimental_theft", {"enabled": True, "vision_enabled": True}),
                           ("experimental_weapon", {"enabled": True, "vision_enabled": True})):
            r = admin.put(f"/api/settings/{key}", json={"value": value})
            assert r.status_code == 422 and "firearm verification" in r.text, key
    finally:
        _set(admin, enabled=False)
        admin.put("/api/settings/experimental_theft", json={"value": {"enabled": False}})


def test_invalid_unavailable_timeout_and_partial_failure(alice, admin, rec, ollama, monkeypatch):
    from app.config import get_settings
    from app.db import session_scope
    from app.models import Job, Verification
    from app.services import verification
    _set(admin)
    try:
        det = _fire(admin, rec)
        latest = lambda: alice.get(f"/api/recordings/{rec['rid']}/verifications").json()["latest"][det]  # noqa: E731
        again = lambda: alice.post(f"/api/recordings/{rec['rid']}/verifications", json={"target_key": det, "force": True})  # noqa: E731
        # invalid answer twice -> failed, raw response kept, nothing else touched
        ollama.replies = ["not json at all", json.dumps({"outcome": "maybe"})]
        again()
        _verify_worker()
        v = latest()
        assert v["outcome"] == "verification_failed" and "invalid model response" in v["message"]
        # Ollama unreachable: first attempt re-queues, the last attempt records the failure
        s = get_settings()
        good = s.analyst_ollama_url
        s.analyst_ollama_url = "http://127.0.0.1:9"
        verification._avail.clear()
        again()
        _verify_worker()
        v = latest()
        assert v["outcome"] == "verification_failed" and v["attempts"] == 2 and "not reachable" in v["message"]
        s.analyst_ollama_url = good
        verification._avail.clear()
        # timeout: the model answers too slowly
        real = verification.setting
        monkeypatch.setattr(verification, "setting", lambda db: {**real(db), "timeout_s": 1, "max_attempts": 1})
        ollama.replies = [{"sleep": 3, "then": fire_reply()}]
        again()
        _verify_worker()
        v = latest()
        assert v["outcome"] == "verification_failed" and "timed out" in v["message"].lower()
        monkeypatch.undo()
        time.sleep(3)                                           # let the slow fake reply finish
        # images only ever go to a local endpoint
        s.analyst_ollama_url = "http://192.0.2.10:11434"
        verification._avail.clear()
        with session_scope() as db:
            assert "not local" in verification.availability(db, "fakevision:1b")["problem"]
        s.analyst_ollama_url = good
        verification._avail.clear()
        # an orphaned verification (its job died elsewhere) is shown as failed, not waiting forever
        with session_scope() as db:
            from app.models import Recording
            made = verification.queue(db, db.get(Recording, uuid.UUID(rec["rid"])), rec["uid"], target_key=det, force=True)
            db.get(Job, made[0].job_id).status = "failed"
        assert latest()["outcome"] == "verification_failed"
        with session_scope() as db:
            assert db.execute(select(Verification).where(Verification.status.in_(["queued", "running"]))).first() is None
    finally:
        _set(admin, enabled=False)
        _weapon_off(admin)


def test_duplicate_prevention_in_the_database(rec):
    from sqlalchemy.exc import IntegrityError

    from app.db import session_factory
    from app.models import Recording, Verification
    db = session_factory()()
    try:
        r = db.get(Recording, uuid.UUID(rec["rid"]))
        mk = lambda: Verification(case_id=r.case_id, evidence_id=r.evidence_id, recording_id=r.id, category="firearm",  # noqa: E731
                                  target_kind="detection", target_key="dup-test", detector_name="x", detector_snapshot={},
                                  model="m", prompt_version="p", config={}, status="queued")
        db.add(mk())
        db.flush()
        db.add(mk())
        with pytest.raises(IntegrityError):
            db.flush()
    finally:
        db.rollback()
        db.close()


def test_auto_queue_only_when_switched_on(alice, admin, rec, ollama):
    from app.db import session_scope
    from app.models import Recording
    from app.services import verification
    try:
        _fire(admin, rec)
        with session_scope() as db:                              # verification off
            assert verification.maybe_queue(db, db.get(Recording, uuid.UUID(rec["rid"])), "firearm", rec["uid"]) == []
        _set(admin, categories={"firearm": False})
        with session_scope() as db:                              # on, but the firearm check unticked
            assert verification.maybe_queue(db, db.get(Recording, uuid.UUID(rec["rid"])), "firearm", rec["uid"]) == []
    finally:
        _set(admin, enabled=False)
        _weapon_off(admin)


def test_concurrency_limit_holds_extra_jobs_back(admin, rec):
    from app.db import session_factory
    from app.models import Job
    from app.services import jobs
    _set(admin, max_concurrent=1)
    db = session_factory()()
    try:
        busy = Job(job_type="verify_detection", payload={}, status="running")
        waiting = Job(job_type="verify_detection", payload={}, status="queued")
        db.add_all([busy, waiting])
        db.commit()
        assert jobs.claim_next(db, "w2", ["verify_detection"]) is None              # one already running
        busy.status = "succeeded"
        db.commit()
        got = jobs.claim_next(db, "w2", ["verify_detection"])
        assert got is not None and got.id == waiting.id
        got.status = "cancelled"
        db.commit()
    finally:
        db.close()
        _set(admin, enabled=False)


def test_partial_setting_updates_merge(admin):
    from app.db import session_scope
    from app.models import SystemSetting
    _set(admin, max_concurrent=2, timeout_s=300, categories={"firearm": False})
    try:
        assert admin.put("/api/settings/verification", json={"value": {"timeout_s": 400}}).status_code == 200
        v = admin.get("/api/settings").json()["verification"]
        assert v["categories"] == {"firearm": False}                                            # stays off
        assert (v["max_concurrent"], v["timeout_s"], v["enabled"]) == (2, 400, True)           # untouched fields kept
        assert admin.put("/api/settings/verification", json={"value": {"timeout_s": 5}}).status_code == 422
        assert admin.get("/api/settings").json()["verification"]["timeout_s"] == 400
        with session_scope() as db:                       # a setting stored before fight/item checks were removed
            row = db.get(SystemSetting, "verification")
            row.value = {**row.value, "categories": {"fight": True, "firearm": False, "item_handling": True}}
        assert admin.put("/api/settings/verification", json={"value": {"categories": {"firearm": True}}}).status_code == 200
        assert admin.get("/api/settings").json()["verification"]["categories"] == {"firearm": True}
    finally:
        _set(admin, enabled=False)
