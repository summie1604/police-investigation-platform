"""Measured condition tags per clip (no model involved): mean brightness (luma, 0-255, 20 evenly spaced frames),
share of near-greyscale frames (night/IR proxy), resolution, duration, and labelled event length.
Written to benchmark/results/conditions.csv. Buckets are fixed here before scoring:
  lighting   dark < 70 <= normal < 140 <= bright        (mean luma)
  greyscale  yes if mean saturation < 20 (IR / monochrome cameras)
  event      short < 10 s <= medium < 60 s <= long    (first labelled interval)
"""
import csv
import os
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
VIDEOS = Path(os.path.expanduser("~/Downloads/police-model-research/data/ucf"))


def main():
    ann = list(csv.DictReader(open(HERE / "annotations.csv")))
    out = []
    for a in ann:
        cap = cv2.VideoCapture(str(VIDEOS / a["video_id"]))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        lum, sat = [], []
        for k in range(20):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int((k + 0.5) * n / 20))
            ok, f = cap.read()
            if ok:
                lum.append(float(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).mean()))
                sat.append(float(cv2.cvtColor(f, cv2.COLOR_BGR2HSV)[..., 1].mean()))
        cap.release()
        L, S = float(np.mean(lum)), float(np.mean(sat))
        ev = (float(a["interval1_end_s"]) - float(a["interval1_start_s"])) if a["interval1_start_s"] else None
        out.append({"video_id": a["video_id"], "mean_luma": round(L, 1), "mean_saturation": round(S, 1),
                    "lighting": "dark" if L < 70 else ("normal" if L < 140 else "bright"),
                    "greyscale": "yes" if S < 20 else "no", "resolution": a["resolution"], "duration_s": a["duration_s"],
                    "event_len_s": round(ev, 1) if ev is not None else "",
                    "event_length": "" if ev is None else ("short" if ev < 10 else ("medium" if ev < 60 else "long"))})
    with open(HERE / "results" / "conditions.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    from collections import Counter
    print(Counter(o["lighting"] for o in out), Counter(o["greyscale"] for o in out), Counter(o["resolution"] for o in out))


if __name__ == "__main__":
    main()
