"""Fight-detection investigation layer (docs/19): incidents from X3D-M predictions, investigator labels (append-only,
never overwriting predictions), missed-fight reports, the AI Detection Analyst (measurements; local-only vision),
finding reviews, Detection Analysis Reports, the dashboard, the evaluation dataset, and access control.

X3D-M output is inserted directly (a stored run with known scores) so these tests are fast and deterministic; the
real isolated model is covered by test_x3d_experimental / test_x3d_regression."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select, text

from tests.conftest import FIXTURES, new_case, run_worker_until_idle

SCORES = [0.05, 0.95, 0.80, 0.20, 0.10, 0.05, 0.02, 0.01]   # windows 0-4, 2-6, ... 14-18 s


def _worker(types):
    from worker.runner import run_one
    n = 0
    while n < 10 and run_one("w-" + "-".join(types), types):
        n += 1
    return n


@pytest.fixture(scope="module")
def scored(alice, users):
    """A recording with tracks (real analysis) and a completed X3D-M run with known window scores."""
    from app.db import session_scope
    from app.models import Recording, User, X3dPrediction, X3dRun
    from app.services import experimental_x3d as x3d
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    rid = ev["recording"]["id"]
    alice.post(f"/api/recordings/{rid}/analyse", json={"events": ["running"]})
    run_worker_until_idle()
    with session_scope() as db:
        rec = db.get(Recording, uuid.UUID(rid))
        uid = db.execute(select(User.id).where(User.username == "alice")).scalar_one()
        run = X3dRun(case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id, model_name=x3d.MODEL_NAME,
                     model_version=x3d.MODEL_VERSION, weights_sha256=x3d.EXPECTED_SHA256, config=x3d.CONFIG,
                     config_hash=x3d.config_hash(), evidence_sha256=rec.evidence.sha256, status="completed",
                     windows_scored=len(SCORES), created_by=uid)
        db.add(run)
        db.flush()
        for k, p in enumerate(SCORES):
            db.add(X3dPrediction(run_id=run.id, case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id,
                                 model_name=run.model_name, weights_sha256=run.weights_sha256, config_hash=run.config_hash,
                                 window_index=k, window_start=2.0 * k, window_end=2.0 * k + 4, frame_start=0, frame_end=0,
                                 violent_score=p, class_scores={"violent": p, "non-violent": 1 - p}, flagged=p >= 0.7))
        run_id = str(run.id)
    return {"case": case, "ev": ev, "rid": rid, "run_id": run_id}


def _pred_scores(run_id):
    from app.db import session_scope
    from app.models import X3dPrediction
    with session_scope() as db:
        return sorted((p.window_start, p.violent_score) for p in db.execute(
            select(X3dPrediction).where(X3dPrediction.run_id == uuid.UUID(run_id))).scalars())


def test_overview_incidents_in_plain_language(alice, scored):
    o = alice.get(f"/api/recordings/{scored['rid']}/fight-detection").json()
    assert o["counts"] == {"identified": 1, "awaiting_review": 1, "confirmed": 0, "rejected": 0, "uncertain": 0, "under_review": 0}
    (inc,) = o["incidents"]
    assert (inc["start"], inc["end"], inc["number"], inc["state"]) == (2.0, 8.0, 1, "potential")
    assert inc["indication"] == {"level": "strong", "label": "Strong fight indication", "score": 0.95}
    assert o["thresholds"]["incident"] == 0.7 and len(o["windows"]) == len(SCORES)
    assert "not proof" in o["explain"] and "guilt" in o["explain"]
    assert o["detector"]["status"] == "completed"


def test_reviews_are_append_only_and_never_touch_predictions(alice, bob, scored):
    before = _pred_scores(scored["run_id"])
    url = f"/api/recordings/{scored['rid']}/fight-detection/reviews"
    body = {"run_id": scored["run_id"], "start": 2.0, "end": 8.0}
    assert bob.post(url, json={**body, "decision": "confirmed_fight"}).status_code == 404     # not a case member
    assert alice.post(url, json={**body, "decision": "guilty"}).status_code == 422
    assert alice.post(url, json={**body, "start": 3.0, "decision": "confirmed_fight"}).status_code == 422
    first = alice.post(url, json={**body, "decision": "confirmed_fight", "comment": "two people exchange blows"}).json()
    assert first["model_snapshot"]["max_score"] == 0.95 and first["by"]
    o = alice.get(f"/api/recordings/{scored['rid']}/fight-detection").json()
    assert o["counts"]["confirmed"] == 1 and o["incidents"][0]["state"] == "confirmed"
    second = alice.post(url, json={**body, "decision": "not_a_fight", "comment": "on second look, horseplay"}).json()
    assert second["supersedes_id"] == first["id"]
    o = alice.get(f"/api/recordings/{scored['rid']}/fight-detection").json()
    inc = o["incidents"][0]
    assert inc["state"] == "rejected" and o["counts"] == {**o["counts"], "confirmed": 0, "rejected": 1}
    assert [h["decision"] for h in inc["history"]] == ["confirmed_fight", "not_a_fight"]
    assert _pred_scores(scored["run_id"]) == before
    from app.db import session_scope
    with pytest.raises(Exception, match="append-only"):
        with session_scope() as db:
            db.execute(text("UPDATE fight_labels SET decision = 'confirmed_fight' WHERE id = :i"), {"i": second["id"]})


def test_missed_report_and_withdrawal(alice, bob, scored):
    url = f"/api/recordings/{scored['rid']}/fight-detection/missed"
    assert alice.post(url, json={"start": 5, "end": 4}).status_code == 422
    assert bob.post(url, json={"start": 12, "end": 16}).status_code == 404
    m = alice.post(url, json={"start": 12, "end": 16, "comment": "punch thrown at the door"}).json()
    assert m["kind"] == "missed_incident" and m["model_snapshot"]["max_score"] == 0.05  # windows 10-14, 12-16, 14-18
    extra = alice.post(url, json={"start": 17, "end": 19}).json()
    w = alice.post(f"/api/fight-labels/{extra['id']}/withdraw", json={"comment": "duplicate"})
    assert w.status_code == 201 and w.json()["decision"] == "withdrawn"
    assert alice.post(f"/api/fight-labels/{extra['id']}/withdraw", json={}).status_code == 409
    o = alice.get(f"/api/recordings/{scored['rid']}/fight-detection").json()
    assert [r["id"] for r in o["missed_reports"]] == [m["id"]]
    scored["missed_id"] = m["id"]


def test_analyst_measures_explains_and_labels_its_evidence(alice, admin, scored):
    assert alice.post(f"/api/recordings/{scored['rid']}/detection-analysis").status_code == 403   # switched off
    assert admin.put("/api/settings/detection_analyst", json={"value": {"enabled": True, "threshold": 1}}).status_code == 422
    assert admin.put("/api/settings/detection_analyst", json={"value": {"enabled": True, "vision_enabled": False}}).status_code == 200
    r = alice.post(f"/api/recordings/{scored['rid']}/detection-analysis")
    assert r.status_code == 202, r.text
    assert run_worker_until_idle() == 0          # the standard worker never takes analysis jobs
    assert _worker(["detection_analysis"]) == 1
    a = alice.get(f"/api/recordings/{scored['rid']}/detection-analysis").json()
    assert a["run"]["status"] == "completed" and a["run"]["vision_model"] is None
    fs = a["findings"]
    assert fs and all(f["evidence_status"] in ("measured", "ai_suggested", "insufficient") for f in fs)
    assert all(f["support"]["frames"] and f["media_end"] >= f["media_start"] for f in fs)
    assert any(f["category"] == "footage_profile" and f["evidence_status"] == "measured" for f in fs)
    # the investigator's missed report is examined, and the rejected incident gets a (hedged) explanation
    miss = [f for f in fs if f["subject"] == "missed_report"]
    assert miss and all(f["subject_label_id"] == scored["missed_id"] for f in miss)
    rej = [f for f in fs if f["subject"] == "incident" and f["category"] in ("resembles_fighting", "no_measured_cause")]
    assert rej and rej[0]["evidence_status"] in ("ai_suggested", "insufficient")
    # nothing is called a missed fight without a label
    assert all("does not mean a fight was missed" in f["explanation"].lower() for f in fs if f["subject"] == "unflagged_activity")
    # investigator feedback on a finding is stored separately and append-only
    f0 = fs[0]
    assert alice.post(f"/api/analyst-findings/{f0['id']}/review", json={"decision": "maybe"}).status_code == 422
    out = alice.post(f"/api/analyst-findings/{f0['id']}/review", json={"decision": "agree", "comment": "matches"}).json()
    assert out["investigator"]["decision"] == "agree"
    from app.db import session_scope
    with pytest.raises(Exception, match="append-only"):
        with session_scope() as db:
            db.execute(text("DELETE FROM analyst_findings WHERE id = :i"), {"i": f0["id"]})
    scored["finding_id"] = f0["id"]


def test_vision_model_is_local_only(monkeypatch):
    from app.services import analyst
    with pytest.raises(RuntimeError, match="not local"):
        analyst._local_only("https://api.example.com/v1")
    analyst._local_only("http://127.0.0.1:11434")
    monkeypatch.setattr(analyst, "_ollama_url", lambda: "https://vision.example.com")
    from app.db import session_scope
    with session_scope() as db:
        av = analyst.availability(db)
    assert av["vision_available"] is False and "not local" in av["vision_problem"]


def test_report_generation_and_export(alice, bob, scored):
    r = alice.post(f"/api/recordings/{scored['rid']}/detection-reports")
    assert r.status_code == 201, r.text
    rep = r.json()
    c = rep["content"]
    for k in ("1_recording", "2_detector_summary", "3_incidents", "4_investigator_feedback", "5_possible_missed",
              "6_false_alarms", "7_weaknesses", "8_evidence", "9_recommendations"):
        assert k in c
    assert c["4_investigator_feedback"][0]["decision"] == "Not a fight"
    assert "accuracy" in c["notice"].lower()
    pdf = alice.get(f"/api/detection-reports/{rep['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert alice.get(f"/api/detection-reports/{rep['id']}/json").status_code == 200
    assert bob.get(f"/api/detection-reports/{rep['id']}").status_code == 404
    assert [x["id"] for x in alice.get(f"/api/recordings/{scored['rid']}/detection-reports").json()] == [rep["id"]]


def test_dashboard_and_dataset_from_real_data_only(alice, bob, scored):
    d = alice.get("/api/detection-analysis/overview").json()
    t = d["totals"]
    assert t["recordings_analysed"] >= 1 and t["rejected"] >= 1 and t["missed_reported"] >= 1
    assert d["metrics"] is None and "test set" in d["metrics_note"]
    assert any(fa["incident"]["state"] == "rejected" for fa in d["false_alarms"])
    assert any(m["report"]["id"] == scored["missed_id"] for m in d["missed"])
    ws = {w["category"]: w for w in d["weaknesses"]}
    assert all(w["status"] in ("confirmed_by_investigators", "linked_to_reviewed_cases", "ai_suggested") for w in ws.values())
    assert bob.get("/api/detection-analysis/overview").json()["totals"] == {} or \
        scored["rid"] not in [r["recording_id"] for r in bob.get("/api/detection-analysis/overview").json()["recordings"]]
    rows = alice.get("/api/detection-analysis/dataset").json()["rows"]
    labels = {(r["kind"], r["label"]) for r in rows}
    assert ("incident_review", "no_fight") in labels and ("missed_incident", "fight") in labels
    assert not any(r["decision"] == "withdrawn" for r in rows)
    csv = alice.get("/api/detection-analysis/dataset", params={"fmt": "csv"})
    assert csv.status_code == 200 and "model_max_score" in csv.text


def test_frames_and_removed_movinet(alice, bob, scored):
    f = alice.get(f"/api/recordings/{scored['rid']}/frame", params={"t": 3.2, "w": 320})
    assert f.status_code == 200 and f.headers["content-type"] == "image/jpeg" and f.content[:2] == b"\xff\xd8"
    assert bob.get(f"/api/recordings/{scored['rid']}/frame", params={"t": 3}).status_code == 404
    assert alice.get("/api/experimental/status").status_code == 404
    assert alice.post(f"/api/recordings/{scored['rid']}/experimental/movinet", json={}).status_code in (404, 405)
    from app.db import session_scope
    with session_scope() as db:  # MoViNet's old tables are kept (data preserved), just unused
        assert db.execute(text("SELECT to_regclass('public.experimental_predictions')")).scalar() is not None
        assert db.scalar(select(func.count()).select_from(text("experimental_predictions"))) == 0
