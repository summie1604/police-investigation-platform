# 28. Roadmap Phase 3: worker queues, recording reliability and capacity

## Recording

**Before:**
- `record_camera` ran on the standard worker, one job at a time and first in, first out.
- A recording request could wait behind an hour of evidence analysis, and a running recording blocked all analysis.
- Two cameras could not record at once.

**Now:**
- **`worker/recorder.py`** (`worker-recorder` in Compose) takes only recordings and runs up to `PIP_RECORDER_SLOTS`
  (default 4) at once, one thread per camera. Each recording is an ffmpeg stream copy.
- **Live camera analysis** (`analyse_camera`) has its own worker (`worker-live`).
- **The standard worker** takes neither (`jobs.LIVE_JOB_TYPES`).
- **Shutdown:** on SIGTERM the recorder stops claiming, and every running recording stops, finalises and is saved as
  evidence with custody stop reason `worker_shutdown`. Compose allows 75 s for this.
- **A recording whose worker died** is marked failed, never re-queued (`max_attempts=1`): restarting it later would
  record a different time.

**Choice made here:** the roadmap's first option was MediaMTX's own segmented recording. The existing recording code
already handles long-GOP cameras, writes crash-safe fragmented MP4 and records the chain of custody. Moving where it
runs meets the goal (no recording ever waits behind analysis) without rebuilding that. MediaMTX recording remains an
option for continuous 24/7 capture, which the platform does not offer today.

## Queue correctness

| Problem (audit) | Now |
|---|---|
| Duplicates prevented by reading all active jobs in Python, so two requests together could both pass | `jobs.dedupe_key` with a **partial unique index** over queued and running jobs (migration 0012). A race raises `DuplicateJob`, which returns 409 and saves nothing (a run created with it is rolled back) |
| Gemma concurrency cap was count-then-claim without a lock | count and claim run under one advisory lock |
| Every worker scanned for dead workers' jobs on every poll | one janitor at a time (try-lock), at most every 30 s per process |

Keys: `analyse_recording`, `make_playback`, `x3d_analyse`, `weapon_analyse`, `theft_analyse` and `detection_analysis`
per recording; `record_camera` and `analyse_camera` per camera. Verification already had its own unique constraint.

## Polling cost

Measured on the busiest local recording (176 s, 10,413 tracked positions):
- fight incidents take **2.5 ms** from frozen measurements (Phase 2), against 24.2 ms when recomputed;
- the whole investigation overview takes 23.4 ms, against 40.2 ms.

Recomputation grows with the number of positions (roughly 200,000 for an hour of busy footage), so the saving grows
with recording length.

ETags or browser caching were **not** added: revalidation needs the browser to keep case data in its disk cache,
which is wrong for shared police workstations.

## Capacity

`benchmark/profile_analysis.py` (per stage) and `benchmark/capacity_analysis.py` (detection and tracking over a clip
set). Decoding costs about 0.4–1.1 ms per frame; YOLO costs 11–43 ms, so detection is the stage to speed up.

`YOLODetector.detect_batch` and `VideoAnalyzer` now send 8 frames per call for files. Live streams keep 1, so no
delay is added. Tracking still runs frame by frame in order.

| Per-frame detection (yolov8s, 5 fps) | One frame per call | Batch of 8 | Speed-up | Same detections |
|---|---|---|---|---|
| Apple GPU, 960×540 | 11.3 ms | 8.1 ms | 1.4× | yes (0 px) |
| Apple GPU, 320×240 | 12.9 ms | 5.2 ms | 2.5× | yes (0 px) |
| CPU, 960×540 | 36.8 ms | 26.6 ms | 1.4× | yes (0 px) |
| CPU, 320×240 | 43.3 ms | 32.2 ms | 1.3× | yes (0 px) |

Full analysis of a clip (detection, tracking and events):
- **CPU:** identical with batching.
- **Apple GPU:** batched arithmetic differs by about 0.0002 px. On one clip of 12 tracks, one borderline detection
  differed. Repeat runs with the same batch size are identical.

The batch size is therefore recorded in every analysis's model information (`frames_per_call`), alongside the device,
and results are reproducible for a given configuration.

**Measured over the 23-clip CPU set** (47.5 min of video, 14,244 frames at 5 fps; `benchmark/results_v2/capacity_analysis.json`;
CPU only, 8 threads, this Mac, detection and tracking stage only):

| | One frame per call | Batch of 8 |
|---|---|---|
| Frames per second | 16.4 | **24.8** (1.51×) |
| Real-time factor at 5 fps | 3.3× | **5.0×** |
| Cameras one process can keep up with, at 5 fps (this stage only) | 3.3 | **5.0** |
| Same tracks as one-at-a-time | n/a | **yes, all 23 clips** |

The detection stage is one of several. The full CPU pipeline ran at 1.7× real time before batching (docs/26), so a
real "cameras per server" figure must come from re-running the full pipeline on the target hardware.

**Not measured:** the target hardware (Windows x86 CPU or NVIDIA). `benchmark/capacity_analysis.py` and
`benchmark/run_cpu_windows.ps1` are what to run there; cameras per server must come from that run, not from this Mac.

## Tests

`tests/test_queue_recording.py`:
- 50 simultaneous identical requests create 1 job (49 duplicates);
- a race past the API check returns 409 and saves nothing;
- **4 cameras record at once while evidence analysis runs**, with all four starting within 5 s and each recording
  at least the requested duration;
- the standard worker never takes camera jobs;
- shutdown saves the running recording;
- dead workers' jobs are re-queued, or failed for recordings;
- the janitor runs once at a time;
- the Gemma cap holds with 4 workers claiming together.

Camera sources in these tests are local clips read at real-time speed. A real RTSP camera was not used (`-m rtsp`
needs MediaMTX).
