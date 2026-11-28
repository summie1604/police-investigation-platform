# Docker / MediaMTX issue and live-CCTV verification procedure

## 1. What happened and why

**Symptom (first session):** `docker pull bluenviron/mediamtx:1.9.3` hung for more than 10 minutes, twice.
As a result, the RTSP tests were skipped and the Compose images were not built.

**Investigation (2026-11-28):**

| Check | Result |
|---|---|
| Docker Desktop proxy settings | `HTTP(S) Proxy: http.docker.internal:3128`, mirror `hubproxy.docker.internal:5555`. These are **Docker Desktop's built-in defaults**, not custom configuration. `daemon.json` holds only builder GC settings |
| Registry reachable from host | `auth.docker.io` token 200 in 0.4 s; MediaMTX manifest 200 in 0.8 s |
| `docker manifest inspect` via daemon | OK |
| `docker pull hello-world` | OK |
| `docker pull bluenviron/mediamtx:1.9.3` (retry) | **OK, 58.7 MB, in under a minute** |

**Most likely cause:**
1. The first pull started seconds after Docker Desktop was launched (`open -a Docker`), while its internal
   proxy/VM networking was still initialising.
2. That pull stalled.
3. The second `docker pull` of the same image waited on the first one's layer-download lock.

**Fix:** kill stalled pulls (`pkill -f "docker pull"`) and retry once Docker is fully up. Optionally
restart Docker Desktop. No configuration change was required.

**Result after the fix:**
- `pytest` now runs the three RTSP tests against a real MediaMTX: **all pass**.
- They found a real bug that the simulated source had hidden: live recordings could contain little or no
  decodable video. This happened with cameras whose keyframe interval is longer than the requested duration.
- Fixed in `worker/handlers.py`:
  - recording time is measured from footage actually written;
  - the output is fragmented MP4 (crash-safe);
  - recording fails clearly if no keyframe arrives within 30 s;
  - a warning is raised if the result is short or undecodable.

## 2. Verification procedure (any machine with working Docker network access)

Prerequisites: Docker Engine ≥ 24 with Compose v2; this repository; model files prepared per
`03-deployment.md §2`; and for level 3, at least one real IP camera on the LAN.

### Level 1 — RTSP transport against MediaMTX (developer machine, about 5 min)

```bash
docker run -d --name pip-test-db -e POSTGRES_USER=pip -e POSTGRES_PASSWORD=pip_test_only \
  -e POSTGRES_DB=pip_test -p 127.0.0.1:55432:5432 postgres:16-alpine
docker run -d --name pip-test-mtx -p 127.0.0.1:58554:8554 bluenviron/mediamtx:1.9.3
cd backend && .venv/bin/python -m pytest -q -rs tests/test_rtsp.py
```

**Pass criteria:** `4 passed`, with no skips. This covers:
- probe connect and disconnect;
- credentials redacted in the API;
- an offline camera reported as offline;
- a recording that becomes decodable evidence, at least the requested length, with its custody entry;
- live analysis producing frames, with no footage stored.

### Level 2 — full stack: gateway auth, WebRTC viewing, proxy (about 30 min)

```bash
cd deploy && cp .env.example .env    # fill secrets; PIP_HOSTNAME=pip.localhost; HTTPS_BIND=127.0.0.1
docker compose build && docker compose up -d && docker compose ps            # all services healthy/running
docker compose exec backend python -m scripts.create_admin admin "System Administrator"
# simulated camera: publish a test clip INTO MediaMTX through an internal-credential path
```

Check each of the following:

| # | Check | How | Expected |
|---|---|---|---|
| 2.1 | TLS and headers | `curl -kI https://pip.localhost/` | 200, HSTS, CSP, `X-Frame-Options: DENY` |
| 2.2 | API through proxy | `curl -k https://pip.localhost/api/health` | `{"status":"ok"}` |
| 2.3 | Auth hook not reachable from outside | `curl -k -XPOST https://pip.localhost/api/mediamtx/auth` | 404 |
| 2.4 | Register camera (UI → Live Cameras) with the real or simulated RTSP URL | — | Camera appears; URL shown redacted |
| 2.5 | MediaMTX path created | `docker compose logs mediamtx` | path `cam-…` configured, source on demand |
| 2.6 | Unauthenticated viewing denied | `curl -k -XPOST https://pip.localhost/live/cam-…/whep -d x` | 401 |
| 2.7 | Expired / other-camera token denied | reuse a token after 10 min, or against another path | 401 |
| 2.8 | Live view in browser | "View live" | video within about 3 s; no RTSP URL in browser devtools network tab |
| 2.9 | Record 60 s to evidence | Live Cameras → Record (with authorisation ref) | new evidence item; decodable; duration ≥ 60 s; custody shows `recorded_from_live` with the authorisation; verify hash OK |
| 2.10 | Stop recording early | Start a 300 s recording, Stop after 20 s | evidence ≈ 20 s, playable |
| 2.11 | Live analysis | Start 120 s analysis while walking past the camera | job succeeds; events (if any) appear in the case with server-clock times; no evidence created |
| 2.12 | Camera unplugged mid-recording | pull the network cable at 30 s | job fails or ends; captured part kept and playable (fragmented MP4); no stuck "recording" flag |
| 2.13 | Restart resilience | `docker compose restart worker` during an analysis | job re-queued after lease expiry, then completes; evidence unchanged |
| 2.14 | Backup / restore | `deploy/backup.sh /backup` then restore into a fresh stack (`03-deployment.md §7`) | `0 problem(s)` |

### Level 3 — real department cameras (site acceptance)

For each camera model or firmware in service:
1. Register the camera and probe it. Record resolution, fps, codec and **keyframe interval**
   (`ffprobe -show_frames -select_streams v -skip_frame nokey`).
2. Live view for 10 minutes. Note latency and any freezes.
3. Record 5 minutes. Verify duration, playback and hash.
4. Compare the camera's on-screen clock with the NTP server, and record the offset as a timestamp
   correction to exercise that workflow.
5. Run 30 minutes of live analysis at the intended `PIP_SAMPLE_FPS`. Record CPU/GPU load and analysed fps.
6. Load test: the intended number of simultaneous viewers, recordings and analyses on the target server
   hardware for 1 hour, with no dropped jobs.

Record results in a site acceptance sheet: camera, firmware, results 1–6, tester, date. **Live CCTV is
"verified" only for cameras that pass Level 3.**
