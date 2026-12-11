"""One investigation across every capability (docs/21): status per capability (checked / switched off / unavailable /
failed / not run), one timeline where a fight result never hides other results, failures stay visible, switched-off
detectors are never presented as having checked the footage, the start action, automatic start on upload, and the
case assistant using fight and experimental-detector predictions (never the altercation heuristic for fights)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from tests.conftest import FIXTURES, new_case, run_worker_until_idle

SCORES = [0.05, 0.95, 0.80, 0.20, 0.10, 0.05, 0.02, 0.01]


def _caps(o):
    return {c["key"]: c for c in o["capabilities"]}


def _x3d_run(rid, uid, rule=None):
    """A completed X3D-M run. rule=None: a run from before rules were frozen (no corroboration recorded)."""
    from app.db import session_scope
    from app.models import Recording, X3dPrediction, X3dRun
    from app.services import experimental_x3d as x3d
    with session_scope() as db:
        rec = db.get(Recording, uuid.UUID(rid))
        run = X3dRun(case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id, model_name=x3d.MODEL_NAME,
                     model_version=x3d.MODEL_VERSION, weights_sha256=x3d.EXPECTED_SHA256, config=x3d.CONFIG,
                     config_hash=x3d.config_hash(), evidence_sha256=rec.evidence.sha256, status="completed",
                     windows_scored=len(SCORES), created_by=uid,
                     corroboration=None if rule is None else {"rule": rule, "incidents": None, "frozen_at": None,
                                                              "backfilled": False})
        db.add(run)
        db.flush()
        for k, p in enumerate(SCORES):
            db.add(X3dPrediction(run_id=run.id, case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id,
                                 model_name=run.model_name, weights_sha256=run.weights_sha256, config_hash=run.config_hash,
                                 window_index=k, window_start=2.0 * k, window_end=2.0 * k + 4, frame_start=0, frame_end=0,
                                 violent_score=p, class_scores={"violent": p, "non-violent": 1 - p}, flagged=p >= 0.7))


@pytest.fixture(scope="module")
def investigated(alice, users):
    """Analysed recording (running + loitering rules), a completed X3D-M run with one incident, a rule event, and a
    FAILED firearm-detector run."""
    from app.db import session_scope
    from app.models import DetectorRun, Event, Recording, User
    from app.services import detectors
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    rid = ev["recording"]["id"]
    before = alice.get(f"/api/recordings/{rid}/investigation").json()
    alice.post(f"/api/recordings/{rid}/analyse", json={"events": ["running", "loitering"], "loitering_seconds": 5})
    run_worker_until_idle()
    with session_scope() as db:
        uid = db.execute(select(User.id).where(User.username == "alice")).scalar_one()
        rec = db.get(Recording, uuid.UUID(rid))
        db.add(Event(case_id=rec.case_id, recording_id=rec.id, event_type="running", media_start=3.0, media_end=5.0,
                     detection_method="heuristic", certainty="suspected", confidence=0.6, track_numbers=[1],
                     description="test running event"))
        m = detectors.get("weapon")
        db.add(DetectorRun(detector="weapon", case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id,
                           status="failed", message="weights could not be loaded (test)", model_name=m.MODEL_NAME,
                           model_version=m.MODEL_VERSION, config=m.CONFIG, config_hash=detectors.config_hash("weapon"),
                           evidence_sha256=rec.evidence.sha256, detections_count=0, created_by=uid))
    _x3d_run(rid, uid)
    return {"case": case, "rid": rid, "before": before, "uid": uid}


def test_not_started_and_nothing_claimed(investigated):
    o = investigated["before"]
    assert o["status"] == "not_started" and o["counts"]["checked"] == 0 and o["timeline"] == []
    caps = _caps(o)
    assert caps["fight"]["status"] == "not_enabled" and not caps["fight"]["checked"]        # X3D-M off in tests
    assert caps["people"]["status"] == "not_run" and caps["running"]["status"] == "not_run"
    assert "vehicle_interaction" not in caps                                # car theft detector removed (docs/22)
    for d in ("weapon", "theft"):
        assert caps[d]["status"] == "not_enabled" and caps[d]["checked"] is False and caps[d]["experimental"]
    assert o["summary"]["lines"][0] == "No detector has processed this footage yet."
    assert any(n["category"].startswith("Knives") for n in o["not_implemented"])
    assert o["excluded"][0]["category"] == "Rule-based altercation heuristic"


def test_every_capability_reported_and_fight_does_not_hide_others(alice, admin, investigated):
    rid = investigated["rid"]
    o = alice.get(f"/api/recordings/{rid}/investigation").json()
    caps = _caps(o)
    assert caps["fight"]["status"] == "found" and caps["fight"]["count"] == 1 and caps["fight"]["checked"]
    assert caps["people"]["status"] in ("found", "none") and caps["people"]["checked"]
    assert caps["running"]["status"] == "found" and caps["loitering"]["checked"]
    assert caps["fall"]["status"] == "not_requested" and not caps["fall"]["checked"]
    assert caps["line_crossing"]["status"] == "not_requested"
    sources = {r["source"] for r in o["timeline"]}
    assert {"fight", "running"} <= sources                       # both contribute; neither replaces the other
    assert o["moments"] and {"fight", "running"} <= set(o["moments"][0]["sources"])
    assert "altercation" not in sources
    # switched-off detector: not checked, even though a run (failed) exists for it
    assert caps["weapon"]["status"] == "not_enabled" and not caps["weapon"]["checked"]
    assert o["status"] == "completed" and o["counts"]["awaiting_review"] == len(o["timeline"])
    assert any("does not show that nothing happened" in c for c in o["summary"]["caveats"])


def test_failed_detector_stays_visible(alice, admin, investigated):
    rid = investigated["rid"]
    assert admin.put("/api/settings/experimental_weapon", json={"value": {"enabled": True}}).status_code == 200
    try:
        o = alice.get(f"/api/recordings/{rid}/investigation").json()
        w = _caps(o)["weapon"]
        assert w["status"] == "failed" and "weights could not be loaded" in w["message"] and not w["checked"]
        assert o["status"] == "completed_with_failures" and o["counts"]["failed"] == 1
        assert any(line.startswith("Failed: Firearm detection") for line in o["summary"]["lines"])
        assert _caps(o)["theft"]["status"] == "not_enabled"                         # others unaffected
    finally:
        admin.put("/api/settings/experimental_weapon", json={"value": {"enabled": False}})


def test_start_queues_analysis_and_fight_independently(alice, admin, bob):
    from app.db import session_scope
    from app.models import Job, X3dRun
    from app.services import experimental_x3d as x3d
    case = new_case(alice)
    rid = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()["recording"]["id"]
    assert bob.post(f"/api/recordings/{rid}/investigation/run").status_code == 404
    admin.put("/api/settings/experimental_x3d", json={"value": {"enabled": True}})
    try:
        out = alice.post(f"/api/recordings/{rid}/investigation/run").json()
        caps = {q["capability"] for q in out["queued"]}
        assert "detection_and_tracking" in caps
        with session_scope() as db:
            fight_queued = db.execute(select(X3dRun).where(X3dRun.recording_id == uuid.UUID(rid))).first() is not None
        assert fight_queued == ("fight" in caps) == x3d.availability()["available"]
        o = alice.get(f"/api/recordings/{rid}/investigation").json()
        assert o["status"] == "in_progress" and _caps(o)["people"]["status"] == "queued"
        assert {c["key"] for c in o["capabilities"] if c["status"] == "waiting"} == set()   # detectors are off
        again = alice.post(f"/api/recordings/{rid}/investigation/run").json()
        assert again["queued"] == []                                            # nothing queued twice
    finally:
        admin.put("/api/settings/experimental_x3d", json={"value": {"enabled": False}})
        with session_scope() as db:                                             # leave no model job for later tests
            for j in db.execute(select(Job).where(Job.status == "queued")).scalars():
                if str(j.payload.get("recording_id")) == rid:
                    j.status = "cancelled"
            for r in db.execute(select(X3dRun).where(X3dRun.recording_id == uuid.UUID(rid))).scalars():
                r.status = "cancelled"


def test_upload_starts_investigation_when_enabled(alice, admin):
    from app.db import session_scope
    from app.models import Job
    assert admin.put("/api/settings/auto_investigate", json={"value": {"enabled": "yes"}}).status_code == 422
    assert admin.put("/api/settings/auto_investigate", json={"value": {"enabled": True}}).status_code == 200
    try:
        case = new_case(alice)
        ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
        assert ev["processing_status"] == "queued"
        with session_scope() as db:
            jobs = [j for j in db.execute(select(Job).where(Job.job_type == "analyse_recording")).scalars()
                    if j.payload.get("recording_id") == ev["recording"]["id"]]
            assert len(jobs) == 1 and jobs[0].status == "queued"
            jobs[0].status = "cancelled"
        assert admin.get("/api/settings").json()["auto_investigate"] == {"enabled": True}
    finally:
        admin.put("/api/settings/auto_investigate", json={"value": {"enabled": False}})


def test_assistant_answers_fights_from_x3d_not_the_heuristic(alice, investigated):
    cid = investigated["case"]["id"]
    a = alice.post(f"/api/cases/{cid}/assistant/ask", json={"question": "Was there a fight?"}).json()
    kinds = {c["kind"] for c in a["citations"]}
    assert "detection" in kinds
    fight_cites = [c for c in a["citations"] if c["kind"] == "detection"]
    assert all("MODEL PREDICTION by Fight detection (X3D-M)" in c["summary"] for c in fight_cites)
    assert not any("altercation" in c["summary"].lower() for c in a["citations"])
    w = alice.post(f"/api/cases/{cid}/assistant/ask", json={"question": "Was a gun used?"}).json()
    assert any(f["category"] == "unverifiable" for f in w["findings"])        # firearm detector is off


def test_assistant_uses_firearm_results_only_when_switched_on(alice, admin, investigated):
    from app.db import session_scope
    from app.models import DetectorDetection, DetectorRun, Recording
    from app.services import detectors
    rid = investigated["rid"]
    with session_scope() as db:
        rec = db.get(Recording, uuid.UUID(rid))
        m = detectors.get("weapon")
        run = DetectorRun(detector="weapon", case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id,
                          status="completed", model_name=m.MODEL_NAME, model_version=m.MODEL_VERSION, config=m.CONFIG,
                          config_hash=detectors.config_hash("weapon"), evidence_sha256=rec.evidence.sha256,
                          detections_count=2, created_by=investigated["uid"])
        db.add(run)
        db.flush()
        db.add(DetectorDetection(run_id=run.id, detector="weapon", case_id=rec.case_id, evidence_id=rec.evidence_id,
                                 recording_id=rec.id, number=1, media_start=10.0, media_end=12.0, kind="firearm",
                                 score=0.81, title="Possible firearm with person #2", explanation="test",
                                 track_ids=[{"track_number": 2}], cues=[], frame_times=[11.0]))
        db.add(DetectorDetection(run_id=run.id, detector="weapon", case_id=rec.case_id, evidence_id=rec.evidence_id,
                                 recording_id=rec.id, number=2, media_start=14.0, media_end=15.0, kind="firearm",
                                 score=0.61, title="Possible firearm with person #3", explanation="test",
                                 track_ids=[{"track_number": 3}], cues=[], frame_times=[14.5]))
    cid = investigated["case"]["id"]
    q = {"question": "Was a gun used?"}
    off = alice.post(f"/api/cases/{cid}/assistant/ask", json=q).json()
    assert not any(c["kind"] == "detection" and "Firearm" in c["summary"] for c in off["citations"])
    admin.put("/api/settings/experimental_weapon", json={"value": {"enabled": True}})
    try:
        on = alice.post(f"/api/cases/{cid}/assistant/ask", json=q).json()
        assert any("MODEL PREDICTION by Firearm detection" in c["summary"] for c in on["citations"])
        assert not any("person #3" in c["summary"] for c in on["citations"])       # 0.61 < 0.77: never cited
        assert not any(f["category"] == "unverifiable" for f in on["findings"])
        assert not any(c["kind"] == "event" for c in on["citations"])              # rule events are not gun answers
        knife = alice.post(f"/api/cases/{cid}/assistant/ask", json={"question": "Was a knife or gun used?"}).json()
        assert any(f["category"] == "unverifiable" for f in knife["findings"])     # knives stay undetectable
        o = alice.get(f"/api/recordings/{rid}/investigation").json()
        assert _caps(o)["weapon"]["status"] == "found"                              # newer completed run wins
        assert any(r["source"] == "weapon" and r["tracks"] == [2] for r in o["timeline"])
        assert not any(r["source"] == "weapon" and r["tracks"] == [3] for r in o["timeline"])
        assert "1 lower-scoring episode below the 0.77 display threshold" in _caps(o)["weapon"]["finding"]
    finally:
        admin.put("/api/settings/experimental_weapon", json={"value": {"enabled": False}})


def test_case_report_lists_coverage_and_predictions(alice, investigated):
    cid = investigated["case"]["id"]
    rep = alice.post(f"/api/cases/{cid}/reports", json={"title": "Coverage report"}).json()
    v = alice.post(f"/api/reports/{rep['id']}/versions", json={"investigator_summary": "x"})
    assert v.status_code == 201, v.text
    c = v.json()["content"]
    (cov,) = c["detector_coverage"]
    cats = {x["category"]: x for x in cov["capabilities"]}
    assert cats["Fight detection"]["status"].startswith("Found") and "Firearm detection" in cats
    assert any(m["source"] == "Fight detection (X3D-M)" for m in cov["model_predictions"])
    assert not any(e["type"].startswith("Possible physical altercation") for e in c["events"])
    assert c["not_implemented"] and any("X3D-M" in lim for lim in c["limitations"])
    pdf = alice.get(f"/api/report-versions/{v.json()['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_every_listed_result_carries_its_evidence_trail(alice, investigated):
    """docs/25 phase 4: original video + hash, camera, time, people, model, confidence, observations (tagged measured /
    model prediction), review state - on every listed result, and never worded as a finding of fact."""
    o = alice.get(f"/api/recordings/{investigated['rid']}/investigation").json()
    assert o["timeline"]
    for r in o["timeline"]:
        t = r["trail"]
        assert t["video"]["sha256"] and t["video"]["evidence_number"] and t["video"]["original_filename"]
        assert "camera" in t and set(t["camera"]) == {"id", "label"}
        assert t["start"] == r["start"] and t["end"] == r["end"]
        assert t["model"] and t["model"]["name"]
        assert t["confidence"]["value"] == r["score"]
        assert t["review"]["state"] == r["state"] and t["review"]["label"]
        assert all(ob["type"] in ("measured", "model_prediction", "not_measured") for ob in t["observations"])
        assert "not a finding of fact" in t["classification"]
        assert "_model" not in r and "_observations" not in r
    fight = next(r for r in o["timeline"] if r["source"] == "fight")
    assert fight["trail"]["model"]["weights_sha256"] and fight["trail"]["observations"][0]["type"] == "model_prediction"
    if fight["trail"]["people"]:
        assert "not identified as participants" in fight["trail"]["people_basis"]


def test_fight_corroboration_is_frozen_per_run_and_hides_nothing(alice, admin, investigated):
    """Roadmap Phase 2: a run keeps the rule in force when it was created, and its measurements are frozen once
    tracking has finished. Changing the setting affects new runs only. Incidents a rule does not list stay in the
    Fight tab with their measurements (docs/25 phase 1)."""
    from app.db import session_scope
    from app.models import Recording, SystemSetting, X3dRun
    from app.services import fight
    rid = investigated["rid"]
    base = alice.get(f"/api/recordings/{rid}/investigation").json()
    n_base = sum(r["source"] == "fight" for r in base["timeline"])
    with session_scope() as db:
        row = db.get(SystemSetting, "experimental_x3d")
        before = dict(row.value) if row else None
    assert admin.put("/api/settings/experimental_x3d", json={"value": {"enabled": True, "corroboration": "bogus"}}).status_code == 422
    try:
        assert admin.put("/api/settings/experimental_x3d", json={"value": {"enabled": True, "acknowledged_experimental": True,
                                                                          "corroboration": "F2_people50"}}).status_code == 200
        o = alice.get(f"/api/recordings/{rid}/investigation").json()
        assert sum(r["source"] == "fight" for r in o["timeline"]) == n_base      # the existing run is unchanged
        _x3d_run(rid, investigated["uid"], rule="F2_people50")                    # a run created under the new rule
        o = alice.get(f"/api/recordings/{rid}/investigation").json()
        with session_scope() as db:
            run = fight.latest_run(db, uuid.UUID(rid))
            incs = fight.incidents(db, run)
            assert all(i["corroboration"]["rule"] == "F2_people50" and not i["corroboration"]["frozen"] for i in incs)
            live = [(i["key"], i["corroboration"]["passed"], i["corroboration"]["measures"]) for i in incs]
            assert fight.freeze_corroboration(db, run) is True                    # tracking is done: freeze now
            assert fight.freeze_corroboration(db, run) is False                   # idempotent
        listed = sum(r["source"] == "fight" for r in o["timeline"])
        assert listed == sum(i["corroboration"]["passed"] or bool(i["review"]) for i in incs) <= n_base
        assert len(incs) == n_base                                    # nothing deleted: all still in the Fight tab
        fight_row = next(c for c in o["capabilities"] if c["key"] == "fight")
        if listed < n_base:
            assert "not listed" in fight_row["finding"]
        # later setting changes no longer reach this run: same rule, same frozen measurements
        assert admin.put("/api/settings/experimental_x3d", json={"value": {"enabled": True, "acknowledged_experimental": True,
                                                                          "corroboration": "none"}}).status_code == 200
        with session_scope() as db:
            run = fight.latest_run(db, uuid.UUID(rid))
            again = fight.incidents(db, run)
        assert [(i["key"], i["corroboration"]["passed"], i["corroboration"]["measures"]) for i in again] == live
        assert all(i["corroboration"]["frozen"] and i["corroboration"]["rule"] == "F2_people50" for i in again)
    finally:                                                          # restore exactly what was there (conftest: disabled)
        with session_scope() as db:
            row = db.get(SystemSetting, "experimental_x3d")
            if before is None:
                db.delete(row)
            else:
                row.value = before
            for r in db.query(X3dRun).filter(X3dRun.recording_id == uuid.UUID(rid),
                                              X3dRun.corroboration.isnot(None)).all():
                r.status = "superseded_test"                          # keep the module's original run the latest one


def test_firearm_view_uses_the_threshold_its_run_applied(admin, investigated):
    """Roadmap Phase 2: changing the display threshold never changes what an earlier firearm run shows."""
    from app.db import session_scope
    from app.models import DetectorRun, Recording
    from app.services import detectors
    with session_scope() as db:
        rec = db.get(Recording, uuid.UUID(investigated["rid"]))
        m = detectors.get("weapon")
        run = DetectorRun(detector="weapon", case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id,
                          status="completed", model_name=m.MODEL_NAME, model_version=m.MODEL_VERSION, config=m.CONFIG,
                          config_hash=detectors.config_hash("weapon"), evidence_sha256=rec.evidence.sha256,
                          detections_count=0, stats={"display_threshold_at_run": 0.9}, created_by=investigated["uid"])
        db.add(run)
        db.flush()
        assert detectors.run_threshold(db, "weapon", run) == (0.9, "run")
        assert detectors.run_threshold(db, "weapon", None)[1] == "current_setting"
        legacy = DetectorRun(**{c: getattr(run, c) for c in ("detector", "case_id", "evidence_id", "recording_id",
                             "status", "model_name", "model_version", "config", "config_hash", "evidence_sha256",
                             "detections_count", "created_by")}, stats={})
        db.add(legacy)
        db.flush()
        assert detectors.run_threshold(db, "weapon", legacy) == (detectors.min_score(db, "weapon"), "current_setting")
        db.delete(legacy)
        db.delete(run)
