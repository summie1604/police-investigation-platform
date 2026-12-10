"""Build a self-contained annotation handoff for a second person (docs/25 §5.2): the 26 item-handling development clips
(UCF-Crime training split: 10 Shoplifting + 16 Stealing), the annotation page, a clip list and instructions.

Output: ~/Downloads/annotation_handoff_item_handling/ and a .zip of it. Nothing from the locked test set is included.
The annotator sends back one CSV (exported by the page); put it in benchmark/dev/annotations/ and run
benchmark/dev/item_candidates.py --annotations <that csv>.

backend/.venv/bin/python -I benchmark/annotate/make_handoff.py
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import sys
from pathlib import Path

import cv2

HERE = Path(__file__).resolve().parent
DATA = Path(os.path.expanduser("~/Downloads/police-model-research/data"))
OUT = Path(os.path.expanduser("~/Downloads/annotation_handoff_item_handling"))

README = """# Marking when someone takes or hides an item

Thank you for helping. It is 26 short CCTV clips and takes about 2 hours (the clips add up to 98 minutes). You can stop and continue later.

## How to do it

1. Unzip this folder. Open **annotate.html** in Chrome or Edge (double-click it). Keep it next to the `videos` folder.
2. Type your name and press **Start**.
3. Watch each clip. When someone starts taking or hiding an item that is not theirs, press the big button
   (or the Space bar). Press it again when the item is out of sight or they walk away with it.
   If it happens more than once, mark each time.
4. Under the video, pick one answer: **Someone takes or hides an item**, **Nothing like that happens**, or
   **Can't tell**. That moves you to the next clip.
5. After the last clip press **Save my answers** and send back the file it saves
   (`dev_annotations_<your name>.csv`, in your Downloads folder).

## What counts

- Counts: reaching for and taking an item, putting it in a bag, pocket or under clothing, walking off with it.
- Does not count: ordinary browsing, or picking something up and putting it back.
- Being about a second early or late is fine. Use **Back 5 s** or **Replay clip** to look again, and **remove** to
  delete a wrong mark.

## Please

- Judge only from what you see in the video, and do it on your own: don't compare answers with anyone else doing
  this until you have both sent your files. We compare the answers to see how much people agree.
- The clips are research footage from the public UCF-Crime dataset (real store and street CCTV, low quality, no sound).
  Use them only for this, don't share them, and delete the folder once you have sent your file.
- Nothing is uploaded: the page works offline and your answers stay on your computer until you send the file.
"""


def main():
    sel = json.load(open(DATA / "ucf_dev_selection.json"))
    names = sel["Shoplifting"] + sel["Stealing"]
    missing = [n for n in names if not (DATA / "ucf_dev" / n).exists()]
    if missing:
        sys.exit(f"{len(missing)} clips still downloading, e.g. {missing[:3]}; run again when the download has finished")
    test = {r["video_id"] for r in csv.DictReader(open(HERE.parent / "splits.csv")) if r["split"] == "test"}
    assert not test & set(names), "a locked test clip would be included"
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "videos").mkdir(parents=True)
    rows = []
    for n in sorted(names):
        src = DATA / "ucf_dev" / n
        shutil.copy2(src, OUT / "videos" / n)
        cap = cv2.VideoCapture(str(src))
        fps, fr, w, h = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(3), cap.get(4)
        cap.release()
        cat = "Shoplifting" if n in sel["Shoplifting"] else "Stealing"
        rows.append({"video_id": n, "category": cat, "duration_s": round(fr / fps, 1), "resolution": f"{int(w)}x{int(h)}"})
    with open(OUT / "clips.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    page = (HERE / "simple.html").read_text().replace("/*CLIPS*/[]", json.dumps(rows))   # clip list built in: nothing to pick
    (OUT / "annotate.html").write_text(page)
    (OUT / "README.md").write_text(README)
    zp = shutil.make_archive(str(OUT), "zip", OUT.parent, OUT.name)
    print(len(rows), "clips;", round(sum(r["duration_s"] for r in rows) / 60, 1), "min of video;", OUT, ";", zp,
          round(os.path.getsize(zp) / 1e6), "MB")


if __name__ == "__main__":
    main()
