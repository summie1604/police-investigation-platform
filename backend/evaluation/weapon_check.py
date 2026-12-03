"""Offline check for the experimental firearm detector (docs/20, phase 2). RESEARCH ONLY.

Uses the University of Seville "Mock Attack" CCTV dataset (CC BY-NC 4.0, academic research only; never bundled
with the platform; pass its Images/ folder). Frame-level, firearm only, detections must be linked to a person, as in
the platform. Temporal voting is NOT applied here (frames are 2 fps stills), so platform episodes are stricter.

Protocol, fixed before running:
  * choose: camera 1 only. Candidate settings below; for each, thresholds 0.15 (PAWS author), 0.25, 0.40.
    Rule: the highest firearm-frame recall whose false-alarm rate on frames labelled empty is <= 5%;
    if none qualifies, the lowest false-alarm rate.
  * evaluate once: cameras 5 and 7, with the chosen setting only.
Frames labelled empty can still show weapons the annotators skipped, so false-alarm rates are upper bounds.

python -I evaluation/weapon_check.py --images <.../Images> --cams Cam1 --select
python -I evaluation/weapon_check.py --images <.../Images> --cams Cam5 Cam7 --mode full+crops --conf 0.40
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CANDIDATES = [{"mode": "full", "full_imgsz": 640}, {"mode": "crops", "full_imgsz": 640},
              {"mode": "full+crops", "full_imgsz": 640}, {"mode": "full+crops", "full_imgsz": 1280}]
THRESHOLDS = [0.15, 0.25, 0.40]
FIREARMS = {"Handgun", "Short_rifle"}


def load(images: str, cams: list[str]):
    out = []
    for x in sorted(glob.glob(os.path.join(images, "*.xml"))):
        if os.path.basename(x).split("-")[0] not in cams:
            continue
        objs = ET.parse(x).getroot().findall("object")
        fire = [[float(o.find("bndbox").find(k).text) for k in ("xmin", "ymin", "xmax", "ymax")]
                for o in objs if o.find("name").text in FIREARMS]
        kind = "firearm" if fire else ("empty" if not objs else "other")   # knife-only frames are left out
        if kind != "other":
            out.append((x[:-4] + ".jpg", kind, fire))
    return out


def run(frames, cfg, people_model, device):
    import cv2

    from app.services.detectors import weapon
    model, _ = weapon.load_model()
    res, times = [], []
    for img, kind, gt in frames:
        f = cv2.imread(img)
        p = people_model(f, classes=[0], conf=0.40, device=device, verbose=False)[0]
        people = [(i, [float(v) for v in b]) for i, b in enumerate(p.boxes.xyxy.cpu().numpy())]
        t0 = time.time()
        dets = weapon.frame_detections(model, device, f, people, cfg)
        times.append(time.time() - t0)
        res.append((kind, gt, dets))
    return res, sorted(times)[len(times) // 2]


def score(res, thr):
    from app.services.detectors.weapon import _iou
    pos = tp = neg = fa = 0
    for kind, gt, dets in res:
        d = [x for x in dets if x["conf"] >= thr]
        if kind == "firearm":
            pos += 1
            tp += any(_iou(x["box"], g) >= 0.1 for x in d for g in gt)
        else:
            neg += 1
            fa += bool(d)
    return {"firearm_frames": pos, "recall": round(tp / max(pos, 1), 3), "empty_frames": neg, "false_alarm_rate": round(fa / max(neg, 1), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True)
    ap.add_argument("--cams", nargs="+", required=True)
    ap.add_argument("--select", action="store_true")
    ap.add_argument("--mode")
    ap.add_argument("--full-imgsz", type=int, default=640)
    ap.add_argument("--conf", type=float)
    a = ap.parse_args()
    from ultralytics import YOLO

    from ai_engine.detector import best_device
    from app.config import get_settings
    from app.services.detectors import weapon
    s = get_settings()
    device = best_device(s.yolo_device)
    people = YOLO(str(weapon._abs(s.yolo_model)))
    frames = load(a.images, a.cams)
    out = {"cams": a.cams, "frames": len(frames), "results": []}
    cands = CANDIDATES if a.select else [{"mode": a.mode, "full_imgsz": a.full_imgsz}]
    for c in cands:
        cfg = {**weapon.CONFIG, **c, "conf": min(THRESHOLDS)}
        res, ms = run(frames, cfg, people, device)
        for thr in (THRESHOLDS if a.select else [a.conf]):
            r = {**c, "conf": thr, **score(res, thr), "ms_per_frame": round(ms * 1000)}
            out["results"].append(r)
            print(json.dumps(r), flush=True)
    if a.select:
        ok = [r for r in out["results"] if r["false_alarm_rate"] <= 0.05]
        out["chosen"] = max(ok, key=lambda r: r["recall"]) if ok else min(out["results"], key=lambda r: r["false_alarm_rate"])
        print("CHOSEN", json.dumps(out["chosen"]))
    print(json.dumps({k: v for k, v in out.items() if k != "results"}))


if __name__ == "__main__":
    main()
