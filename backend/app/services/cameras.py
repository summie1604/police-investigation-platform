"""Camera registry helpers: credential encryption, RTSP probing, MediaMTX integration (ADR-007).

Live viewing, recording and analysis are separate operations:
- viewing  : browser ← MediaMTX (WebRTC/HLS) ← camera. Browser never receives the RTSP URL.
             MediaMTX asks POST /api/mediamtx/auth; we accept only a short-lived token bound to
             (user, camera path) that the backend issued after a permission check.
- recording: worker job pulls RTSP with ffmpeg (stream copy) into a new evidence item + custody entry.
- analysis : worker job runs ai_engine on the live stream; produces case events (server clock).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


def _fernet() -> Fernet:
    secret = get_settings().secret_key or "development-only-secret-key-change-me!!"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("camera:" + secret).encode()).digest()))


def encrypt_url(url: str | None) -> str | None:
    return _fernet().encrypt(url.encode()).decode() if url else None


def decrypt_url(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def redact(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host += f":{parts.port}"
    if parts.username:
        host = "***:***@" + host
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def probe_rtsp(url: str, timeout_s: float = 8.0) -> dict:
    """Open the stream, read one frame, report resolution/fps. Always releases the connection."""
    import cv2

    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = f"rtsp_transport;tcp|timeout;{int(timeout_s * 1e6)}"
    t0 = time.monotonic()
    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    try:
        if not cap.isOpened():
            return {"ok": False, "error": "could not connect to stream", "elapsed_s": round(time.monotonic() - t0, 2)}
        ok, frame = cap.read()
        if not ok or frame is None:
            return {"ok": False, "error": "connected but no frame received", "elapsed_s": round(time.monotonic() - t0, 2)}
        return {"ok": True, "width": int(frame.shape[1]), "height": int(frame.shape[0]),
                "fps": float(cap.get(cv2.CAP_PROP_FPS) or 0) or None, "elapsed_s": round(time.monotonic() - t0, 2)}
    finally:
        cap.release()


# ---------------------------------------------------------------- live viewing tokens
def issue_live_token(user_id: str, stream_path: str) -> tuple[str, int]:
    exp = int(time.time()) + get_settings().live_token_minutes * 60
    body = base64.urlsafe_b64encode(json.dumps({"u": user_id, "p": stream_path, "e": exp}).encode()).decode().rstrip("=")
    sig = hmac.new(_token_key(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}", exp


def verify_live_token(token: str, stream_path: str) -> str | None:
    """Return the user id if the token is valid for this path, else None."""
    try:
        body, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(sig, hmac.new(_token_key(), body.encode(), hashlib.sha256).hexdigest()):
        return None
    data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    if data.get("p") != stream_path or int(data.get("e", 0)) < time.time():
        return None
    return data.get("u")


def _token_key() -> bytes:
    return hashlib.sha256(("live:" + (get_settings().secret_key or "dev")).encode()).digest()


def internal_credentials() -> tuple[str, str]:
    """Credentials MediaMTX/worker use for internal reads (pulls by the worker)."""
    return "pip-internal", hashlib.sha256(("internal:" + (get_settings().secret_key or "dev")).encode()).hexdigest()[:32]


# ---------------------------------------------------------------- MediaMTX control API
def mediamtx_api(method: str, path: str, body: dict | None = None) -> tuple[int, str]:
    base = os.environ.get("PIP_MEDIAMTX_API", "")
    if not base:
        return 0, "MediaMTX API not configured (PIP_MEDIAMTX_API)"
    user, pw = internal_credentials()
    req = urllib.request.Request(base.rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode()[:500]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:500]
    except Exception as e:
        return 0, str(e)


def sync_path(stream_path: str, rtsp_url: str | None) -> tuple[int, str]:
    """Configure MediaMTX to pull the camera on demand under `stream_path`."""
    if not rtsp_url:
        return mediamtx_api("DELETE", f"/v3/config/paths/delete/{stream_path}")
    conf = {"source": rtsp_url, "sourceOnDemand": True, "rtspTransport": "tcp"}
    code, msg = mediamtx_api("PATCH", f"/v3/config/paths/patch/{stream_path}", conf)
    if code == 404 or (code >= 400 and "not found" in msg.lower()):
        code, msg = mediamtx_api("POST", f"/v3/config/paths/add/{stream_path}", conf)
    return code, msg


def gateway_url(stream_path: str) -> str:
    """Internal RTSP URL of the camera through MediaMTX (used by the worker when the gateway is deployed)."""
    user, pw = internal_credentials()
    base = get_settings().mediamtx_internal_url
    scheme, rest = base.split("://", 1)
    return f"{scheme}://{user}:{pw}@{rest.rstrip('/')}/{stream_path}"


def source_url(cam) -> str:
    """URL the server uses to read a camera. When the MediaMTX gateway is deployed, ALL server-side reads
    (probe, recording, analysis) go through it — only the gateway sits on the camera network."""
    from app.config import get_settings
    if get_settings().environment != "test" and mediamtx_api("GET", "/v3/paths/list")[0] == 200:
        return gateway_url(cam.stream_path)
    url = decrypt_url(cam.rtsp_url_encrypted)
    if not url:
        raise RuntimeError("camera has no stream URL configured")
    return url
