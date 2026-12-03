"""Frame-level benchmark of the firearm detector (PAWS cctv_gun_detector.pt) exactly as configured in the platform
(weapon.CONFIG: zoomed crops around each detected person, YOLOv8s people at conf 0.40), on the University of Seville
Mock Attack dataset, HELD-OUT cameras 5 and 7 (camera 1 was used to choose the configuration, docs/20).

Ground truth = the dataset authors' boxes. A frame is POSITIVE if it has a Handgun or Short_rifle box, NEGATIVE if it
has no object at all; knife-only frames are left out (fixed before running). A positive frame is a true positive only
if a detection at or above the threshold overlaps a labelled firearm box (IoU >= 0.1); a detection anywhere else on a
positive frame is a localisation miss. Scores are reported at the platform's per-frame cut-off (0.40) and at the
display threshold (0.77). Per-frame scores are stored so the precision-recall curve can be drawn; nothing is tuned.

backend/.venv/bin/python benchmark/firearm_frames.py --images <Mock Attack Images> --out benchmark/results/firearm_frames.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))
sys.path.insert(0, str(HERE.parent / "backend" / "evaluation"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True)
    ap.add_argument("--cams", nargs="+", default=["Cam5", "Cam7"])
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    import cv2
    import psutil
    from ultralytics import YOLO

    from ai_engine.detector import best_device
    from app.config import get_settings
    from app.services.detectors import weapon
    from weapon_check import load

    s = get_settings()
    dev = best_device(s.yolo_device)
    people_model = YOLO(str(weapon._abs(s.yolo_model)))
    gun, _ = weapon.load_model()
    frames = load(a.images, a.cams)
    proc = psutil.Process()
    proc.cpu_percent(None)
    rows, t_all = [], time.time()
    for i, (img, kind, gt) in enumerate(frames):
        f = cv2.imread(img)
        t0 = time.time()
        p = people_model(f, classes=[0], conf=0.40, device=dev, verbose=False)[0]
        people = [(k, [float(v) for v in b]) for k, b in enumerate(p.boxes.xyxy.cpu().numpy())]
        t1 = time.time()
        dets = weapon.frame_detections(gun, dev, f, people, weapon.CONFIG)
        t2 = time.time()
        best_any = max((d["conf"] for d in dets), default=0.0)
        best_on_gt = max((d["conf"] for d in dets if any(weapon._iou(d["box"], g) >= 0.1 for g in gt)), default=0.0)
        rows.append({"image": os.path.basename(img), "cam": os.path.basename(img).split("-")[0], "label": kind,
                     "n_gt": len(gt), "n_people": len(people), "best_any": round(best_any, 4),
                     "best_on_gt": round(best_on_gt, 4), "person_ms": round((t1 - t0) * 1000, 1),
                     "gun_ms": round((t2 - t1) * 1000, 1)})
        if i % 500 == 0:
            print(i, len(frames), flush=True)
    wall = time.time() - t_all
    json.dump({"config": weapon.CONFIG, "model": weapon.MODEL_VERSION, "weights_sha256": weapon.EXPECTED_SHA256,
               "people_model": str(s.yolo_model), "device": str(dev), "cams": a.cams, "frames": len(rows), "wall_s": round(wall, 1),
               "process_cpu_percent_avg": proc.cpu_percent(None), "peak_rss_mb": round(proc.memory_info().rss / 1e6, 1),
               "rows": rows}, open(a.out, "w"), indent=0)
    print("done", len(rows), "frames in", round(wall), "s")


if __name__ == "__main__":
    main()
