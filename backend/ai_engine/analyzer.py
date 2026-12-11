"""VideoAnalyzer: detection → tracking → per-track aggregation → heuristics → appearance embeddings.

Replaces cctv_nlp-main/src/pipeline.py. Differences that matter for evidence use:
- results are aggregated per track (summary + sampled observations) instead of one row per frame;
- media time (seconds from start of file) is the only time the engine knows — wall-clock time is
  applied later by the application from the recording's reported start and approved corrections;
- the source file is opened read-only and never written.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np

from ai_engine.appearance import AppearanceEmbedder
from ai_engine.attributes import crop as crop_box
from ai_engine.attributes import dominant_color
from ai_engine.detector import YOLODetector
from ai_engine.events import SuspectedEvent, TrackSample
from ai_engine.events.altercation import AltercationAnalyzer
from ai_engine.events.fall import FallAnalyzer
from ai_engine.events.running import RunningAnalyzer
from ai_engine.events.zones import (LineConfig, LineCrossingAnalyzer, LoiteringAnalyzer, LoiteringConfig,
                                    OccupancyAnalyzer, OccupancyConfig)
from ai_engine.tracker import ByteTrackTracker
from ai_engine.video import FrameSampler

ALL_EVENT_TYPES = ("running", "fall", "altercation", "loitering", "line_crossing", "occupancy")


class Cancelled(Exception):
    pass


@dataclass
class AnalysisParams:
    sample_fps: float = 5.0
    events: tuple[str, ...] = ("running", "fall", "altercation", "loitering")
    loitering_seconds: float = 60.0
    loitering_zone: list | None = None
    lines: list[dict] = field(default_factory=list)  # {"name","a":[x,y],"b":[x,y],"in_label","out_label"}
    occupancy_max: int | None = None
    occupancy_zone: list | None = None
    min_track_observations: int = 3  # drop tracks seen fewer times (detector flicker)
    embed_crops_per_track: int = 3
    live: bool = False  # source is a live stream: wall-clock sampling
    max_duration_s: float | None = None
    detect_batch: int = 8  # frames per detector call for files (live streams always use 1: no added delay)

    @classmethod
    def from_dict(cls, d: dict | None) -> AnalysisParams:
        d = dict(d or {})
        if "events" in d:
            d["events"] = tuple(e for e in d["events"] if e in ALL_EVENT_TYPES)
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Observation:
    t: float
    frame_number: int
    bbox: list[float]
    confidence: float


@dataclass
class TrackResult:
    track_id: int
    class_name: str
    observations: list[Observation] = field(default_factory=list)
    colors: dict[str, int] = field(default_factory=dict)
    best_score: float = -1.0
    best_crop: np.ndarray | None = None
    best_t: float | None = None
    best_bbox: list[float] | None = None
    crops: list[tuple[float, float, np.ndarray]] = field(default_factory=list)  # (score, t, crop)
    embeddings: list[tuple[float, np.ndarray]] = field(default_factory=list)  # (t, vector)

    @property
    def first_t(self) -> float:
        return self.observations[0].t

    @property
    def last_t(self) -> float:
        return self.observations[-1].t

    @property
    def dominant_color(self) -> str | None:
        return max(self.colors, key=self.colors.get) if self.colors else None

    def thumbnail_jpeg(self) -> bytes | None:
        if self.best_crop is None or self.best_crop.size == 0:
            return None
        ok, buf = cv2.imencode(".jpg", self.best_crop, [cv2.IMWRITE_JPEG_QUALITY, 88])
        return buf.tobytes() if ok else None


@dataclass
class AnalysisResult:
    tracks: dict[int, TrackResult]
    events: list[SuspectedEvent]
    stats: dict
    model_info: dict


class VideoAnalyzer:
    def __init__(self, detector: YOLODetector, embedder: AppearanceEmbedder | None = None) -> None:
        self.detector = detector
        self.embedder = embedder

    def analyze(self, path: str, params: AnalysisParams | None = None,
                progress: Callable[[float, str], None] | None = None,
                should_cancel: Callable[[], bool] | None = None) -> AnalysisResult:
        p = params or AnalysisParams()
        sampler = FrameSampler(path, p.sample_fps, wall_clock=p.live, max_duration_s=p.max_duration_s)
        total_frames = max(1, sampler.reader.total_frames)
        if p.live and p.max_duration_s:
            total_frames = int(p.max_duration_s * max(1.0, sampler.reader.fps or 25))
        src_fps = sampler.reader.fps
        tracker = ByteTrackTracker(frame_rate=p.sample_fps)
        running = RunningAnalyzer() if "running" in p.events else None
        fall = FallAnalyzer() if "fall" in p.events else None
        alter = AltercationAnalyzer() if "altercation" in p.events else None
        loiter = LoiteringAnalyzer(LoiteringConfig(p.loitering_seconds, p.loitering_zone)) if "loitering" in p.events else None
        lines = LineCrossingAnalyzer([LineConfig(l["name"], tuple(l["a"]), tuple(l["b"]), l.get("in_label", "in"),
                                                 l.get("out_label", "out")) for l in p.lines]) \
            if "line_crossing" in p.events and p.lines else None
        occ = OccupancyAnalyzer(OccupancyConfig(p.occupancy_max, p.occupancy_zone)) \
            if "occupancy" in p.events and p.occupancy_max else None

        tracks: dict[int, TrackResult] = {}
        events: list[SuspectedEvent] = []
        frames = 0
        t0 = time.monotonic()
        last_report = 0.0
        try:
            batch = 1 if p.live else max(1, int(p.detect_batch))
            for (frame_number, t, frame), dets in self._detected(sampler, batch):
                frames += 1
                if should_cancel and frames % 25 == 0 and should_cancel():
                    raise Cancelled()
                shape = frame.shape[:2]
                boxes = tracker.update(dets)
                samples = []
                for b in boxes:
                    tr = tracks.setdefault(b.track_id, TrackResult(b.track_id, b.class_name))
                    tr.observations.append(Observation(t, frame_number, b.bbox, b.confidence))
                    s = TrackSample(b.track_id, b.class_name, tuple(b.bbox), t, frame_number, shape)
                    samples.append(s)
                    self._keep_crops(tr, frame, b.bbox, b.confidence, t, p.embed_crops_per_track)
                    for analyser in (running, fall, loiter):
                        if analyser and (ev := analyser.update(s)):
                            events.append(ev)
                    if lines:
                        events.extend(lines.update(s))
                if alter:
                    events.extend(alter.update_frame(samples))
                if occ and (ev := occ.update_frame(samples, t)):
                    events.append(ev)
                now = time.monotonic()
                if progress and now - last_report > 1.0:
                    last_report = now
                    progress(min(0.95, frame_number / total_frames), f"analysed {frames} frames")
        finally:
            sampler.close()

        # Drop flicker tracks and events that only reference them.
        kept = {k: v for k, v in tracks.items() if len(v.observations) >= p.min_track_observations}
        events = [e for e in events if all(tid in kept for tid in e.track_ids)]

        if self.embedder:
            if progress:
                progress(0.96, "computing appearance embeddings")
            for tr in kept.values():
                if tr.class_name == "person" and tr.crops:
                    vecs = self.embedder.embed([c for _, _, c in tr.crops])
                    tr.embeddings = [(t, v) for (_, t, _), v in zip(tr.crops, vecs)]

        elapsed = time.monotonic() - t0
        stats = {"frames_analysed": frames, "source_fps": src_fps, "sample_fps": p.sample_fps,
                 "elapsed_s": round(elapsed, 2), "analysis_fps": round(frames / elapsed, 2) if elapsed else None,
                 "tracks_total": len(tracks), "tracks_kept": len(kept), "events": len(events)}
        model_info = {"detector": {**self.detector.info, "frames_per_call": batch}, "tracker": tracker.params,
                      "appearance": self.embedder.info if self.embedder else None,
                      "event_analysers": list(p.events), "engine": "ai_engine 1.0.0"}
        return AnalysisResult(kept, events, stats, model_info)

    def _detected(self, sampler, batch: int):
        """Frames in their original order, each with its detections; the detector sees `batch` frames per call.
        Tracking still processes one frame at a time, in order, so results do not depend on the batch size."""
        buf = []
        for item in sampler:
            buf.append(item)
            if len(buf) >= batch:
                yield from zip(buf, self.detector.detect_batch([f for _, _, f in buf]))
                buf = []
        if buf:
            yield from zip(buf, self.detector.detect_batch([f for _, _, f in buf]))

    @staticmethod
    def _keep_crops(tr: TrackResult, frame: np.ndarray, bbox: list[float], conf: float, t: float, k: int) -> None:
        w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if w < 12 or h < 24:
            return
        fh, fw = frame.shape[:2]
        touches_edge = bbox[0] <= 2 or bbox[1] <= 2 or bbox[2] >= fw - 2 or bbox[3] >= fh - 2
        score = w * h * conf * (0.5 if touches_edge else 1.0)
        if len(tr.observations) % 5 == 1:  # colour vote on every 5th observation
            c = dominant_color(frame, bbox)
            tr.colors[c] = tr.colors.get(c, 0) + 1
        if score > tr.best_score:
            tr.best_score, tr.best_crop, tr.best_t, tr.best_bbox = score, crop_box(frame, bbox), t, list(bbox)
        if tr.class_name != "person":
            return
        # Keep the k best crops at least 1 s apart (diverse poses for matching).
        if any(abs(t - ct) < 1.0 for _, ct, _ in tr.crops):
            better = [i for i, (s, ct, _) in enumerate(tr.crops) if abs(t - ct) < 1.0 and s < score]
            for i in better[:1]:
                tr.crops[i] = (score, t, crop_box(frame, bbox, pad=0.0))
            return
        if len(tr.crops) < k:
            tr.crops.append((score, t, crop_box(frame, bbox, pad=0.0)))
        else:
            worst = min(range(len(tr.crops)), key=lambda i: tr.crops[i][0])
            if tr.crops[worst][0] < score:
                tr.crops[worst] = (score, t, crop_box(frame, bbox, pad=0.0))
