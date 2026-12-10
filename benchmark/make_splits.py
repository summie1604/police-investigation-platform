"""Split manifest (docs/25 §5.3). Writes:
  benchmark/splits.csv          every clip with its SHA-256 and split: test (the locked 112-clip benchmark) or dev
  benchmark/dev/dev_clips.csv   the development set: clip-level class labels from UCF-Crime (training split videos have
                                no published time labels; intervals are added only by manual annotation)
Dev roles use the SAME role rules as the locked test (build_annotations.ROLE), fixed before any dev result is seen.
Any tuning script must call assert_dev(video_id) - it refuses clips whose SHA-256 is in the test split.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
from pathlib import Path

import cv2

HERE = Path(__file__).resolve().parent
DATA = Path(os.path.expanduser("~/Downloads/police-model-research/data"))
sys.path.insert(0, str(HERE))
from build_annotations import role  # noqa: E402


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def assert_dev(video_id: str) -> None:
    test = {r["video_id"] for r in csv.DictReader(open(HERE / "splits.csv")) if r["split"] == "test"}
    test_sha = {r["sha256"] for r in csv.DictReader(open(HERE / "splits.csv")) if r["split"] == "test"}
    if video_id in test:
        raise SystemExit(f"refusing: {video_id} is in the LOCKED test split")
    p = DATA / "ucf_dev" / video_id
    if p.exists() and sha(p) in test_sha:
        raise SystemExit(f"refusing: {video_id} has the same content as a test clip")


def main():
    sel = json.load(open(DATA / "ucf_dev_selection.json"))
    cat_of = {n: c for c, ns in sel.items() for n in ns}
    rows, dev = [], []
    for a in csv.DictReader(open(HERE / "annotations.csv")):
        rows.append({"video_id": a["video_id"], "split": "test", "source": "UCF-Crime test", "category": a["category"], "sha256": a["sha256"]})
    test_sha = {r["sha256"] for r in rows}
    for n in sorted(cat_of):
        p = DATA / "ucf_dev" / n
        if not p.exists():
            continue
        h = sha(p)
        if h in test_sha:
            raise SystemExit(f"{n} duplicates a test clip")
        cat = cat_of[n]
        src = "UCF-Crime test (Normal, not in the locked benchmark)" if cat == "Normal" else "UCF-Crime train"
        rows.append({"video_id": n, "split": "dev", "source": src, "category": cat, "sha256": h})
        cap = cv2.VideoCapture(str(p))
        fps, fr, w, hh = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(3), cap.get(4)
        cap.release()
        dev.append({"video_id": n, "source": src, "category": cat, "event_present": "no" if cat == "Normal" else "yes (clip label)",
                    "interval1_start_s": "", "interval1_end_s": "", "interval2_start_s": "", "interval2_end_s": "",
                    "label_frames": "", "fps": round(fps, 3), "duration_s": round(fr / fps, 2), "resolution": f"{int(w)}x{int(hh)}",
                    "fight_role": role("fight", cat), "firearm_role": role("firearm", cat), "item_role": role("item", cat),
                    "annotator_status": "clip-label-only", "sha256": h})
    with open(HERE / "splits.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (HERE / "dev").mkdir(exist_ok=True)
    with open(HERE / "dev" / "dev_clips.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(dev[0]))
        w.writeheader()
        w.writerows(dev)
    from collections import Counter
    print("test", sum(r["split"] == "test" for r in rows), "dev", len(dev), dict(Counter(d["category"] for d in dev)),
          "dev minutes", round(sum(d["duration_s"] for d in dev) / 60, 1))


if __name__ == "__main__":
    main()
