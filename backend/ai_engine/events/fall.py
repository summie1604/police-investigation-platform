"""Suspected fall — port of NewVis.AI-main/fall_detector.py `check_fall` (same thresholds).

A fall is a transition inside a sliding window: mostly upright in the first half, horizontal now,
and the centroid dropped by ≥ 0.5 body-heights. EMA smoothing, per-track cooldown. Pose
verification from the reference is not ported (needs an extra model); a lying person seen from
above, or a person bending to pick something up, can trigger it.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from ai_engine.events import SuspectedEvent, TrackSample, classify


@dataclass
class FallConfig:
    window_size: int = 8
    min_history: int = 5
    standing_max_ratio: float = 0.8
    fallen_min_ratio: float = 1.2
    vertical_drop_ratio: float = 0.5
    standing_majority: float = 0.6
    cooldown_s: float = 5.0
    ema_alpha: float = 0.25


class FallAnalyzer:
    def __init__(self, config: FallConfig | None = None) -> None:
        self.cfg = config or FallConfig()
        self._hist: dict[int, deque] = {}
        self._sm: dict[int, dict] = {}
        self._last: dict[int, float] = {}

    def update(self, s: TrackSample) -> SuspectedEvent | None:
        if s.class_name != "person":
            return None
        c = self.cfg
        ratio, cy, h = s.w / s.h, s.cy, s.h
        sm = self._sm.get(s.track_id)
        a = c.ema_alpha
        sm = {"ratio": ratio, "cy": cy, "h": h} if sm is None else {
            "ratio": a * ratio + (1 - a) * sm["ratio"], "cy": a * cy + (1 - a) * sm["cy"], "h": a * h + (1 - a) * sm["h"]}
        self._sm[s.track_id] = sm
        hist = self._hist.setdefault(s.track_id, deque(maxlen=c.window_size))
        hist.append({"t": s.t, **sm})
        if len(hist) < c.min_history:
            return None
        first, last = hist[0], hist[-1]
        half = max(1, len(hist) // 2)
        upright = sum(1 for x in list(hist)[:half] if x["ratio"] < c.standing_max_ratio) / half
        drop = (last["cy"] - first["cy"]) / first["h"]
        if not (upright >= c.standing_majority and last["ratio"] > c.fallen_min_ratio and drop > c.vertical_drop_ratio):
            return None
        if s.t - self._last.get(s.track_id, -1e9) < c.cooldown_s:
            return None
        self._last[s.track_id] = s.t
        return SuspectedEvent(
            "fall", first["t"], s.t, [s.track_id], classify(drop, (c.vertical_drop_ratio, 0.9)),
            {"aspect_ratio_before": round(first["ratio"], 2), "aspect_ratio_after": round(last["ratio"], 2),
             "vertical_drop_body_heights": round(drop, 2), "window_s": round(s.t - first["t"], 2),
             "frame_number": s.frame_number, "bbox": [round(v, 1) for v in s.bbox]},
            f"Track {s.track_id} bounding box changed from upright to horizontal with a "
            f"{drop:.2f} body-height drop (geometry heuristic; not pose-verified).",
        )
