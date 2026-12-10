"""Phase 2 harness (docs/25 §3.2): firearm detector variants on DEVELOPMENT data only. The PAWS model is unchanged.

Variants (one change each against G0 = the platform's weapon.CONFIG):
  G0  crops around people (person detector conf 0.40), frame as recorded
  G3  full frame at 1280 + crops
  G4  CLAHE contrast enhancement of the frame's luminance before detection
  G5  person detector conf 0.25 (more people found in the dark)
Every frame score is stored (detection floor 0.10) so thresholds can be swept afterwards without re-running.
Temporal variants G2 (4 fps instead of 2) and G6 (2 hits instead of 3 in 4 s) are evaluated from the same 4 fps scores.

Data: --frames = Mock Attack camera 1 (frame labels, used before to choose the platform config: dev only);
      --videos = benchmark/dev/dev_clips.csv clips (Shooting positives vs Normal/Burglary/Shoplifting/Stealing negatives).
Approximation stated in the report: people come from per-frame YOLO detection here, not from ByteTrack tracks, and votes
are counted per clip rather than per track.

backend/.venv/bin/python benchmark/dev/firearm_candidates.py --frames <Mock Attack Images> --videos <ucf_dev dir>
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "backend"))
sys.path.insert(0, str(HERE.parent.parent / "backend" / "evaluation"))
sys.path.insert(0, str(HERE.parent))

VARIANTS = {"G0": {}, "G3": {"mode": "full+crops", "full_imgsz": 1280}, "G4": {"clahe": True}, "G5": {"person_conf": 0.25}}
FLOOR = 0.10


def prep(frame, v):
    import cv2
    if not v.get("clahe"):
        return frame
    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def detect(frame, v, people_model, gun, dev, weapon):
    f = prep(frame, v)
    p = people_model(f, classes=[0], conf=v.get("person_conf", 0.40), device=dev, verbose=False)[0]
    people = [(k, [float(x) for x in b]) for k, b in enumerate(p.boxes.xyxy.cpu().numpy())]
    cfg = {**weapon.CONFIG, "conf": FLOOR, **{k: v[k] for k in ("mode", "full_imgsz") if k in v}}
    return weapon.frame_detections(gun, dev, f, people, cfg), len(people)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames")
    ap.add_argument("--videos")
    ap.add_argument("--fps", type=float, default=4.0)
    ap.add_argument("--only", nargs="*", help="variants to run (default all)")
    a = ap.parse_args()
    import cv2
    from ultralytics import YOLO

    from ai_engine.detector import best_device
    from app.config import get_settings
    from app.services.detectors import weapon
    from make_splits import assert_dev
    from weapon_check import load
    s = get_settings()
    dev = best_device(s.yolo_device)
    people_model = YOLO(str(weapon._abs(s.yolo_model)))
    gun, _ = weapon.load_model()
    variants = {k: v for k, v in VARIANTS.items() if not a.only or k in a.only}
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    if a.frames:                                      # Mock Attack camera 1 (dev); cameras 5 and 7 stay locked
        frames = load(a.frames, ["Cam1"])
        res = {k: [] for k in variants}
        for img, kind, gt in frames:
            fr = cv2.imread(img)
            for k, v in variants.items():
                t0 = time.time()
                dets, n = detect(fr, v, people_model, gun, dev, weapon)
                res[k].append({"label": kind, "best_any": max((d["conf"] for d in dets), default=0.0),
                               "best_on_gt": max((d["conf"] for d in dets if any(weapon._iou(d["box"], g) >= 0.1 for g in gt)), default=0.0),
                               "people": n, "ms": round((time.time() - t0) * 1000, 1)})
        json.dump({"frames": len(frames), "variants": variants, "rows": res}, open(out_dir / "firearm_frames_cam1.json", "w"))
        print("cam1 done", len(frames), flush=True)
    if a.videos:
        clips = [r for r in csv.DictReader(open(HERE / "dev_clips.csv")) if r["firearm_role"] in ("positive", "negative")]
        store = out_dir / "firearm_video_scores.jsonl"
        done = set()
        if store.exists():
            done = {(json.loads(l)["video_id"], json.loads(l)["variant"]) for l in open(store)}
        with open(store, "a") as fh:
            for c in clips:
                assert_dev(c["video_id"])
                todo = [k for k in variants if (c["video_id"], k) not in done]
                if not todo:
                    continue
                cap = cv2.VideoCapture(str(Path(a.videos) / c["video_id"]))
                fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
                step = max(1, int(round(fps / a.fps)))
                scores = {k: [] for k in todo}
                i, t0 = 0, time.time()
                while True:
                    ok = cap.grab()
                    if not ok:
                        break
                    if i % step == 0:
                        ok, fr = cap.retrieve()
                        if ok:
                            for k in todo:
                                dets, n = detect(fr, variants[k], people_model, gun, dev, weapon)
                                scores[k].append([round(i / fps, 3), round(max((d["conf"] for d in dets), default=0.0), 4), n])
                    i += 1
                cap.release()
                for k in todo:
                    fh.write(json.dumps({"video_id": c["video_id"], "category": c["category"], "role": c["firearm_role"],
                                         "variant": k, "fps": a.fps, "scores": scores[k]}) + "\n")
                fh.flush()
                print(c["video_id"], round(time.time() - t0), "s", flush=True)
        print("videos done", flush=True)


if __name__ == "__main__":
    main()
