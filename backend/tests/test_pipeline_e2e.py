"""End-to-end investigation workflow on real footage: upload → async analysis → tracks/events → timeline →
person search → clip → assistant → report. Uses real YOLOv8n, ByteTrack and ResNet50."""

import hashlib
import uuid

import pytest

from tests.conftest import FIXTURES, new_case, run_worker_until_idle

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def analysed(alice, users):
    case = new_case(alice, incident_start="2026-11-20T20:00:00Z", incident_end="2026-11-20T20:30:00Z",
                    incident_location="Car park")
    cid = case["id"]
    cam = alice.post("/api/cameras", json={"name": "North Entrance", "location": "north entrance gate"}).json()
    alice.post(f"/api/cases/{cid}/cameras/{cam['id']}")
    e1 = alice.upload(cid, FIXTURES / "cam1_20s.mp4", camera_id=cam["id"]).json()
    e2 = alice.upload(cid, FIXTURES / "cam2_20s.mp4", camera_label="Car park east").json()
    alice.patch(f"/api/evidence/{e1['id']}/metadata", json={"reported_start": "2026-11-20T20:05:00Z"})
    alice.patch(f"/api/evidence/{e2['id']}/metadata", json={"reported_start": "2026-11-20T20:05:10Z"})
    jobs = []
    for e in (e1, e2):
        r = alice.post(f"/api/recordings/{e['recording']['id']}/analyse",
                       json={"sample_fps": 5, "events": ["running", "fall", "altercation", "loitering"],
                             "loitering_seconds": 10})
        assert r.status_code == 202, r.text
        jobs.append(r.json())
        assert alice.get(f"/api/evidence/{e['id']}").json()["processing_status"] == "queued"  # async, not inline
    run_worker_until_idle()
    for j in jobs:
        jr = alice.get(f"/api/jobs/{j['id']}").json()
        assert jr["status"] == "succeeded", jr
    return {"case": case, "e1": e1, "e2": e2, "camera": cam}


def test_analysis_results_stored(alice, analysed):
    e1 = alice.get(f"/api/evidence/{analysed['e1']['id']}").json()
    assert e1["processing_status"] == "analysed"
    assert e1["recording"]["model_info"]["detector"]["model"] == "yolov8n.pt"
    rid = e1["recording"]["id"]
    tracks = alice.get(f"/api/recordings/{rid}/tracks").json()
    people = [t for t in tracks if t["class_name"] == "person"]
    assert people
    t = people[0]
    assert t["first_media_t"] <= t["last_media_t"] <= 20.5 and t["observation_count"] >= 3
    assert alice.get(f"/api/tracks/{t['id']}/thumbnail").headers["content-type"] == "image/jpeg"
    ov = alice.get(f"/api/recordings/{rid}/overlay", params={"start": 0, "end": 20}).json()
    assert ov["boxes"] and all(0 <= b["t"] <= 20.5 for b in ov["boxes"])
    custody = [c["action"] for c in alice.get(f"/api/evidence/{analysed['e1']['id']}/custody").json()]
    assert "analysed" in custody
    # original untouched by analysis
    assert alice.post(f"/api/evidence/{analysed['e1']['id']}/verify").json()["ok"] is True


def test_timeline_timestamps_and_corrections(alice, analysed):
    cid = analysed["case"]["id"]
    rid = analysed["e1"]["recording"]["id"]
    items = alice.get(f"/api/cases/{cid}/timeline").json()["items"]
    apps = [i for i in items if i["kind"] == "appearance" and i["source"].get("recording_id") == rid]
    a = apps[0]
    from datetime import datetime, timedelta
    expected = datetime.fromisoformat("2026-11-20T20:05:00+00:00") + timedelta(seconds=a["media_t"])
    assert datetime.fromisoformat(a["effective_time"]) == expected and a["clock_corrected"] is False
    # apply a -30 s correction: effective time shifts, reported time does not
    assert alice.post(f"/api/recordings/{rid}/timestamp-corrections",
                      json={"offset_seconds": -30, "reason": "DVR 30s fast"}).status_code == 201
    items2 = alice.get(f"/api/cases/{cid}/timeline", params={"kinds": "appearance"}).json()["items"]
    b = next(i for i in items2 if i.get("track_id") == a["track_id"])
    assert datetime.fromisoformat(b["effective_time"]) == expected - timedelta(seconds=30)
    assert b["reported_time"] == a["reported_time"] and b["clock_corrected"] is True
    # time-window filter and camera filter
    win = alice.get(f"/api/cases/{cid}/timeline", params={"start": "2026-11-20T20:05:15Z", "end": "2026-11-20T20:06:00Z",
                                                          "kinds": "appearance"}).json()["items"]
    assert all(datetime.fromisoformat(i["effective_end"] or i["effective_time"]) >=
               datetime.fromisoformat("2026-11-20T20:05:15+00:00") for i in win)
    cam_only = alice.get(f"/api/cases/{cid}/timeline", params={"camera_id": analysed["camera"]["id"],
                                                               "kinds": "appearance"}).json()["items"]
    assert cam_only and all(i["source"]["camera_id"] == analysed["camera"]["id"] for i in cam_only)


def test_event_review_workflow(alice, analysed):
    cid = analysed["case"]["id"]
    events = alice.get(f"/api/cases/{cid}/events").json()
    assert events, "loitering (10 s) should fire on 20 s clips with people present"
    e = events[0]
    assert e["detection_method"] in ("heuristic", "rule") and e["review_status"] == "pending"
    assert alice.post(f"/api/events/{e['id']}/review", json={"decision": "rejected",
                                                             "comment": "person waiting at bus stop"}).status_code == 200
    assert alice.get(f"/api/events/{e['id']}/reviews").json()[-1]["decision"] == "rejected"
    rid = e["recording_id"]
    # re-analysis would discard review work → blocked
    assert alice.post(f"/api/recordings/{rid}/analyse", json={}).status_code == 409


def test_person_search_candidates_are_case_scoped(alice, bob, analysed):
    cid = analysed["case"]["id"]
    tracks = alice.get(f"/api/cases/{cid}/tracks").json()
    q = next(t for t in tracks if t["source"]["recording_id"] == analysed["e1"]["recording"]["id"])
    r = alice.post(f"/api/tracks/{q['id']}/similar", json={"limit": 10}).json()
    assert "NOT evidence" in r["disclaimer"]
    assert r["candidates"], "cam2 has person tracks to rank"
    scores = [c["score"] for c in r["candidates"]]
    assert scores == sorted(scores, reverse=True) and all(-1 <= s <= 1 for s in scores)
    assert all(c["track"]["recording_id"] != q["recording_id"] for c in r["candidates"])
    assert all(c["decision"] == "unreviewed" for c in r["candidates"])  # never auto-confirmed
    c0 = r["candidates"][0]
    assert alice.post(f"/api/reid-candidates/{c0['candidate_id']}/decision",
                      json={"decision": "likely_same", "comment": "same jacket and bag"}).status_code == 200
    assert bob.post(f"/api/tracks/{q['id']}/similar", json={}).status_code == 404
    # a different case's tracks never appear as candidates
    other = new_case(alice)
    alice.upload(other["id"], FIXTURES / "cam2_20s.mp4")
    ids_other = {t["id"] for t in alice.get(f"/api/cases/{other['id']}/tracks").json()}
    assert not ids_other & {c["track"]["id"] for c in r["candidates"]}


def test_clip_extraction_preserves_source_and_traces_provenance(alice, analysed):
    eid = analysed["e2"]["id"]
    src_hash = analysed["e2"]["sha256"]
    r = alice.post(f"/api/evidence/{eid}/clips", json={"media_start": 2, "media_end": 6, "reason": "person enters"})
    assert r.status_code == 202
    run_worker_until_idle()
    clips = alice.get(f"/api/cases/{analysed['case']['id']}/clips").json()
    clip = next(c for c in clips if c["id"] == r.json()["id"])
    assert clip["status"] == "ready" and clip["source_sha256"] == src_hash
    assert clip["media_start"] == 2 and clip["media_end"] == 6
    data = alice.get(f"/api/clips/{clip['id']}/content").content
    assert hashlib.sha256(data).hexdigest() == clip["sha256"]
    from ai_engine.video import probe
    import tempfile, pathlib
    p = pathlib.Path(tempfile.mkdtemp()) / "c.mp4"
    p.write_bytes(data)
    assert abs(probe(p).duration_s - 4) < 0.6
    assert alice.post(f"/api/evidence/{eid}/verify").json()["ok"] is True
    assert "clip_derived" in [c["action"] for c in alice.get(f"/api/evidence/{eid}/custody").json()]


def test_assistant_cites_real_records_only(alice, analysed):
    cid = analysed["case"]["id"]
    ask = lambda q, **kw: alice.post(f"/api/cases/{cid}/assistant/ask", json={"question": q, **kw}).json()  # noqa
    a = ask("What events were recorded between 8 PM and 9 PM?")
    assert a["intent"] == "events" and a["time_window"][0].startswith("2026-11-20T20:00")
    cited = {c["id"] for c in a["citations"]}
    for f in a["findings"]:
        assert set(f["citations"]) <= cited
    assert any(c["kind"] == "event" for c in a["citations"])
    # rejected event appears as contradicting, not supporting
    assert any(f["category"] == "contradicting" for f in a["findings"])
    w = ask("Was a weapon used and who is the criminal?")
    assert any(f["category"] == "unverifiable" for f in w["findings"])
    g = ask("Which time periods have insufficient footage?")
    assert g["intent"] == "gaps" and g["gaps"]["gaps"]  # incident window 20:00-20:30 vs ~20 s clips
    tracks = alice.get(f"/api/cases/{cid}/tracks").json()
    ls = ask("Where was the selected person last seen?", focus_track_id=tracks[0]["id"])
    assert ls["intent"] == "last_seen" and any(f["category"] == "supporting" for f in ls["findings"])
    assert alice.post(f"/api/cases/{cid}/assistant/ask", json={"question": "x?", "focus_track_id": str(uuid.uuid4())}
                      ).status_code == 404


def test_report_generation_versions_and_pdf(alice, analysed):
    cid = analysed["case"]["id"]
    rep = alice.post(f"/api/cases/{cid}/reports", json={"title": "Interim report"}).json()
    v1 = alice.post(f"/api/reports/{rep['id']}/versions", json={"investigator_summary": "Two cameras reviewed.",
                                                                "investigator_conclusions": "Further enquiries."})
    assert v1.status_code == 201, v1.text
    v1 = v1.json()
    c = v1["content"]
    assert c["investigator_summary"]["author"] == "investigator"
    assert c["ai_observations"]["label"].startswith("AUTOMATED OBSERVATIONS")
    assert len(c["evidence_inventory"]) == 2 and all(len(e["sha256"]) == 64 for e in c["evidence_inventory"])
    assert c["limitations"] and c["person_matches"]
    v2 = alice.post(f"/api/reports/{rep['id']}/versions", json={"investigator_summary": "Updated."}).json()
    assert v2["version"] == 2
    pdf = alice.get(f"/api/report-versions/{v1['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert hashlib.sha256(pdf.content).hexdigest() == v1["pdf_sha256"]
    listing = alice.get(f"/api/cases/{cid}/reports").json()
    assert [v["version"] for v in listing[0]["versions"]] == [1, 2]
    hist = {h["action"] for h in alice.get(f"/api/cases/{cid}/history").json()}
    assert {"report.version", "report.export"} <= hist
    assert "exported_in_report" in [x["action"] for x in alice.get(f"/api/evidence/{analysed['e1']['id']}/custody").json()]
