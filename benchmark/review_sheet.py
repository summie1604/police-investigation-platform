"""Build the manual ground-truth review sheet (docs/24 §3). For each clip: the published label and, for labelled events,
stills 2 s before, at the middle of and 2 s after each labelled interval (or 3 evenly spaced stills for a clip with no
event). The reviewer watches the clip, then fills review.csv:

  verdict   agree | disagree | unsure          (is the published label right?)
  note      free text (what was wrong / what is visible)
  reviewer  your name

apply_review() later copies agreed rows into annotations.csv as annotator_status = manually-verified:<reviewer>;
disagreed rows are reported, never silently relabelled. Stills are for orientation only: judge from the video.
"""
from __future__ import annotations

import csv
import html
import os
import sys
from pathlib import Path

import cv2

HERE = Path(__file__).resolve().parent
OUT = HERE / "review_sheet"
VIDEOS = Path(os.path.expanduser("~/Downloads/police-model-research/data/ucf"))


def still(path, t, dst):
    cap = cv2.VideoCapture(str(path))
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0, t) * 1000)
    ok, f = cap.read()
    cap.release()
    if ok:
        cv2.imwrite(str(dst), f, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return ok


def build():
    (OUT / "stills").mkdir(parents=True, exist_ok=True)
    ann = list(csv.DictReader(open(HERE / "annotations.csv")))
    old = {}
    if (OUT / "review.csv").exists():
        old = {r["video_id"]: r for r in csv.DictReader(open(OUT / "review.csv"))}
    cards, rows = [], []
    for a in ann:
        v = VIDEOS / a["video_id"]
        iv = [(float(a[f"interval{k}_start_s"]), float(a[f"interval{k}_end_s"])) for k in (1, 2) if a[f"interval{k}_start_s"]]
        d = float(a["duration_s"])
        times = []
        if iv:
            s0, e0 = iv[0]
            times = [(s0 - 2, "2 s before"), ((s0 + e0) / 2, "middle"), (e0 + 2, "2 s after")]
            times += [((s1 + e1) / 2, "middle of 2nd interval") for s1, e1 in iv[1:]]
        if not iv:
            times = [(d * f, f"{int(f * 100)}% through") for f in (0.2, 0.5, 0.8)]
        imgs = []
        for i, (t, lab) in enumerate(times):
            name = f"{a['video_id'][:-4]}_{i}.jpg"
            if still(v, t, OUT / "stills" / name):
                imgs.append((name, lab, t))
        label = (f"{a['category']}: event at " + ", ".join(f"{s:.1f}–{e:.1f} s" for s, e in iv)) if iv else f"{a['category']}: no event (normal)"
        cards.append(f"<section><h2>{html.escape(a['video_id'])}</h2><p><b>Published label:</b> {html.escape(label)} · "
                     f"clip {d:.0f} s · {a['resolution']} · file <code>{html.escape(str(v))}</code></p><div class=row>"
                     + "".join(f"<figure><img src='stills/{n}' loading=lazy><figcaption>{l} ({t:.1f} s)</figcaption></figure>" for n, l, t in imgs)
                     + "</div></section>")
        o = old.get(a["video_id"], {})
        rows.append({"video_id": a["video_id"], "category": a["category"], "published_label": label,
                     "verdict": o.get("verdict", ""), "note": o.get("note", ""), "reviewer": o.get("reviewer", "")})
    (OUT / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Ground-truth review sheet</title><style>body{font:14px system-ui;"
        "margin:24px;max-width:1100px}section{border-top:1px solid #ccc;padding:12px 0}.row{display:flex;gap:8px;flex-wrap:wrap}"
        "img{width:320px;height:auto;border:1px solid #999}figure{margin:0}figcaption{font-size:12px;color:#555}</style>"
        "<h1>Ground-truth review sheet</h1><p>Watch each clip (path shown) and record in <code>review.csv</code>: "
        "verdict = agree / disagree / unsure with the published label, a note, and your name. Stills only help you find "
        "the moment; judge from the video.</p>" + "".join(cards))
    with open(OUT / "review.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(len(rows), "clips in", OUT)


def apply_review():
    rev = {r["video_id"]: r for r in csv.DictReader(open(OUT / "review.csv"))}
    ann = list(csv.DictReader(open(HERE / "annotations.csv")))
    n = Counter()
    for a in ann:
        r = rev.get(a["video_id"])
        if r and r["verdict"].strip().lower() == "agree" and r["reviewer"].strip():
            a["annotator_status"] = f"manually-verified:{r['reviewer'].strip()}"
            n["verified"] += 1
        elif r and r["verdict"].strip():
            a["annotator_status"] = f"reviewer-{r['verdict'].strip().lower()}:{r['reviewer'].strip()}"
            n[r["verdict"].strip().lower()] += 1
    with open(HERE / "annotations.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(ann[0]))
        w.writeheader()
        w.writerows(ann)
    print(dict(n))


from collections import Counter  # noqa: E402

if __name__ == "__main__":
    apply_review() if "--apply" in sys.argv else build()
