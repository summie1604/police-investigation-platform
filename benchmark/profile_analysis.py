"""Where does analysis time go, and does batching YOLO help? (roadmap Phase 3, capacity)

For one clip at the platform's sampling rate (5 fps) it measures, on the chosen device:
  decode     frame sampling only (the platform's FrameSampler)
  detect_1   YOLO one frame at a time (what the platform does today)
  detect_B   YOLO B frames per call
and checks that batched detections equal per-frame detections (same boxes within 0.5 px, same classes and scores
within 0.005), because a speed-up that changes results would change evidence.

backend/.venv/bin/python benchmark/profile_analysis.py <clip> [--device cpu|mps|cuda] [--batch 8] [--model yolov8s.pt]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--fps", type=float, default=5.0)
    ap.add_argument("--model", default=str(ROOT / "backend" / "models" / "yolov8s.pt"))
    ap.add_argument("--max-frames", type=int, default=300)
    a = ap.parse_args()
    import numpy as np

    from ai_engine.detector import YOLODetector
    from ai_engine.video import FrameSampler

    t0 = time.perf_counter()
    frames = []
    for _, _, f in FrameSampler(a.clip, target_fps=a.fps):
        frames.append(f)
        if len(frames) >= a.max_frames:
            break
    decode_s = time.perf_counter() - t0
    det = YOLODetector(a.model, device=a.device)
    det.detect(frames[0])                                            # warm-up (model load, kernels)
    model = det._model

    t0 = time.perf_counter()
    single = [det.detect(f) for f in frames]
    single_s = time.perf_counter() - t0

    def batch_detect(chunk):
        rs = model.predict(chunk, conf=det.confidence, classes=det._class_ids, device=det.device, imgsz=det.imgsz,
                           verbose=False)
        return [r.boxes.data.cpu().numpy() if r.boxes is not None else np.zeros((0, 6)) for r in rs]

    batch_detect(frames[:a.batch])                                   # warm-up for this batch shape
    t0 = time.perf_counter()
    batched = []
    for i in range(0, len(frames), a.batch):
        batched += batch_detect(frames[i:i + a.batch])
    batch_s = time.perf_counter() - t0

    same, worst = True, 0.0
    for s, b in zip(single, batched):
        sa = np.array([[*d.bbox, d.confidence, d.class_id] for d in s]).reshape(-1, 6)
        if sa.shape != b.shape:
            same = False
            continue
        if len(sa):
            sa, b = sa[np.lexsort(sa.T[::-1])], b[np.lexsort(b.T[::-1])]
            worst = max(worst, float(np.abs(sa[:, :4] - b[:, :4]).max()))
            same &= bool(np.abs(sa[:, :4] - b[:, :4]).max() <= 0.5 and np.abs(sa[:, 4] - b[:, 4]).max() <= 0.005
                         and (sa[:, 5] == b[:, 5]).all())
    n = len(frames)
    out = {"clip": Path(a.clip).name, "resolution": f"{frames[0].shape[1]}x{frames[0].shape[0]}", "frames": n,
           "device": det.device, "model": Path(a.model).name,
           "decode_ms_per_frame": round(1000 * decode_s / n, 2),
           "detect_ms_per_frame_single": round(1000 * single_s / n, 2),
           f"detect_ms_per_frame_batch{a.batch}": round(1000 * batch_s / n, 2),
           "batch_speedup": round(single_s / batch_s, 2), "batched_equals_single": same,
           "max_box_difference_px": round(worst, 3)}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
