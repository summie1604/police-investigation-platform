"""Video reading, sampling, probing and clip extraction.

VideoReader/FrameSampler are adapted from cctv_nlp-main/src/ingestor. Changes: timestamps come
from the decoder position (CAP_PROP_POS_MSEC) when available rather than frame_number/fps, which is
wrong for variable-frame-rate CCTV exports; sampling is time-based for the same reason.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np


def ffmpeg_binary(configured: str = "") -> str:
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("ffmpeg not found; install ffmpeg or imageio-ffmpeg") from exc


class VideoReader:
    """Iterate (frame_number, media_time_s, frame) from a video file. Read-only."""

    def __init__(self, path: str | Path) -> None:
        self._path = str(path)
        self._cap = cv2.VideoCapture(self._path)
        if not self._cap.isOpened():
            raise ValueError(f"cannot open video: {path}")

    @property
    def fps(self) -> float:
        return float(self._cap.get(cv2.CAP_PROP_FPS) or 0.0)

    @property
    def total_frames(self) -> int:
        return int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    @property
    def width(self) -> int:
        return int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))

    @property
    def height(self) -> int:
        return int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    def __iter__(self) -> Iterator[tuple[int, float, np.ndarray]]:
        frame_number = 0
        fps = self.fps
        while True:
            ok = self._cap.grab()
            if not ok:
                break
            pos_ms = self._cap.get(cv2.CAP_PROP_POS_MSEC)
            t = pos_ms / 1000.0 if pos_ms and pos_ms > 0 else (frame_number / fps if fps > 0 else 0.0)
            yield frame_number, t, self._cap  # caller retrieves only sampled frames
            frame_number += 1

    def release(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __enter__(self) -> VideoReader:
        return self

    def __exit__(self, *exc) -> None:
        self.release()


class FrameSampler:
    """Yield frames at approximately `target_fps`, decoding (retrieve) only the sampled ones."""

    def __init__(self, path: str | Path, target_fps: float = 5.0, wall_clock: bool = False,
                 max_duration_s: float | None = None) -> None:
        self.reader = VideoReader(path)
        self.target_fps = target_fps
        self.wall_clock = wall_clock  # live streams: time = seconds since sampling started
        self.max_duration_s = max_duration_s

    def __iter__(self) -> Iterator[tuple[int, float, np.ndarray]]:
        import time as _time

        interval = 1.0 / self.target_fps if self.target_fps > 0 else 0.0
        next_t = 0.0
        t_start = _time.monotonic()
        is_network = str(self.reader._path).lower().startswith(("rtsp", "rtsps", "http", "https", "rtmp", "srt"))
        for frame_number, t, cap in self.reader:
            if self.wall_clock:
                if not is_network:  # simulated live source: deliver frames no faster than real time
                    lag = t - (_time.monotonic() - t_start)
                    if lag > 0:
                        _time.sleep(lag)
                t = _time.monotonic() - t_start
            if self.max_duration_s is not None and t > self.max_duration_s:
                break
            if t + 1e-6 >= next_t:
                ok, frame = cap.retrieve()
                if not ok or frame is None:
                    continue
                yield frame_number, t, frame
                next_t = t + interval

    def close(self) -> None:
        self.reader.release()


@dataclass
class VideoProbe:
    decodable: bool
    duration_s: float | None = None
    fps: float | None = None
    frame_count: int | None = None
    width: int | None = None
    height: int | None = None
    codec: str | None = None
    creation_time: str | None = None  # ISO8601 from container metadata, if present
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


_CREATION_RE = re.compile(r"creation_time\s*:\s*(\S+)")
_CODEC_RE = re.compile(r"Stream #\d+:\d+.*?: Video: (\w+)")
_DURATION_RE = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")


def probe(path: str | Path, ffmpeg: str = "") -> VideoProbe:
    """Validate and describe a video. Uses OpenCV to prove frames decode and FFmpeg for metadata."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return VideoProbe(decodable=False, error="container could not be opened")
    ok, frame = cap.read()
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if not ok or frame is None:
        return VideoProbe(decodable=False, error="no decodable video frames")

    codec = creation = None
    duration = frames / fps if fps > 0 and frames > 0 else None
    try:
        out = subprocess.run([ffmpeg_binary(ffmpeg), "-hide_banner", "-i", str(path)],
                             capture_output=True, text=True, timeout=60).stderr
        if m := _CODEC_RE.search(out):
            codec = m.group(1)
        if m := _CREATION_RE.search(out):
            creation = m.group(1)
        if m := _DURATION_RE.search(out):
            duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return VideoProbe(True, duration, fps or None, frames or None, w, h, codec, creation)


def parse_creation_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.year < 2000:  # common DVR default of 1970/1904 → treat as unknown
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def extract_clip(src: str | Path, dest: str | Path, start_s: float, end_s: float, ffmpeg: str = "") -> dict:
    """Re-encode [start_s, end_s] of `src` into `dest` (H.264 MP4). `src` is only read.

    Re-encoding (not stream copy) gives frame-accurate boundaries; the exact command is returned
    so it can be recorded in the clip's provenance.
    """
    if end_s <= start_s:
        raise ValueError("end must be after start")
    dest = Path(dest)
    if dest.resolve() == Path(src).resolve():
        raise ValueError("destination must differ from source")
    cmd = [ffmpeg_binary(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
           "-ss", f"{start_s:.3f}", "-i", str(src), "-t", f"{end_s - start_s:.3f}",
           "-map", "0:v:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(dest)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[:500]}")
    return {"tool": "ffmpeg", "args": json.dumps(cmd[1:]).replace(str(src), "<source>").replace(str(dest), "<dest>")}


def transcode_for_browser(src: str | Path, dest: str | Path, ffmpeg: str = "") -> None:
    """Make a browser-playable H.264 proxy of a recording (derived; the original is untouched)."""
    cmd = [ffmpeg_binary(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src),
           "-map", "0:v:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-an", str(dest)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=6 * 3600)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[:500]}")
