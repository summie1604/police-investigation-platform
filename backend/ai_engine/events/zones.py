"""Deterministic analysers: loitering (dwell), line crossing, occupancy.

Re-implemented from NewVis.AI-main incident_manager.py (dwell timer), line_counter.py (signed side
test) and zone_logic.py (occupancy). Geometry uses normalised 0..1 coordinates so configuration is
resolution-independent. They are correct *given* correct tracking — a track ID switch splits dwell
time and can double-count crossings.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ai_engine.events import SuspectedEvent, TrackSample


def point_in_polygon(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


def _norm(s: TrackSample) -> tuple[float, float]:
    h, w = s.frame_shape
    return s.cx / w, s.bbox[3] / h  # foot point


@dataclass
class LoiteringConfig:
    dwell_seconds: float = 60.0
    zone: list[tuple[float, float]] | None = None  # normalised polygon; None = whole frame
    max_gap_s: float = 3.0  # track absence longer than this resets dwell


class LoiteringAnalyzer:
    def __init__(self, config: LoiteringConfig | None = None) -> None:
        self.cfg = config or LoiteringConfig()
        self._st: dict[int, dict] = {}

    def update(self, s: TrackSample) -> SuspectedEvent | None:
        if s.class_name != "person":
            return None
        c = self.cfg
        x, y = _norm(s)
        inside = c.zone is None or point_in_polygon(x, y, c.zone)
        st = self._st.get(s.track_id)
        if not inside:
            self._st.pop(s.track_id, None)
            return None
        if st is None or s.t - st["last"] > c.max_gap_s:
            self._st[s.track_id] = {"start": s.t, "last": s.t, "fired": False}
            return None
        st["last"] = s.t
        dwell = s.t - st["start"]
        if dwell >= c.dwell_seconds and not st["fired"]:
            st["fired"] = True
            return SuspectedEvent(
                "loitering", st["start"], s.t, [s.track_id], "medium",
                {"dwell_s": round(dwell, 1), "threshold_s": c.dwell_seconds, "zone": c.zone or "full_frame"},
                f"Track {s.track_id} remained in {'the zone' if c.zone else 'view'} for {dwell:.0f}s "
                f"(threshold {c.dwell_seconds:.0f}s). Prolonged presence is not by itself suspicious.",
                detection_method="rule",
            )
        return None

    def finalise(self) -> None:
        self._st.clear()


@dataclass
class LineConfig:
    name: str
    a: tuple[float, float]
    b: tuple[float, float]
    in_label: str = "in"
    out_label: str = "out"


class LineCrossingAnalyzer:
    def __init__(self, lines: list[LineConfig]) -> None:
        self.lines = lines
        self._side: dict[tuple[int, str], float] = {}

    def update(self, s: TrackSample) -> list[SuspectedEvent]:
        out = []
        x, y = _norm(s)
        for ln in self.lines:
            (ax, ay), (bx, by) = ln.a, ln.b
            side = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
            key = (s.track_id, ln.name)
            prev = self._side.get(key)
            self._side[key] = side
            # segment test: crossing point must lie within the line segment
            if prev is None or prev == 0 or side == 0 or (prev > 0) == (side > 0):
                continue
            t = ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / max(1e-9, (bx - ax) ** 2 + (by - ay) ** 2)
            if not -0.05 <= t <= 1.05:
                continue
            direction = ln.in_label if side > 0 else ln.out_label
            out.append(SuspectedEvent(
                "line_crossing", s.t, s.t, [s.track_id], "high",
                {"line": ln.name, "direction": direction, "class_name": s.class_name, "frame_number": s.frame_number},
                f"{s.class_name.capitalize()} track {s.track_id} crossed line '{ln.name}' ({direction}).",
                detection_method="rule",
            ))
        return out


@dataclass
class OccupancyConfig:
    max_people: int
    zone: list[tuple[float, float]] | None = None
    sustain_s: float = 3.0
    cooldown_s: float = 60.0


@dataclass
class OccupancyAnalyzer:
    cfg: OccupancyConfig
    _over_since: float | None = None
    _last_fire: float = -1e9
    _peak: int = 0
    _ids: set = field(default_factory=set)

    def update_frame(self, people: list[TrackSample], t: float) -> SuspectedEvent | None:
        inside = [p for p in people if p.class_name == "person" and
                  (self.cfg.zone is None or point_in_polygon(*_norm(p), self.cfg.zone))]
        n = len(inside)
        if n >= self.cfg.max_people:
            if self._over_since is None:
                self._over_since, self._peak, self._ids = t, n, set()
            self._peak = max(self._peak, n)
            self._ids.update(p.track_id for p in inside)
            if t - self._over_since >= self.cfg.sustain_s and t - self._last_fire >= self.cfg.cooldown_s:
                self._last_fire = t
                return SuspectedEvent(
                    "occupancy", self._over_since, t, sorted(self._ids), "high",
                    {"peak_count": self._peak, "max_people": self.cfg.max_people, "zone": self.cfg.zone or "full_frame"},
                    f"{self._peak} people detected (configured maximum {self.cfg.max_people}).",
                    detection_method="rule",
                )
        else:
            self._over_since = None
        return None
