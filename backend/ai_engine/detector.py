"""YOLOv8 object detector (COCO classes only).

Adapted from cctv_nlp-main/src/detector/yolo_detector.py: same device selection and result
parsing; confidence threshold and class filter are now parameters, and the model path is explicit.
The model detects the 80 COCO classes — nothing else (no weapons, no behaviours, no faces).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Classes that matter for investigations; others are still detectable but ignored by default.
DEFAULT_CLASSES = ("person", "bicycle", "car", "motorcycle", "bus", "truck",
                   "backpack", "handbag", "suitcase", "umbrella", "cell phone")
# Note: COCO also contains "knife" and "baseball bat", trained mostly on kitchen/sports imagery.
# They are deliberately not enabled by default: this is not a weapon detector.


@dataclass
class Detection:
    bbox: list[float]  # x1, y1, x2, y2 in pixels
    confidence: float
    class_id: int
    class_name: str


def best_device(preferred: str = "auto") -> str:
    if preferred != "auto":
        return preferred
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class YOLODetector:
    def __init__(self, model_path: str, confidence: float = 0.40, device: str = "auto",
                 classes: tuple[str, ...] | None = DEFAULT_CLASSES, imgsz: int = 640) -> None:
        from ultralytics import YOLO

        self.model_path = model_path
        self.device = best_device(device)
        self.confidence = confidence
        self.imgsz = imgsz
        self._model = YOLO(model_path)
        self.names: dict[int, str] = dict(self._model.names)
        self._class_ids = None
        if classes:
            wanted = set(classes)
            self._class_ids = [i for i, n in self.names.items() if n in wanted]

    @property
    def info(self) -> dict:
        return {"model": self.model_path.split("/")[-1], "device": self.device,
                "confidence_threshold": self.confidence, "imgsz": self.imgsz,
                "classes": [self.names[i] for i in self._class_ids] if self._class_ids else "all-coco"}

    def detect(self, frame: np.ndarray) -> list[Detection]:
        return self.detect_batch([frame])[0]

    def detect_batch(self, frames: list[np.ndarray]) -> list[list[Detection]]:
        """Several frames in one model call (roadmap Phase 3): 1.3-2.5x faster than one at a time on CPU and Apple
        GPU, with identical detections (benchmark/profile_analysis.py checks the equality)."""
        results = self._model.predict(list(frames), conf=self.confidence, classes=self._class_ids,
                                      device=self.device, imgsz=self.imgsz, verbose=False)
        out: list[list[Detection]] = []
        for r in results:
            dets: list[Detection] = []
            if r.boxes is not None:
                for x1, y1, x2, y2, conf, cls in r.boxes.data.cpu().numpy():
                    cid = int(cls)
                    dets.append(Detection([float(x1), float(y1), float(x2), float(y2)], float(conf), cid,
                                          self.names.get(cid, str(cid))))
            out.append(dets)
        return out
