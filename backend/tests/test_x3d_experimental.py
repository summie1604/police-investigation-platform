"""X3D-M fight detector integration: admin switch (on by default in a real install), isolation from the standard and
analyst workers, separate storage, access control, cancel/retry, failure handling, automatic chaining after analysis.
Runs the real isolated model on a 20 s fixture."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from tests.conftest import FIXTURES, new_case, run_worker_until_idle

BACKEND = Path(__file__).parent.parent
pytestmark = pytest.mark.skipif(not ((BACKEND / ".venv-x3d" / "bin" / "python").exists()
                                     and (BACKEND / "models" / "x3d_m" / "x3d_m_best.pt").is_file()),
                                reason="isolated X3D-M environment/weights absent")
ENABLE = {"enabled": True}


def run_worker(types, max_jobs=10) -> int:
    from worker.runner import run_one
    n = 0
    while n < max_jobs and run_one("w-" + "-".join(types), types):
        n += 1
    return n


def set_enabled(admin, on: bool):
    r = admin.put("/api/settings/experimental_x3d", json={"value": ENABLE if on else {"enabled": False}})
    assert r.status_code == 200, r.text


@pytest.fixture(scope="module")
def rec(alice):
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    return {"case": case, "ev": ev, "rec_id": ev["recording"]["id"]}


@pytest.fixture(autouse=True)
def _off_after(admin):
    yield
    set_enabled(admin, False)


def _snapshot(ev_id):
    from app.db import session_scope
    from app.models import Event, EvidenceItem, FightLabel, Recording, Track
    with session_scope() as db:
        ev = db.get(EvidenceItem, ev_id)
        rid = db.scalar(select(Recording.id).where(Recording.evidence_id == ev.id))
        return (db.scalar(select(func.count()).select_from(Event).where(Event.recording_id == rid)),
                db.scalar(select(func.count()).select_from(Track).where(Track.recording_id == rid)),
                db.scalar(select(func.count()).select_from(FightLabel)),
                ev.processing_status, ev.status_message)


def test_default_off_admin_only_and_config_fixed(alice, sam, admin, rec):
    from app.db import session_scope
    from app.models import SystemSetting
    from app.services import experimental_x3d
    with session_scope() as db:  # a fresh install has no row: fight detection is OFF until its licence is cleared
        row = db.get(SystemSetting, "experimental_x3d")
        saved = dict(row.value)
        db.delete(row)
    with session_scope() as db:
        assert experimental_x3d.setting(db)["enabled"] is False
        db.add(SystemSetting(key="experimental_x3d", value=saved))
    st = alice.get("/api/experimental/x3d/status").json()
    assert st["enabled"] is False and st["config"]["crop"] == "centre"
    assert st["config"] == {"num_frames": 32, "window_s": 4.0, "stride_s": 2.0, "sample_step_s": 0.125, "size": 224,
                            "crop": "centre", "normalise": {"mean": 0.45, "std": 0.225}, "review_threshold": 0.7, "merge_s": 20.0}
    assert alice.post(f"/api/recordings/{rec['rec_id']}/experimental/x3d").status_code == 403
    assert alice.post(f"/api/recordings/{rec['rec_id']}/fight-detection/run").status_code == 403
    assert alice.put("/api/settings/experimental_x3d", json={"value": ENABLE}).status_code == 403
    assert sam.put("/api/settings/experimental_x3d", json={"value": ENABLE}).status_code == 403
    assert admin.put("/api/settings/experimental_x3d", json={"value": {**ENABLE, "threshold": 0.5}}).status_code == 422
    set_enabled(admin, True)
    s = admin.get("/api/settings").json()
    assert s["experimental_x3d"]["enabled"] is True and "experimental_movinet" not in s
    assert s["experimental_x3d"]["availability"]["available"] is True, s["experimental_x3d"]["availability"]


def test_isolated_run_separate_storage_and_nothing_else_changes(alice, admin, rec):
    alice.post(f"/api/recordings/{rec['rec_id']}/analyse", json={"events": ["altercation"]})
    run_worker_until_idle()
    before = _snapshot(rec["ev"]["id"])
    set_enabled(admin, True)
    r = alice.post(f"/api/recordings/{rec['rec_id']}/experimental/x3d")
    assert r.status_code == 202, r.text
    run = r.json()
    assert run["detector"] == "x3d_m" and run["status"] == "queued"
    # neither the standard worker nor the analyst worker picks it up
    run_worker_until_idle()
    assert run_worker(["detection_analysis"]) == 0
    assert alice.get(f"/api/experimental/x3d/runs/{run['id']}").json()["status"] == "queued"
    assert run_worker(["x3d_analyse"]) == 1
    d = alice.get(f"/api/experimental/x3d/runs/{run['id']}").json()
    assert d["status"] == "completed", d
    assert d["runtime"]["opencv"] == "5.0.0" and d["runtime"]["torch"] == "2.14.1"
    assert d["weights_sha256"].startswith("5b8e4f95") and d["windows_scored"] == len(d["predictions"]) == 8
    p = d["predictions"][0]
    assert 0 <= p["window_start"] < 0.1 and abs(p["window_end"] - p["window_start"] - 4.0) < 1e-6 and p["experimental"] is True
    assert all(abs(b["window_start"] - a["window_start"] - 2.0) < 0.1 for a, b in zip(d["predictions"], d["predictions"][1:]))
    assert abs(p["class_scores"]["violent"] + p["class_scores"]["non-violent"] - 1) < 1e-4
    assert all(x["flagged_for_review"] == (x["violent_score"] >= 0.7) for x in d["predictions"])
    # events, tracks, labels and evidence state unchanged; original intact; predictions append-only
    assert _snapshot(rec["ev"]["id"]) == before
    assert alice.post(f"/api/evidence/{rec['ev']['id']}/verify").json()["ok"] is True
    from app.db import session_scope
    with pytest.raises(Exception, match="append-only"):
        with session_scope() as db:
            db.execute(text("DELETE FROM x3d_predictions WHERE run_id = :r"), {"r": run["id"]})
    c = alice.get(f"/api/experimental/x3d/runs/{run['id']}/comparison").json()
    assert c["experimental"] and "not accuracy" in c["disclaimer"] and c["aggregation"]["threshold"] == 0.7
    rec["run_id"] = run["id"]


def test_access_control(bob, rec):
    rid = rec.get("run_id")
    assert rid
    for url in (f"/api/experimental/x3d/runs/{rid}", f"/api/experimental/x3d/runs/{rid}/comparison",
                f"/api/recordings/{rec['rec_id']}/experimental/x3d/runs"):
        assert bob.get(url).status_code == 404
    assert bob.post(f"/api/recordings/{rec['rec_id']}/experimental/x3d").status_code == 404


def test_cancel_retry_disable_while_queued(alice, admin, rec):
    set_enabled(admin, True)
    run = alice.post(f"/api/recordings/{rec['rec_id']}/experimental/x3d").json()
    assert alice.post(f"/api/experimental/x3d/runs/{run['id']}/cancel").json()["status"] == "cancelled"
    again = alice.post(f"/api/experimental/x3d/runs/{run['id']}/retry").json()
    assert again["id"] != run["id"]
    set_enabled(admin, False)
    assert run_worker(["x3d_analyse"]) == 1
    d = alice.get(f"/api/experimental/x3d/runs/{again['id']}").json()
    assert d["status"] == "cancelled" and "disabled" in d["message"] and d["predictions"] == []


def test_isolated_process_failure_is_recorded_and_harms_nothing(alice, admin, rec, monkeypatch):
    from app.services import experimental_x3d
    before = _snapshot(rec["ev"]["id"])
    set_enabled(admin, True)
    run = alice.post(f"/api/recordings/{rec['rec_id']}/experimental/x3d").json()
    py = str(BACKEND / ".venv-x3d" / "bin" / "python")
    monkeypatch.setattr(experimental_x3d, "_command", lambda video: [py, "-I", "-c",
                        "import json; print(json.dumps({'type': 'error', 'error': 'simulated failure'})); raise SystemExit(2)"])
    run_worker(["x3d_analyse"])
    d = alice.get(f"/api/experimental/x3d/runs/{run['id']}").json()
    assert d["status"] == "failed" and "simulated failure" in d["message"] and d["predictions"] == []
    assert alice.get(f"/api/jobs/{d['job_id']}").json()["status"] == "failed"
    assert _snapshot(rec["ev"]["id"]) == before


def test_runs_automatically_after_analysis(alice, admin):
    """With fight detection on, finishing a recording's analysis queues X3D-M on its own worker."""
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    set_enabled(admin, True)
    alice.post(f"/api/recordings/{ev['recording']['id']}/analyse", json={"events": ["running"]})
    run_worker_until_idle()
    runs = alice.get(f"/api/recordings/{ev['recording']['id']}/experimental/x3d/runs").json()
    assert len(runs) == 1 and runs[0]["status"] == "queued"
    alice.post(f"/api/experimental/x3d/runs/{runs[0]['id']}/cancel")


def test_x3d_device_setting_is_passed_to_the_subprocess(monkeypatch):
    """docs/25 §3.5: the X3D-M subprocess device is configurable (default auto = unchanged behaviour)."""
    from pathlib import Path

    from app.config import get_settings
    from app.services import experimental_x3d
    cmd = experimental_x3d._command(Path("/tmp/x.mp4"))
    assert cmd[-2:] == ["--device", "auto"]
    monkeypatch.setattr(get_settings(), "x3d_device", "cpu")
    assert experimental_x3d._command(Path("/tmp/x.mp4"))[-2:] == ["--device", "cpu"]
