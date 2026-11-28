"""Suspected running — port of NewVis.AI-main/running.py `check_running`.

Same algorithm and defaults: EMA-smoothed geometry for reported speed, RAW speed for the sustained
counter, direction coherence, size-stability guard against bbox ballooning, edge-of-frame
suppression, cooldown. Speed is in bbox-heights per second (camera-calibration free).
Known weakness (measured in the reference project): cyclists are reported as running.
"""

from __future__ import annotations

from dataclasses import dataclass

from ai_engine.events import SuspectedEvent, TrackSample, classify


@dataclass
class RunningConfig:
    speed_threshold: float = 1.8
    min_samples: int = 4
    sustained_samples: int = 2
    direction_check: bool = True
    edge_margin_pct: float = 0.05
    max_size_change_ratio: float = 2.2
    cooldown_s: float = 5.0
    ema_alpha: float = 0.15


class RunningAnalyzer:
    def __init__(self, config: RunningConfig | None = None) -> None:
        self.cfg = config or RunningConfig()
        self._h: dict[int, dict] = {}

    def update(self, s: TrackSample) -> SuspectedEvent | None:
        if s.class_name != "person":
            return None
        c = self.cfg
        cx, cy, height = s.cx, s.cy, s.h
        st = self._h.get(s.track_id)
        if st is None:
            self._h[s.track_id] = {"prev": (cx, cy, height), "raw_prev": (cx, cy, height), "t": s.t,
                                   "samples": 0, "sustained": 0, "vx": 0.0, "vy": 0.0,
                                   "last_alert": -1e9, "size_base": height, "run_start": None}
            return None
        dt = s.t - st["t"]
        if dt <= 0:
            return None
        px, py, ph = st["prev"]
        a = c.ema_alpha
        scx, scy, sh = a * cx + (1 - a) * px, a * cy + (1 - a) * py, a * height + (1 - a) * ph
        speed = _speed(st["prev"], (scx, scy, sh), dt)
        raw_speed = _speed(st["raw_prev"], (cx, cy, height), dt)
        vx, vy = (scx - px) / dt, (scy - py) / dt
        coherent = (vx * st["vx"] + vy * st["vy"] >= 0) or (st["vx"] == 0 and st["vy"] == 0)
        st.update(prev=(scx, scy, sh), raw_prev=(cx, cy, height), t=s.t, samples=st["samples"] + 1, vx=vx, vy=vy)

        ratio = height / max(1.0, st["size_base"])
        stable = (1 / c.max_size_change_ratio) <= ratio <= c.max_size_change_ratio
        sa = a if stable else a * 0.2
        st["size_base"] = sa * height + (1 - sa) * st["size_base"]

        over = raw_speed >= c.speed_threshold and stable
        if over and (coherent or not c.direction_check):
            if st["sustained"] == 0:
                st["run_start"] = s.t - dt
            st["sustained"] += 1
        else:
            st["sustained"] = 0

        if (st["sustained"] >= c.sustained_samples and st["samples"] >= c.min_samples
                and not _edge(scx, scy, s.frame_shape, c.edge_margin_pct)
                and s.t - st["last_alert"] >= c.cooldown_s):
            st["last_alert"] = s.t
            margin = max(0.0, min(1.0, (speed - c.speed_threshold) / max(0.1, c.speed_threshold)))
            conf = classify(margin, (0.25, 0.75))
            if not coherent and conf == "high":
                conf = "medium"
            return SuspectedEvent(
                "running", st["run_start"] or s.t, s.t, [s.track_id], conf,
                {"raw_speed_bh_per_s": round(raw_speed, 3), "smoothed_speed_bh_per_s": round(speed, 3),
                 "speed_threshold": c.speed_threshold, "sustained_samples": st["sustained"],
                 "direction_coherent": bool(coherent), "frame_number": s.frame_number,
                 "bbox": [round(v, 1) for v in s.bbox]},
                f"Track {s.track_id} moved at ~{raw_speed:.1f} body-heights/s for {st['sustained']} samples "
                "(threshold-based; may also be cycling or camera motion).",
            )
        return None


def _speed(prev, curr, dt: float) -> float:
    (px, py, ph), (cx, cy, ch) = prev, curr
    return (((cx - px) ** 2 + (cy - py) ** 2) ** 0.5 / max(1.0, (ph + ch) / 2)) / dt


def _edge(cx: float, cy: float, shape, margin: float) -> bool:
    if margin <= 0:
        return False
    h, w = shape
    return cx < w * margin or cx > w * (1 - margin) or cy < h * margin or cy > h * (1 - margin)
