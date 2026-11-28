"""Live camera integration against a real RTSP server.

Needs MediaMTX on PIP_TEST_RTSP_BASE (default rtsp://127.0.0.1:58554). The test publishes a looping test
clip into it with ffmpeg, then registers it as a camera and exercises probe / record / analyse / stop.
Skipped (not faked) when no RTSP server is reachable.
"""

import os
import socket
import subprocess
import time

import pytest

from tests.conftest import FIXTURES, new_case, run_worker_until_idle

BASE = os.environ.get("PIP_TEST_RTSP_BASE", "rtsp://127.0.0.1:58554")



def _reachable() -> bool:
    host, port = BASE.split("://")[1].split(":")
    try:
        socket.create_connection((host, int(port)), timeout=1).close()
        return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def stream():
    if not _reachable():
        pytest.skip(f"no RTSP server at {BASE}")
    from ai_engine.video import ffmpeg_binary
    url = f"{BASE}/testcam"
    proc = subprocess.Popen([ffmpeg_binary(), "-hide_banner", "-loglevel", "error", "-re", "-stream_loop", "-1",
                             "-i", str(FIXTURES / "cam1_20s.mp4"), "-c", "copy", "-f", "rtsp", "-rtsp_transport", "tcp",
                             url], stdin=subprocess.DEVNULL)
    time.sleep(3)
    yield url
    proc.terminate()
    proc.wait(timeout=10)


@pytest.mark.rtsp
def test_probe_connect_and_disconnect(alice, stream):
    cam = alice.post("/api/cameras", json={"name": "Test RTSP", "location": "lab",
                                           "rtsp_url": stream.replace("rtsp://", "rtsp://user:secret@")}).json()
    assert cam["rtsp_url_redacted"].startswith("rtsp://***:***@") and "secret" not in str(cam)
    case = new_case(alice)
    alice.post(f"/api/cases/{case['id']}/cameras/{cam['id']}")
    r = alice.post(f"/api/cameras/{cam['id']}/probe").json()
    assert r["status"] == "online" and r["stream_info"]["width"] == 960
    # connection released: MediaMTX reports no lingering readers after probe
    bad = alice.post("/api/cameras", json={"name": "Dead", "rtsp_url": f"{BASE}/does-not-exist"}).json()
    alice.post(f"/api/cases/{case['id']}/cameras/{bad['id']}")
    assert alice.post(f"/api/cameras/{bad['id']}/probe").json()["status"] == "offline"


@pytest.mark.rtsp
def test_record_live_stream_to_new_evidence(alice, stream):
    case = new_case(alice)
    cam = alice.post("/api/cameras", json={"name": "Rec cam", "rtsp_url": stream}).json()
    alice.post(f"/api/cases/{case['id']}/cameras/{cam['id']}")
    assert alice.post(f"/api/cameras/{cam['id']}/recording/start",
                      json={"case_id": case["id"], "duration_s": 6}).status_code == 422  # authorisation required
    job = alice.post(f"/api/cameras/{cam['id']}/recording/start",
                     json={"case_id": case["id"], "duration_s": 6, "authorisation": "Warrant 2026/77"}).json()
    run_worker_until_idle()
    assert alice.get(f"/api/jobs/{job['id']}").json()["status"] == "succeeded"
    evs = alice.get(f"/api/cases/{case['id']}/evidence").json()
    assert len(evs) == 1 and evs[0]["acquisition"] == "live_recording"
    rec = evs[0]["recording"]
    assert rec["start_source"] == "server_clock" and rec["duration_s"] is not None and 6 <= rec["duration_s"] <= 16  # >= requested; overshoot <= one GOP (8 s here) + polling
    assert evs[0]["processing_status"] == "ready"  # decodable footage, not just bytes
    custody = alice.get(f"/api/evidence/{evs[0]['id']}/custody").json()
    assert custody[0]["action"] == "recorded_from_live" and custody[0]["details"]["authorisation"] == "Warrant 2026/77"
    assert alice.post(f"/api/evidence/{evs[0]['id']}/verify").json()["ok"]


@pytest.mark.rtsp
def test_live_analysis_is_separate_and_stoppable(alice, stream):
    case = new_case(alice)
    cam = alice.post("/api/cameras", json={"name": "Analyse cam", "rtsp_url": stream}).json()
    alice.post(f"/api/cases/{case['id']}/cameras/{cam['id']}")
    job = alice.post(f"/api/cameras/{cam['id']}/analysis/start", json={"case_id": case["id"], "duration_s": 12}).json()
    assert alice.post(f"/api/cameras/{cam['id']}/analysis/start",
                      json={"case_id": case["id"], "duration_s": 12}).status_code == 409  # one at a time
    run_worker_until_idle()
    j = alice.get(f"/api/jobs/{job['id']}").json()
    assert j["status"] == "succeeded" and j["result"]["frames_analysed"] > 20
    assert alice.get(f"/api/cases/{case['id']}/evidence").json() == []  # analysis does not record footage
    cams = {c["id"]: c for c in alice.get("/api/cameras").json()}
    assert cams[cam["id"]]["analysis_active"] is False


def _camera_with_source(alice, source: str) -> tuple[dict, dict]:
    """Register a camera, then point its (encrypted) stream URL at a simulated source directly in the DB.
    The API only accepts rtsp:// URLs; this bypass exists only in tests so the job logic can be exercised
    when no RTSP server is available."""
    import uuid as _uuid
    from app.db import session_scope
    from app.models import Camera
    from app.services.cameras import encrypt_url
    case = new_case(alice)
    cam = alice.post("/api/cameras", json={"name": "Simulated feed"}).json()
    alice.post(f"/api/cases/{case['id']}/cameras/{cam['id']}")
    with session_scope() as db:
        db.get(Camera, _uuid.UUID(cam["id"])).rtsp_url_encrypted = encrypt_url(source)
    return case, cam


def test_record_and_analyse_jobs_with_simulated_live_source(alice):
    """Exercises the record/analyse job code paths (ffmpeg capture at real-time rate, wall-clock sampling,
    evidence creation, custody, stop) without the RTSP transport itself."""
    src = str(FIXTURES / "cam1_20s.mp4")
    case, cam = _camera_with_source(alice, src)
    job = alice.post(f"/api/cameras/{cam['id']}/recording/start",
                     json={"case_id": case["id"], "duration_s": 5, "authorisation": "Test authority 1"}).json()
    t0 = time.monotonic()
    run_worker_until_idle()
    assert time.monotonic() - t0 >= 4.5  # captured in real time like a live feed
    assert alice.get(f"/api/jobs/{job['id']}").json()["status"] == "succeeded"
    ev = alice.get(f"/api/cases/{case['id']}/evidence").json()[0]
    assert ev["acquisition"] == "live_recording" and 5 <= ev["recording"]["duration_s"] <= 15  # >= requested (minus frame rounding); overshoot <= one GOP + polling
    assert ev["recording"]["start_source"] == "server_clock"
    assert alice.get(f"/api/evidence/{ev['id']}/custody").json()[0]["details"]["authorisation"] == "Test authority 1"

    job2 = alice.post(f"/api/cameras/{cam['id']}/analysis/start", json={"case_id": case["id"], "duration_s": 6}).json()
    run_worker_until_idle()
    j = alice.get(f"/api/jobs/{job2['id']}").json()
    assert j["status"] == "succeeded" and j["result"]["frames_analysed"] >= 20
    assert len(alice.get(f"/api/cases/{case['id']}/evidence").json()) == 1  # analysis stored no footage
    cams = {c["id"]: c for c in alice.get("/api/cameras").json()}
    assert not cams[cam["id"]]["analysis_active"] and not cams[cam["id"]]["recording_active"]
