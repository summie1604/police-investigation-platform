"""Possible physical altercation — port of NewVis.AI-main/anomaly_detector.py `check_anomaly`.

"Not a trained fight classifier" (reference docstring). Fires when two people stay close, both move,
move *against* each other (high relative motion), sustained for a streak and minimum duration, with
direction oscillation. All quantities are body-height normalised. Same defaults as the reference.
Expect misses (deliberately conservative) and false positives in crowds, sports or hugging.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from ai_engine.events import SuspectedEvent, TrackSample, classify


@dataclass
class AltercationConfig:
    rel_motion_thresh: float = 1.8
    move_floor: float = 0.4
    proximity_factor: float = 1.6
    streak: int = 4
    cooldown_s: float = 8.0
    min_duration_s: float = 2.0
    min_flips: int = 2
    ema_alpha: float = 0.4
    min_samples: int = 3


class AltercationAnalyzer:
    def __init__(self, config: AltercationConfig | None = None) -> None:
        self.cfg = config or AltercationConfig()
        self._tracks: dict[int, dict] = {}
        self._pairs: dict[tuple[int, int], dict] = {}
        self._cool: dict[tuple[int, int], float] = {}

    def _update_track(self, s: TrackSample) -> dict:
        prev = self._tracks.get(s.track_id)
        a = self.cfg.ema_alpha
        if prev is None:
            st = {"t": s.t, "cx": s.cx, "cy": s.cy, "vx": 0.0, "vy": 0.0, "h": s.h, "n": 1}
        else:
            dt = max(1e-3, s.t - prev["t"])
            st = {"t": s.t, "cx": s.cx, "cy": s.cy, "h": s.h, "n": prev["n"] + 1,
                  "vx": a * (s.cx - prev["cx"]) / dt + (1 - a) * prev["vx"],
                  "vy": a * (s.cy - prev["cy"]) / dt + (1 - a) * prev["vy"]}
        self._tracks[s.track_id] = st
        return st

    def update_frame(self, people: list[TrackSample]) -> list[SuspectedEvent]:
        c = self.cfg
        people = [p for p in people if p.class_name == "person"]
        states = {p.track_id: self._update_track(p) for p in people}
        fired: list[SuspectedEvent] = []
        for i in range(len(people)):
            for j in range(i + 1, len(people)):
                a, b = people[i], people[j]
                key = (min(a.track_id, b.track_id), max(a.track_id, b.track_id))
                sa, sb = states[a.track_id], states[b.track_id]
                avg_h, avg_w = max(1.0, (sa["h"] + sb["h"]) / 2), max(1.0, (a.w + b.w) / 2)
                dist = math.hypot(a.cx - b.cx, a.cy - b.cy)
                if dist > c.proximity_factor * avg_w or sa["n"] < c.min_samples or sb["n"] < c.min_samples:
                    self._pairs.pop(key, None)
                    continue
                speed_a = math.hypot(sa["vx"], sa["vy"]) / avg_h
                speed_b = math.hypot(sb["vx"], sb["vy"]) / avg_h
                rvx, rvy = sa["vx"] - sb["vx"], sa["vy"] - sb["vy"]
                rel = math.hypot(rvx, rvy) / avg_h
                if not (speed_a >= c.move_floor and speed_b >= c.move_floor and rel >= c.rel_motion_thresh):
                    self._pairs.pop(key, None)
                    continue
                rec = self._pairs.setdefault(key, {"streak": 0, "t0": a.t, "hist": deque(maxlen=8)})
                rec["streak"] += 1
                rec["hist"].append((rvx, rvy))
                duration = a.t - rec["t0"]
                if rec["streak"] < c.streak or duration < c.min_duration_s:
                    continue
                flips = _flips(rec["hist"])
                if c.min_flips > 0 and flips < c.min_flips:
                    continue
                if a.t - self._cool.get(key, -1e9) < c.cooldown_s:
                    continue
                self._cool[key] = a.t
                margin = max(0.0, min(1.0, (rel - c.rel_motion_thresh) / max(0.1, c.rel_motion_thresh)))
                conf = classify(margin, (0.3, 0.8))
                if flips >= max(1, c.min_flips) + 2 and conf != "high":
                    conf = "high" if conf == "medium" else "medium"
                crowd = sum(1 for p in people if p.track_id not in key and
                            math.hypot(p.cx - (a.cx + b.cx) / 2, p.cy - (a.cy + b.cy) / 2) <= c.proximity_factor * 2 * avg_w)
                fired.append(SuspectedEvent(
                    "altercation", rec["t0"], a.t, list(key), conf,
                    {"distance_body_widths": round(dist / avg_w, 2), "relative_motion_bh_per_s": round(rel, 2),
                     "duration_s": round(duration, 2), "oscillation_flips": flips, "nearby_people": crowd,
                     "frame_number": a.frame_number},
                    f"Tracks {key[0]} and {key[1]} stayed close while moving rapidly against each other for "
                    f"{duration:.1f}s (motion heuristic; could be play, sport, or crowding).",
                ))
        return fired


def _flips(hist) -> int:
    flips, psx, psy = 0, 0, 0
    for rvx, rvy in hist:
        sx = 1 if rvx > 0 else -1 if rvx < 0 else 0
        sy = 1 if rvy > 0 else -1 if rvy < 0 else 0
        if psx and sx and sx != psx:
            flips += 1
        if psy and sy and sy != psy:
            flips += 1
        psx, psy = sx or psx, sy or psy
    return flips
