"""Rule-based (heuristic) event analysers.

None of these is a trained behaviour-recognition model. Every event they emit is a *suspected*
event with `detection_method="heuristic"` and the measurements that triggered it, so an
investigator can judge it. Supported event types and their honest status:

| type          | basis                                              | validated accuracy |
|---------------|----------------------------------------------------|--------------------|
| running       | bbox-height-normalised speed (NewVis running.py)   | NewVis: P=0.0 R=0.0, n=6 (confuses cycling) |
| fall          | aspect-ratio transition + centroid drop (fall_detector.py) | synthetic tests only |
| altercation   | proximity + relative motion + oscillation (anomaly_detector.py) | synthetic tests only |
| loitering     | continuous track presence ≥ threshold              | deterministic given tracking |
| line_crossing | centroid changes side of a configured line         | deterministic given tracking |
| occupancy     | person count ≥ configured maximum, sustained       | deterministic given detection |

"Uniform detection" from the reference project (3 hard-coded shirt colours) is intentionally not
ported — it is not meaningful for police work.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TrackSample:
    track_id: int
    class_name: str
    bbox: tuple[float, float, float, float]
    t: float
    frame_number: int
    frame_shape: tuple[int, int]

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2

    @property
    def w(self) -> float:
        return max(1.0, self.bbox[2] - self.bbox[0])

    @property
    def h(self) -> float:
        return max(1.0, self.bbox[3] - self.bbox[1])


@dataclass
class SuspectedEvent:
    event_type: str
    start_t: float
    end_t: float
    track_ids: list[int]
    confidence_class: str  # low | medium | high — margin over threshold, NOT a probability
    measurements: dict = field(default_factory=dict)
    description: str = ""
    detection_method: str = "heuristic"


def classify(value: float, cutoffs: tuple[float, float]) -> str:
    lo, hi = cutoffs
    return "high" if value >= hi else "medium" if value >= lo else "low"
