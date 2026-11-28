"""ByteTrack multi-object tracking via `supervision`, as used in NewVis.AI-main/tracker.py.

Track IDs are only meaningful within ONE video stream. They are never identities and are never
compared across recordings — cross-recording similarity is the job of appearance.py, and its
output is a candidate list for human review.

Changes from the reference: debug printing removed; `lost_track_buffer` expressed in seconds and
converted using the sampling rate (the reference's 150 frames assumed full-rate input); class name
is carried through per detection instead of looked up by first matching class id.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ai_engine.detector import Detection


@dataclass
class TrackedBox:
    track_id: int
    bbox: list[float]
    confidence: float
    class_id: int
    class_name: str


class ByteTrackTracker:
    def __init__(self, frame_rate: float, activation_threshold: float = 0.45,
                 lost_track_seconds: float = 5.0, matching_threshold: float = 0.8) -> None:
        import supervision as sv

        self.params = {"activation_threshold": activation_threshold, "lost_track_seconds": lost_track_seconds,
                       "matching_threshold": matching_threshold, "frame_rate": frame_rate}
        self._tracker = sv.ByteTrack(
            track_activation_threshold=activation_threshold,
            lost_track_buffer=max(1, int(round(lost_track_seconds * frame_rate))),
            minimum_matching_threshold=matching_threshold,
            frame_rate=max(1, int(round(frame_rate))),
        )
        self._sv = sv
        self._names: dict[int, str] = {}

    def update(self, detections: list[Detection]) -> list[TrackedBox]:
        sv = self._sv
        if detections:
            xyxy = np.array([d.bbox for d in detections], dtype=np.float32)
            conf = np.array([d.confidence for d in detections], dtype=np.float32)
            cls = np.array([d.class_id for d in detections], dtype=np.int32)
            for d in detections:
                self._names[d.class_id] = d.class_name
        else:
            xyxy = np.empty((0, 4), dtype=np.float32)
            conf = np.empty((0,), dtype=np.float32)
            cls = np.empty((0,), dtype=np.int32)
        tracked = self._tracker.update_with_detections(sv.Detections(xyxy=xyxy, confidence=conf, class_id=cls))
        out: list[TrackedBox] = []
        if tracked.tracker_id is None:
            return out
        for i in range(len(tracked)):
            cid = int(tracked.class_id[i])
            c = float(tracked.confidence[i]) if tracked.confidence is not None else 0.0
            out.append(TrackedBox(int(tracked.tracker_id[i]), [float(v) for v in tracked.xyxy[i]], c, cid,
                                  self._names.get(cid, str(cid))))
        return out
