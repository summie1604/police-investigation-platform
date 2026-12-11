"""Experimental firearm detector (docs/20, phase 2): off by default, pinned weights or "unavailable", firearm only,
person-linked detections, the temporal vote, its own worker, strict separation from X3D-M and from the theft
detector, detector-scoped append-only reviews. The episode logic is tested with a stand-in model so it is exact;
one smoke test runs the real pinned checkpoint when it is installed."""

from __future__ import annotations

import uuid

import numpy as np
import pytest
from sqlalchemy import select, text

from tests.conftest import FIXTURES, new_case, run_worker_until_idle


STEP = 0.2


def _obs(track, rec, t0, t1, box_at):
    from app.models import TrackObservation
    out, t, k = [], t0, 0
    while t <= t1 + 1e-9:
        x1, y1, x2, y2 = box_at(t)
        out.append(TrackObservation(track_id=track.id, recording_id=rec.id, media_t=round(t, 2), frame_number=k,
                                    x1=x1, y1=y1, x2=x2, y2=y2, confidence=0.9))
        t, k = t + STEP, k + 1
    return out


def _add_track(db, rec, number, cls, t0, t1, box_at):
    """A synthetic stored track (deterministic boxes every STEP seconds)."""
    from app.models import Track
    tr = Track(case_id=rec.case_id, recording_id=rec.id, track_number=number, class_name=cls, first_media_t=t0,
               last_media_t=t1, observation_count=0, max_confidence=0.9, mean_confidence=0.9)
    db.add(tr)
    db.flush()
    obs = _obs(tr, rec, t0, t1, box_at)
    db.add_all(obs)
    tr.observation_count = len(obs)
    return tr

DET = "weapon"
P1 = (400, 100, 500, 300)     # crop with 25% margin -> 300 x 200 px
P3 = (700, 200, 760, 320)     # crop -> 180 x 120 px


class _Arr:
    def __init__(self, a): self.a = np.asarray(a, dtype=float).reshape(-1, 4) if len(a) and np.ndim(a[0]) else np.asarray(a, dtype=float)
    def cpu(self): return self
    def numpy(self): return self.a


class _Res:
    def __init__(self, boxes, confs):
        self.boxes = type("B", (), {"xyxy": _Arr(boxes), "conf": _Arr(confs)})()


class FakeGunModel:
    """Flags an object in the crops of synthetic persons P1 and P3 only (recognised by crop size); never in full frames."""
    def __call__(self, imgs, **kw):
        batch = imgs if isinstance(imgs, list) else [imgs]
        out = []
        for im in batch:
            if im.shape[:2] == (300, 200):
                out.append(_Res([[60, 120, 90, 150]], [0.81]))
            elif im.shape[:2] == (180, 120):
                out.append(_Res([[20, 40, 40, 60]], [0.66]))
            else:
                out.append(_Res(np.zeros((0, 4)), []))
        return out


@pytest.fixture
def fake_model(monkeypatch):
    from app.services.detectors import weapon
    monkeypatch.setattr(weapon, "load_model", lambda: (FakeGunModel(), "cpu"))


@pytest.fixture(scope="module")
def scene(alice, users):
    """A real analysed recording plus synthetic people: P1 visible 4-8 s, P3 visible only around 10 s."""
    from app.db import session_scope
    from app.models import Recording
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    rid = ev["recording"]["id"]
    alice.post(f"/api/recordings/{rid}/analyse", json={"events": ["running"]})
    run_worker_until_idle()
    with session_scope() as db:
        rec = db.get(Recording, uuid.UUID(rid))
        _add_track(db, rec, 9201, "person", 4.0, 8.0, lambda t: P1)
        _add_track(db, rec, 9203, "person", 10.0, 10.2, lambda t: P3)
    return {"case": case, "rid": rid}


def _set(admin, value):
    return admin.put("/api/settings/experimental_weapon", json={"value": value})


def _counts(db):
    return {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in
            ("x3d_runs", "x3d_predictions", "fight_labels", "events", "analyst_findings")}


def test_off_by_default_firearm_only_and_pinned():
    from app.db import session_scope
    from app.services import detectors
    from app.services.detectors import weapon
    with session_scope() as db:
        assert detectors.setting(db, DET) == {"enabled": False, "vision_enabled": False, "min_score": 0.77}
    assert weapon.CONFIG["classes"] == ["firearm"] and weapon.WEAPON_CLASS == 1
    assert "does not detect knives" in weapon.DISCLAIMER and "knives" in weapon.SUMMARY
    assert len(weapon.EXPECTED_SHA256) == 64


def test_missing_or_altered_weights_make_it_unavailable(alice, admin, scene, monkeypatch, tmp_path):
    from app.config import get_settings
    from app.services.detectors import weapon
    monkeypatch.setattr(get_settings(), "weapon_weights", str(tmp_path / "missing.pt"))
    assert weapon.availability()["available"] is False
    bad = tmp_path / "altered.pt"
    bad.write_bytes(b"not the approved checkpoint")
    monkeypatch.setattr(get_settings(), "weapon_weights", str(bad))
    av = weapon.availability()
    assert av["available"] is False and "hash does not match" in av["problems"][0]
    assert _set(admin, {"enabled": True}).status_code == 200
    r = alice.post(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}/run")
    assert r.status_code == 409 and "Not available" in r.json()["detail"]
    with pytest.raises(RuntimeError, match="unavailable"):
        weapon.load_model()
    _set(admin, {"enabled": False})


def test_frame_detections_are_mapped_back_and_must_touch_a_person(fake_model):
    from app.services.detectors import weapon
    frame = np.zeros((540, 960, 3), np.uint8)
    model, dev = weapon.load_model()
    dets = weapon.frame_detections(model, dev, frame, [("p1", list(P1)), ("far", [10, 10, 30, 60])])
    assert len(dets) == 1 and dets[0]["person"] == "p1" and dets[0]["source"] == "crop"
    assert dets[0]["box"] == [410.0, 170.0, 440.0, 200.0]          # crop coordinates mapped back to the frame
    lone = weapon.frame_detections(model, dev, frame, [("far", [10, 10, 30, 60])])
    assert lone == []                                              # nothing is reported away from a person


def test_vote_and_episodes_on_synthetic_people(scene, fake_model):
    from app import storage
    from app.db import session_scope
    from app.models import Recording
    from app.services.detectors import weapon
    with session_scope() as db:
        rec = db.get(Recording, uuid.UUID(scene["rid"]))
        eps, stats = weapon.detect(db, rec, str(storage.path_for(rec.evidence.storage_key)), lambda *a: None)
    assert [e["track_ids"][0]["track_number"] for e in eps] == [9201]      # P3's 1-2 hits fail the vote
    (e,) = eps
    assert 3.9 <= e["start"] <= 4.6 and 7.4 <= e["end"] <= 8.1 and e["score"] == 0.81 and e["kind"] == "possible_firearm"
    cues = {c["key"]: c for c in e["cues"]}
    assert cues["repeated"]["value"] >= 8 and cues["size"]["value"] == 30 and cues["size"]["met"] is True
    assert all(c["evidence_status"] in ("measured", "insufficient") for c in e["cues"])
    assert "not a" not in e["title"].lower() and "Phones" in e["explanation"]
    roles = {b["role"] for b in e["boxes"][f"{e['frame_times'][1]:.1f}"]}
    assert roles == {"person", "weapon"} and stats["frames_checked"] >= 39


def test_runs_on_its_own_worker_without_touching_other_detectors(alice, admin, bob, scene, fake_model):
    from app.db import session_scope
    from app.models import DetectorDetection
    from worker.runner import run_one
    assert _set(admin, {"enabled": True}).status_code == 200
    with session_scope() as db:
        before = _counts(db)
        others = db.execute(text("SELECT count(*) FROM detector_detections WHERE detector <> 'weapon'")).scalar()
    assert alice.post(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}/run").status_code == 202
    assert run_one("standard") is False
    assert run_one("vehicle-worker", ["vehicle_interaction_analyse"]) is False
    assert run_one("weapon-worker", ["weapon_analyse"]) is True
    o = alice.get(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}").json()
    assert o["run"]["status"] == "completed" and len(o["detections"]) == 1
    d = o["detections"][0]
    assert d["detector"] == DET and d["state"] == "potential" and o["weights_sha256"]
    with session_scope() as db:
        assert _counts(db) == before
        assert db.execute(text("SELECT count(*) FROM detector_detections WHERE detector <> 'weapon'")).scalar() == others
        assert {x.detector for x in db.execute(select(DetectorDetection).where(DetectorDetection.recording_id == uuid.UUID(scene["rid"]))).scalars()} == {DET}
    url = f"/api/experimental-detectors/{DET}/detections/{d['id']}/reviews"
    assert alice.post(f"/api/experimental-detectors/vehicle_interaction/detections/{d['id']}/reviews", json={"decision": "rejected"}).status_code == 404
    assert bob.post(url, json={"decision": "rejected"}).status_code == 404
    first = alice.post(url, json={"decision": "rejected", "comment": "a phone"}).json()
    second = alice.post(url, json={"decision": "confirmed"}).json()
    assert second["supersedes_id"] == first["id"]
    o = alice.get(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}").json()
    assert o["counts"]["confirmed"] == 1 and o["detections"][0]["score"] == 0.81   # the model output is never changed
    _set(admin, {"enabled": False})


def test_display_threshold_hides_low_scores_but_keeps_them(alice, admin, scene, fake_model):
    """Scores are 0-1. Episodes below the display threshold stay stored (audit) but are not shown, counted, passed to
    Investigation results, or described; reviewed episodes are never hidden."""
    from app.db import session_scope
    from app.models import DetectorDetection
    from worker.runner import run_one
    assert _set(admin, {"enabled": True, "min_score": 77}).status_code == 422          # a percentage is rejected
    assert _set(admin, {"enabled": True, "min_score": 0.2}).status_code == 422         # below the per-frame cut-off
    assert _set(admin, {"enabled": True, "min_score": True}).status_code == 422
    assert _set(admin, {"enabled": True, "min_score": 0.9}).status_code == 200
    try:
        assert admin.get("/api/settings").json()["experimental_detectors"]["experimental_weapon"]["setting"]["min_score"] == 0.9
        o = alice.get(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}").json()
        assert len(o["detections"]) == 1 and o["hidden_below_threshold"] == 0      # the reviewed 0.81 episode stays
        assert alice.post(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}/run").status_code == 202
        assert run_one("weapon-worker", ["weapon_analyse"]) is True
        o = alice.get(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}").json()
        assert o["detections"] == [] and o["hidden_below_threshold"] == 1 and o["display_threshold"] == 0.9
        assert o["counts"]["identified"] == 0
        assert o["run"]["stats"]["below_display_threshold"] == 1 and o["run"]["detections"] == 1
        with session_scope() as db:                                              # stored for audit, never described
            stored = db.get(DetectorDetection, uuid.UUID(o["run"]["id"])) or db.execute(
                select(DetectorDetection).where(DetectorDetection.run_id == uuid.UUID(o["run"]["id"]))).scalar_one()
            assert stored.score == 0.81 and stored.vision is None
        inv = alice.get(f"/api/recordings/{scene['rid']}/investigation").json()
        w = next(c for c in inv["capabilities"] if c["key"] == DET)
        assert w["status"] == "none" and "below the 0.9 display threshold" in w["finding"] and w["count"] == 0
        assert not any(r["source"] == DET for r in inv["timeline"])
        # roadmap Phase 2: lowering the setting does not change what the earlier run shows (it keeps the 0.9 it applied)
        assert _set(admin, {"enabled": True, "min_score": 0.8}).status_code == 200
        o = alice.get(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}").json()
        assert o["detections"] == [] and o["display_threshold"] == 0.9 and o["display_threshold_source"] == "run"
        assert alice.post(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}/run").status_code == 202
        assert run_one("weapon-worker", ["weapon_analyse"]) is True                # a new run applies 0.8 and shows it
        o = alice.get(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}").json()
        assert len(o["detections"]) == 1 and o["detections"][0]["score"] == 0.81 and o["display_threshold"] == 0.8
    finally:
        _set(admin, {"enabled": False})


@pytest.mark.skipif(not __import__("pathlib").Path(__file__).resolve().parents[1].joinpath(
    "models/experimental/weapon/cctv_gun_detector.pt").exists(), reason="pinned PAWS checkpoint not installed")
def test_real_checkpoint_smoke(alice, admin, scene):
    from app.services.detectors import weapon
    from worker.runner import run_one
    model, _ = weapon.load_model()
    assert model.names[weapon.WEAPON_CLASS] == "weapon"
    assert weapon.availability()["weights_sha256"] == weapon.EXPECTED_SHA256
    assert _set(admin, {"enabled": True}).status_code == 200
    assert alice.post(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}/run").status_code == 202
    assert run_one("weapon-worker", ["weapon_analyse"]) is True
    o = alice.get(f"/api/recordings/{scene['rid']}/experimental-detectors/{DET}").json()
    assert o["run"]["status"] == "completed" and o["run"]["stats"]["frames_checked"] >= 39
    _set(admin, {"enabled": False})
