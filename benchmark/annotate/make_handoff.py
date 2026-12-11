"""Build a self-contained annotation handoff for one category (roadmap Phase 2): the clips, the marking page with the
clip list built in, and instructions. Give the same package to TWO people who work independently; their files are
compared with benchmark/annotate/agreement.py before the labels are used.

  --task item      UCF-Crime dev Shoplifting + Stealing   (moment of taking or concealing)
  --task fight     UCF-Crime dev Fighting + Assault       (physical fighting or assault)
  --task firearm   UCF-Crime dev Shooting                 (a firearm visible in someone's hand)
  --videos DIR     instead of the UCF-Crime dev clips: every video in DIR (e.g. approved force footage)

Output: ~/Downloads/annotation_handoff_<task>/ and a .zip of it. Locked test clips are never included.
The annotator sends back one CSV; put it in benchmark/dev/annotations/.

backend/.venv/bin/python -I benchmark/annotate/make_handoff.py --task fight
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
from pathlib import Path

import cv2

HERE = Path(__file__).resolve().parent
DATA = Path(os.path.expanduser("~/Downloads/police-model-research/data"))
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".m4v"}

TASKS = {
    "item": {
        "categories": ["Shoplifting", "Stealing"],
        "storage": "item-marking-v2",                       # unchanged, so earlier progress in a browser is kept
        "title": "Mark when someone takes or hides an item",
        "start": "The moment someone's hand reaches for an item they then take or hide (not when they arrive),",
        "end": "Press it again when the item is out of sight or they walk off with it.",
        "notcount": "Ordinary browsing, standing at a shelf, or picking something up and putting it back does not count.",
        "yes": "Someone takes or hides an item",
        "counts": "reaching for and taking an item; putting it in a bag, pocket or under clothing; walking off with it",
        "precision": ("Mark the **moment of taking**, usually a few seconds, not the whole time the person is in the "
                      "shop. If someone browses for a minute and then pockets an item, mark only the pocketing."),
    },
    "fight": {
        "categories": ["Fighting", "Assault"],
        "storage": "fight-marking-v1",
        "title": "Mark when people are fighting",
        "start": "The moment physical violence starts (a punch, kick, shove, grab, or someone being hit),",
        "end": "Press it again when the physical contact stops (people separated, or the victim no longer being hit).",
        "notcount": "Arguing without contact, pointing, play-fighting that is clearly friendly, or sport does not count.",
        "yes": "People are fighting or someone is assaulted",
        "counts": "punching, kicking, shoving, grabbing or pulling someone, hitting with an object, a group attacking someone",
        "precision": "Mark the time when physical contact is happening. Separate bouts more than ~5 s apart are separate marks.",
    },
    "firearm": {
        "categories": ["Shooting"],
        "storage": "firearm-marking-v1",
        "title": "Mark when a gun is visible in someone's hand",
        "start": "The moment you can see a gun (pistol, rifle or shotgun) in a person's hand,",
        "end": "Press it again when the gun is no longer visible (put away, out of view, or the person has left).",
        "notcount": "Phones, tools, bags, dark objects you cannot identify as a gun, or only hearing/inferring a shot does not count.",
        "yes": "A gun is visible in someone's hand",
        "counts": "a pistol, rifle or shotgun you can see in a person's hand, including while it is being raised or fired",
        "precision": "Only mark what you can actually see. If you think it is a gun but cannot tell, choose **Can't tell**.",
    },
}

README = """# {title}

Thank you for helping. It is {n} short CCTV clips and takes about {hours} (the clips add up to {minutes:.0f} minutes).
You can stop and continue later.

## How to do it

1. Unzip this folder. Open **annotate.html** in Chrome or Edge (double-click it). Keep it next to the `videos` folder.
2. Type your name and press **Start**.
3. Watch each clip. {start} press the big button (or the Space bar). {end}
   If it happens more than once, mark each time.
4. Under the video, pick one answer: **{yes}**, **Nothing like that happens**, or **Can't tell**.
   That moves you to the next clip.
5. After the last clip press **Save my answers** and send back the file it saves
   (`annotations_{task}_<your name>.csv`, in your Downloads folder).

## What counts

- Counts: {counts}.
- Does not count: {notcount_lc}
- {precision}
- Being about a second early or late is fine. Use **Back 5 s** or **Replay clip** to look again, and **remove** to
  delete a wrong mark.

## Please

- Judge only from what you see in the video, and do it on your own. Don't compare answers with anyone else doing
  this until you have both sent your files: we compare the answers to see how much people agree.
- {licence}
- Nothing is uploaded: the page works offline and your answers stay on your computer until you send the file.
"""
UCF_NOTE = ("The clips are research footage from the public UCF-Crime dataset (real CCTV, low quality, no sound). "
            "Use them only for this, don't share them, and delete the folder once you have sent your file.")
CUSTOM_NOTE = ("These clips are police evidence or approved footage. Handle them as instructed by the investigation "
               "team, don't copy or share them, and delete the folder once you have sent your file.")


def probe(path: Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    fps, fr, w, h = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(3), cap.get(4)
    cap.release()
    return {"duration_s": round(fr / fps, 1) if fps else 0.0, "resolution": f"{int(w)}x{int(h)}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=sorted(TASKS), default="item")
    ap.add_argument("--videos", help="mark every video in this folder instead of the UCF-Crime development clips")
    ap.add_argument("--out", help="output folder (default ~/Downloads/annotation_handoff_<task>)")
    a = ap.parse_args()
    t = TASKS[a.task]
    out = Path(os.path.expanduser(a.out or f"~/Downloads/annotation_handoff_{a.task}"))
    test = {r["video_id"] for r in csv.DictReader(open(HERE.parent / "splits.csv")) if r["split"] == "test"}
    if a.videos:
        src_dir = Path(a.videos)
        items = [(p.name, "custom") for p in sorted(src_dir.iterdir()) if p.suffix.lower() in VIDEO_EXT]
    else:
        src_dir = DATA / "ucf_dev"
        sel = json.load(open(DATA / "ucf_dev_selection.json"))
        items = [(n, c) for c in t["categories"] for n in sel[c]]
    missing = [n for n, _ in items if not (src_dir / n).exists()]
    if missing:
        sys.exit(f"{len(missing)} clips missing, e.g. {missing[:3]}")
    assert not test & {n for n, _ in items}, "a locked test clip would be included"
    if out.exists():
        shutil.rmtree(out)
    (out / "videos").mkdir(parents=True)
    rows = []
    for n, cat in sorted(items):
        shutil.copy2(src_dir / n, out / "videos" / n)
        rows.append({"video_id": n, "category": cat, **probe(src_dir / n)})
    with open(out / "clips.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    task_js = {k: t[k] for k in ("storage", "title", "start", "end", "notcount", "yes")} | {"key": a.task}
    page = ((HERE / "simple.html").read_text().replace("/*CLIPS*/[]", json.dumps(rows))   # nothing to pick by hand
            .replace("/*TASK*/{}", json.dumps(task_js)))
    (out / "annotate.html").write_text(page)
    minutes = sum(r["duration_s"] for r in rows) / 60
    hours = max(0.5, round(minutes * 1.25 / 60 * 2) / 2)                     # watching plus re-watching, to 1/2 h
    (out / "README.md").write_text(README.format(
        title=t["title"], n=len(rows), minutes=minutes, hours=f"{hours:g} hour{'s' if hours != 1 else ''}",
        start=t["start"][0].upper() + t["start"][1:].rstrip(","), end=t["end"], yes=t["yes"], counts=t["counts"],
        notcount_lc=(t["notcount"][0].lower() + t["notcount"][1:]).replace(" does not count.", "."),
        precision=t["precision"], task=a.task,
        licence=CUSTOM_NOTE if a.videos else UCF_NOTE).replace(" press the big", ": press the big"))
    zp = shutil.make_archive(str(out), "zip", out.parent, out.name)
    print(len(rows), "clips;", round(minutes, 1), "min of video;", out, ";", zp, round(os.path.getsize(zp) / 1e6), "MB")


if __name__ == "__main__":
    main()
