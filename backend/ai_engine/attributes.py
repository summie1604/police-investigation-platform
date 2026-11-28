"""Coarse dominant-colour attribute. From cctv_nlp-main/src/detector/attribute_extractor.py (unchanged
logic). Descriptive only: lighting, compression and white balance change apparent colour."""

from __future__ import annotations

import cv2
import numpy as np

_COLOR_MAP = [(0, 10, "red"), (10, 25, "orange"), (25, 35, "yellow"), (35, 85, "green"),
              (85, 125, "blue"), (125, 155, "purple"), (155, 180, "red")]
_SKIN_LOW = np.array([0, 20, 70], dtype=np.uint8)
_SKIN_HIGH = np.array([20, 255, 255], dtype=np.uint8)


def dominant_color(frame: np.ndarray, bbox: list[float]) -> str:
    x1, y1, x2, y2 = (int(v) for v in bbox[:4])
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return "unknown"
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    mask = cv2.bitwise_not(cv2.inRange(hsv, _SKIN_LOW, _SKIN_HIGH)) > 0
    sel = mask if np.any(mask) else np.ones(mask.shape, dtype=bool)
    sat, val, hue = hsv[:, :, 1][sel], hsv[:, :, 2][sel], hsv[:, :, 0][sel]
    if sat.size == 0:
        return "unknown"
    if float(np.median(sat)) < 40:
        v = float(np.median(val))
        return "black" if v < 60 else "white" if v > 200 else "silver" if v > 140 else "gray"
    dh = float(np.median(hue))
    for lo, hi, name in _COLOR_MAP:
        if lo <= dh < hi:
            return name
    return "unknown"


def crop(frame: np.ndarray, bbox: list[float], pad: float = 0.05) -> np.ndarray:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = bbox
    px, py = (x2 - x1) * pad, (y2 - y1) * pad
    x1, y1 = max(0, int(x1 - px)), max(0, int(y1 - py))
    x2, y2 = min(w, int(x2 + px)), min(h, int(y2 + py))
    c = frame[y1:y2, x1:x2]
    return c.copy() if c.size else np.zeros((1, 1, 3), dtype=np.uint8)
