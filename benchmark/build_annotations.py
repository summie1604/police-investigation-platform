"""Build benchmark/annotations.csv from the OFFICIAL UCF-Crime test temporal annotations (Sultani et al., 2018,
`Temporal_Anomaly_Annotation_for_Testing_Videos.txt`). Labels come only from that file, never from a model.

The file gives, per test video, its class and up to two anomalous intervals as FRAME numbers (-1 = none). They are
converted to seconds with each video's own frame rate, read from the file header.

Which capability each clip is a positive or negative for was fixed here BEFORE any result was looked at (docs/24 §5):
  fight    positive: Fighting, Assault          negative: Normal, Shoplifting, Stealing, Burglary
           (Abuse, Arrest, Robbery, Shooting are 'ambiguous' for fight: physical contact may or may not occur)
  firearm  positive: Shooting                   negative: Normal, Shoplifting, Stealing, Burglary
           (Robbery, Arrest, Assault, Abuse, Fighting 'ambiguous': a gun may or may not be visible)
  item     positive: Shoplifting, Stealing      negative: Normal
           (Burglary, Robbery 'secondary-positive', reported separately; violent classes 'not-applicable')

annotator_status is 'published-dataset' for every row; it becomes 'manually-verified:<name>' only through the review
sheet (benchmark/review_sheet).
"""
from __future__ import annotations

import csv
import os
import sys
from pathlib import Path

import cv2

DATA = Path(os.path.expanduser("~/Downloads/police-model-research/data"))
OUT = Path(__file__).resolve().parent / "annotations.csv"
ROLE = {
    "fight": ({"Fighting", "Assault"}, {"Normal", "Shoplifting", "Stealing", "Burglary"}),
    "firearm": ({"Shooting"}, {"Normal", "Shoplifting", "Stealing", "Burglary"}),
    "item": ({"Shoplifting", "Stealing"}, {"Normal"}),
}
SECONDARY = {"item": {"Burglary", "Robbery"}}


def role(task: str, cat: str) -> str:
    pos, neg = ROLE[task]
    if cat in pos:
        return "positive"
    if cat in neg:
        return "negative"
    if cat in SECONDARY.get(task, set()):
        return "secondary-positive"
    return "ambiguous" if task != "item" else "not-applicable"


def main():
    rows = {l.split()[0]: l.split() for l in open(DATA / "ucf_temporal.txt") if l.split()}
    out = []
    for f in sorted((DATA / "ucf").glob("*.mp4")):
        r = rows.get(f.name)
        if not r:
            sys.exit(f"{f.name} has no official annotation")
        cat = r[1]
        cap = cv2.VideoCapture(str(f))
        fps, n, w, h = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(3), cap.get(4)
        cap.release()
        iv = [(int(r[i]), int(r[i + 1])) for i in (2, 4) if int(r[i]) >= 0]
        out.append({
            "video_id": f.name, "source": "UCF-Crime test set", "category": cat,
            "event_present": "yes" if iv else "no",
            "interval1_start_s": round(iv[0][0] / fps, 2) if iv else "", "interval1_end_s": round(iv[0][1] / fps, 2) if iv else "",
            "interval2_start_s": round(iv[1][0] / fps, 2) if len(iv) > 1 else "",
            "interval2_end_s": round(iv[1][1] / fps, 2) if len(iv) > 1 else "",
            "label_frames": ";".join(f"{a}-{b}" for a, b in iv), "fps": round(fps, 3), "duration_s": round(n / fps, 2),
            "resolution": f"{int(w)}x{int(h)}",
            "fight_role": role("fight", cat), "firearm_role": role("firearm", cat), "item_role": role("item", cat),
            "annotator_status": "published-dataset", "sha256": "",
        })
    import hashlib
    for o in out:
        h = hashlib.sha256()
        with open(DATA / "ucf" / o["video_id"], "rb") as fh:
            for b in iter(lambda: fh.read(1 << 22), b""):
                h.update(b)
        o["sha256"] = h.hexdigest()
    with open(OUT, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    from collections import Counter
    print(len(out), "clips;", dict(Counter(o["category"] for o in out)),
          "; total", round(sum(o["duration_s"] for o in out) / 60, 1), "min")


if __name__ == "__main__":
    main()
