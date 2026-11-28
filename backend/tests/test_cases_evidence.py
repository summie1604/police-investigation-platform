"""Case isolation, evidence intake, SHA-256, immutability, custody, concurrency."""

import hashlib
import os
import stat
import threading
from pathlib import Path

from sqlalchemy import select

from tests.conftest import FIXTURES, Client, new_case

VIDEO = FIXTURES / "cam1_20s.mp4"


def test_case_lifecycle_and_members(alice, bob, users):
    case = new_case(alice, incident_location="High St", incident_start="2026-11-20T20:00:00Z")
    assert case["my_role"] == "lead" and case["status"] == "open"
    cid = case["id"]
    assert alice.patch(f"/api/cases/{cid}", json={"status": "under_investigation"}).status_code == 200
    assert alice.patch(f"/api/cases/{cid}", json={"status": "archived"}).status_code == 409  # invalid transition
    r = alice.post(f"/api/cases/{cid}/members", json={"user_id": str(users["bob"]), "case_role": "viewer"})
    assert r.status_code == 201
    assert bob.get(f"/api/cases/{cid}").status_code == 200
    assert bob.post(f"/api/cases/{cid}/notes", json={"body": "viewer note"}).status_code == 403
    assert bob.patch(f"/api/cases/{cid}", json={"title": "hijack"}).status_code == 403
    assert alice.post(f"/api/cases/{cid}/notes", json={"body": "Witness says 20:05"}).status_code == 201
    hist = alice.get(f"/api/cases/{cid}/history").json()
    assert {"case.create", "case.update", "case.member.add", "case.note.add"} <= {h["action"] for h in hist}
    # cannot remove last lead
    assert alice.delete(f"/api/cases/{cid}/members/{users['alice']}").status_code == 400


def test_upload_hash_immutability_and_custody(alice):
    case = new_case(alice)
    r = alice.upload(case["id"], VIDEO, "../../etc/cam1 export.mp4", description="DVR export")
    assert r.status_code == 201, r.text
    ev = r.json()
    expected = hashlib.sha256(VIDEO.read_bytes()).hexdigest()
    assert ev["sha256"] == expected and ev["size_bytes"] == VIDEO.stat().st_size
    assert ev["original_filename"] == "cam1 export.mp4"  # path components stripped
    assert ev["evidence_number"] == "EV-0001"
    rec = ev["recording"]
    assert rec["width"] == 960 and abs(rec["duration_s"] - 20) < 1 and rec["fps"] > 25
    assert ev["processing_status"] == "ready"

    from app import storage
    from app.db import session_scope
    from app.models import EvidenceItem
    with session_scope() as db:
        item = db.get(EvidenceItem, __import__("uuid").UUID(ev["id"]))
        p = storage.path_for(item.storage_key)
    assert p.is_relative_to(storage.root()) and ".." not in str(p) and "etc" not in p.name
    assert p.read_bytes() == VIDEO.read_bytes()  # stored byte-for-byte
    assert not (os.stat(p).st_mode & stat.S_IWUSR)  # read-only on disk

    # content download is byte-identical and logged
    got = alice.get(f"/api/evidence/{ev['id']}/content?download=true")
    assert got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == expected
    part = alice.get(f"/api/evidence/{ev['id']}/content", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == VIDEO.read_bytes()[100:200]

    v = alice.post(f"/api/evidence/{ev['id']}/verify").json()
    assert v["ok"] is True and v["observed_sha256"] == expected
    actions = [c["action"] for c in alice.get(f"/api/evidence/{ev['id']}/custody").json()]
    assert actions[:2] == ["uploaded", "probed"] and "downloaded" in actions and "hash_verified" in actions


def test_tampering_is_detected(alice):
    case = new_case(alice)
    ev = alice.upload(case["id"], VIDEO).json()
    from app import storage
    from app.db import session_scope
    from app.models import EvidenceItem
    with session_scope() as db:
        p = storage.path_for(db.get(EvidenceItem, __import__("uuid").UUID(ev["id"])).storage_key)
    os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    with open(p, "ab") as f:  # simulate out-of-band tampering
        f.write(b"tamper")
    v = alice.post(f"/api/evidence/{ev['id']}/verify").json()
    assert v["ok"] is False and v["observed_sha256"] != v["expected_sha256"]
    assert alice.get(f"/api/evidence/{ev['id']}/custody").json()[-1]["action"] == "hash_mismatch"


def test_rejects_disallowed_types_and_empty(alice, tmp_path):
    case = new_case(alice)
    exe = tmp_path / "payload.exe"
    exe.write_bytes(b"MZ\x90\x00")
    assert alice.upload(case["id"], exe).status_code == 415
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    assert alice.upload(case["id"], empty).status_code == 400
    assert alice.get(f"/api/cases/{case['id']}/evidence").json() == []


def test_undecodable_video_is_kept_and_flagged(alice, tmp_path):
    case = new_case(alice)
    bad = tmp_path / "dvr_export.dav"
    bad.write_bytes(os.urandom(4096))
    ev = alice.upload(case["id"], bad).json()
    assert ev["processing_status"] == "invalid" and "Stored as original evidence" in ev["status_message"]
    assert ev["sha256"] == hashlib.sha256(bad.read_bytes()).hexdigest()


def test_case_isolation_everywhere(alice, bob):
    case = new_case(alice)
    ev = alice.upload(case["id"], VIDEO).json()
    cid, eid, rid = case["id"], ev["id"], ev["recording"]["id"]
    for url in [f"/api/cases/{cid}", f"/api/cases/{cid}/evidence", f"/api/evidence/{eid}",
                f"/api/evidence/{eid}/content", f"/api/evidence/{eid}/custody", f"/api/recordings/{rid}",
                f"/api/recordings/{rid}/tracks", f"/api/recordings/{rid}/playback", f"/api/cases/{cid}/timeline",
                f"/api/cases/{cid}/events", f"/api/cases/{cid}/history", f"/api/cases/{cid}/reports",
                f"/api/cases/{cid}/assistant/messages"]:
        assert bob.get(url).status_code == 404, url
    assert bob.post(f"/api/evidence/{eid}/verify").status_code == 404
    assert bob.post(f"/api/recordings/{rid}/analyse", json={}).status_code == 404
    assert bob.post(f"/api/cases/{cid}/assistant/ask", json={"question": "what happened?"}).status_code == 404
    assert bob.upload(cid, VIDEO).status_code == 404
    assert cid not in [c["id"] for c in bob.get("/api/cases").json()]


def test_concurrent_uploads_by_multiple_investigators(app, alice, users):
    case = new_case(alice)
    alice.post(f"/api/cases/{case['id']}/members", json={"user_id": str(users["vera"]), "case_role": "investigator"})
    clients = [Client(app, "alice"), Client(app, "vera"), Client(app, "alice"), Client(app, "vera")]
    results, errors = [], []

    def go(c):
        try:
            results.append(c.upload(case["id"], VIDEO))
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and all(r.status_code == 201 for r in results), [r.text for r in results]
    numbers = sorted(r.json()["evidence_number"] for r in results)
    assert numbers == ["EV-0001", "EV-0002", "EV-0003", "EV-0004"]


def test_metadata_start_lock_and_correction(alice):
    case = new_case(alice)
    ev = alice.upload(case["id"], VIDEO).json()
    rid = ev["recording"]["id"]
    assert alice.post(f"/api/recordings/{rid}/timestamp-corrections",
                      json={"offset_seconds": 30, "reason": "camera fast"}).status_code == 409  # no start yet
    r = alice.patch(f"/api/evidence/{ev['id']}/metadata", json={"reported_start": "2026-11-20T20:00:00Z",
                                                                "camera_label": "Front door"})
    assert r.status_code == 200 and r.json()["recording"]["start_source"] == "investigator"
    # second change is refused — must be a correction, preserving the original value
    assert alice.patch(f"/api/evidence/{ev['id']}/metadata",
                       json={"reported_start": "2026-11-20T21:00:00Z"}).status_code == 409
    c = alice.post(f"/api/recordings/{rid}/timestamp-corrections",
                   json={"offset_seconds": -95, "reason": "DVR clock 95 s fast vs NTP", "basis": "phone photo"})
    assert c.status_code == 201
    rec = alice.get(f"/api/recordings/{rid}").json()
    assert rec["reported_start"].startswith("2026-11-20T20:00:00")
    assert rec["corrected_start"].startswith("2026-11-20T19:58:25") and rec["active_offset_seconds"] == -95


def test_investigator_reported_event(alice, bob):
    case = new_case(alice)
    ev = alice.upload(case["id"], VIDEO).json()
    r = alice.post(f"/api/cases/{case['id']}/events", json={"recording_id": ev["recording"]["id"], "event_type": "vehicle_stop",
                                                            "media_start": 4.0, "description": "White van stops at gate"})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["certainty"] == "investigator_reported" and e["detection_method"] == "manual"
    other = new_case(bob)
    assert bob.post(f"/api/cases/{other['id']}/events", json={"recording_id": ev["recording"]["id"], "event_type": "x_y",
                                                              "media_start": 1, "description": "cross-case"}).status_code == 404
