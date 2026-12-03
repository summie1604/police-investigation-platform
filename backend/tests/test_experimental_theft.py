"""Experimental item-handling (theft) detector (docs/20, phase 3): off by default, rule-based (no weights, no
OPear), the rules on a synthetic video with known movement, its own worker, separation from X3D-M and the other
detectors, detector-scoped append-only reviews."""

from __future__ import annotations

import uuid

import numpy as np
import pytest
from sqlalchemy import select, text

from tests.conftest import FIXTURES, new_case, run_worker_until_idle

DET = "theft"
FPS, SECS = 10, 15
A = (100, 100, 160, 260)      # stands still; upper body keeps changing ("handling")
C = (450, 100, 510, 260)      # stands still; nothing moves


def _b(t):                    # walks to the right along the bottom
    return (300 + 20 * t, 280, 340 + 20 * t, 350)


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    import cv2
    path = str(tmp_path_factory.mktemp("theft") / "synthetic.avi")
    w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), FPS, (640, 360))
    rng = np.random.default_rng(7)
    for k in range(FPS * SECS):
        t = k / FPS
        f = np.full((360, 640, 3), 90, np.uint8)
        x1, y1, x2, y2 = A
        f[y1:y2, x1:x2] = 140
        f[y1:y1 + 96, x1:x2] = rng.integers(0, 255, (96, x2 - x1, 3), dtype=np.uint8)   # busy upper 60%
        x1, y1, x2, y2 = C
        f[y1:y2, x1:x2] = 170
        bx1, by1, bx2, by2 = (int(v) for v in _b(t))
        f[by1:by2, bx1:bx2] = rng.integers(0, 255, (by2 - by1, bx2 - bx1, 3), dtype=np.uint8)
        w.write(f)
    w.release()

    def obs(fn):
        return [(round(i / 5, 2), *fn(i / 5)) for i in range(5 * SECS)]
    people = {"A": {"number": 1, "obs": obs(lambda t: A)}, "B": {"number": 2, "obs": obs(_b)},
              "C": {"number": 3, "obs": obs(lambda t: C)}}
    return path, people


def test_off_by_default_rule_based_and_no_research_model():
    from pathlib import Path

    from app.db import session_scope
    from app.services import detectors
    from app.services.detectors import theft
    with session_scope() as db:
        assert detectors.setting(db, DET) == {"enabled": False, "vision_enabled": False}
    assert theft.availability() == {"available": True, "problems": [], "weights_sha256": None}
    assert "does not recognise theft" in theft.SUMMARY and "never evidence of theft" in theft.DISCLAIMER
    root = Path(__file__).resolve().parents[1] / "app"
    src = "".join(p.read_text().lower() for p in root.rglob("*.py"))
    for ref in ("opear/videomae", "videomaeforvideoclassification", "police-model-research"):
        assert ref not in src, ref                                          # the CC BY-NC baseline cannot be loaded


def test_rules_on_a_synthetic_video(synth):
    from app.services.detectors import theft
    path, people = synth
    eps, stats = theft.find_episodes(people, path, float(SECS))
    assert [e["track_ids"][0]["track_number"] for e in eps] == [1]           # only the busy, still person
    (e,) = eps
    assert e["kind"] == "item_handling" and e["start"] == 0.0 and e["end"] >= 14.0
    cues = {c["key"]: c for c in e["cues"]}
    assert cues["stayed"]["met"] and cues["handling"]["met"] and cues["handling"]["value"] >= 0.03
    assert e["score"] == sum(c["met"] for c in e["cues"])
    assert "Browsing" in e["explanation"] and "theft" not in e["title"].lower()
    assert stats["stays"] >= 2                                              # A and C both stood still


def test_runs_on_its_own_worker_and_reviews_stay_separate(alice, admin, bob, users):
    from app.db import session_scope
    from app.models import DetectorDetection, DetectorRun, Job
    from worker.runner import run_one
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    rid = ev["recording"]["id"]
    assert alice.post(f"/api/recordings/{rid}/experimental-detectors/{DET}/run").status_code == 403   # off
    alice.post(f"/api/recordings/{rid}/analyse", json={"events": ["running"]})
    run_worker_until_idle()
    with session_scope() as db:
        assert db.execute(select(DetectorRun).where(DetectorRun.recording_id == uuid.UUID(rid))).first() is None
        before = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in ("x3d_runs", "x3d_predictions", "fight_labels", "events")}
    assert admin.put("/api/settings/experimental_theft", json={"value": {"enabled": True}}).status_code == 200
    assert alice.post(f"/api/recordings/{rid}/experimental-detectors/{DET}/run").status_code == 202
    with session_scope() as db:
        jid = db.execute(select(Job.id).where(Job.job_type == "theft_analyse", Job.status == "queued")).scalar_one()
    run_one("standard"); run_one("weapon-worker", ["weapon_analyse"])
    with session_scope() as db:
        assert db.get(Job, jid).status == "queued"                                         # nobody else takes it
    assert run_one("theft-worker", ["theft_analyse"]) is True
    o = alice.get(f"/api/recordings/{rid}/experimental-detectors/{DET}").json()
    assert o["run"]["status"] == "completed" and o["run"]["stats"]["people_tracks"] >= 1
    with session_scope() as db:
        assert {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in before} == before
        run = db.get(DetectorRun, uuid.UUID(o["run"]["id"]))
        uid = run.created_by
        # a stored episode so the review workflow can be exercised regardless of what the clip contains
        d = DetectorDetection(run_id=run.id, detector=DET, case_id=run.case_id, evidence_id=run.evidence_id,
                              recording_id=run.recording_id, number=99, media_start=1.0, media_end=9.0,
                              kind="item_handling", score=2.0, title="Person handled something at one spot for 8 s",
                              explanation="test", track_ids=[], cues=[], frame_times=[0.0, 5.0, 10.0])
        db.add(d)
        db.flush()
        did = str(d.id)
    url = f"/api/experimental-detectors/{DET}/detections/{did}/reviews"
    assert alice.post(f"/api/experimental-detectors/weapon/detections/{did}/reviews", json={"decision": "rejected"}).status_code == 404
    assert bob.post(url, json={"decision": "rejected"}).status_code == 404
    first = alice.post(url, json={"decision": "rejected", "comment": "stocking the shelf"}).json()
    assert alice.post(url, json={"decision": "confirmed"}).json()["supersedes_id"] == first["id"]
    assert uid is not None
    admin.put("/api/settings/experimental_theft", json={"value": {"enabled": False}})


def test_reasonable_lighting_is_not_listed_as_an_unmet_sign():
    """Lighting is a footage condition, not evidence: 'reasonably lit' is not shown as a failed sign or counted in
    'N of M signs met'; a dark scene is still listed. Display only, the stored detection is unchanged."""
    from types import SimpleNamespace

    from app.services.detectors import _shown_cues
    signs = [{"key": "stayed", "met": True}, {"key": "handling", "met": True}, {"key": "left_soon", "met": True}]
    lit = SimpleNamespace(cues=signs + [{"key": "dark", "met": False, "text": "The scene is reasonably lit (brightness 88 of 255)."}],
                          explanation="Person #3 stayed in place. 3 of 4 signs met. Browsing looks the same.")
    cues, expl = _shown_cues(lit)
    assert [c["key"] for c in cues] == ["stayed", "handling", "left_soon"] and "3 of 3 signs met" in expl
    assert len(lit.cues) == 4 and "3 of 4" in lit.explanation                      # stored values untouched
    dark = SimpleNamespace(cues=signs + [{"key": "dark", "met": True}], explanation="4 of 4 signs met.")
    assert len(_shown_cues(dark)[0]) == 4 and _shown_cues(dark)[1] == "4 of 4 signs met."
