"""Phase 3 harness (docs/25 §3.3): item-handling variants on the DEVELOPMENT set only (tracks from pip_devset).

  I0  v1 (CONFIG)            I1  + localise the moment inside the stay      I2  dwell 4 s instead of 8 s
  I3  + rejoin broken tracks (gap <= 1.5 s)                                 I5  all three (= CONFIG_V2)
Clip level uses UCF-Crime clip labels (Shoplifting, Stealing positive; Normal negative; Burglary reported separately).
Temporal metrics need MANUAL time labels (benchmark/annotate -> --annotations CSV); without them no temporal claim is made.
Decision rule (docs/25, fixed before running): highest dev EVENT recall whose dev CLIP precision is at least
v1's minus 0.05; ties -> fewest changes. With no temporal labels the harness reports clip level and chooses nothing.

PIP_DATABASE_URL=.../pip_devset backend/.venv/bin/python benchmark/dev/item_candidates.py --videos <ucf_dev> [--annotations a.csv]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "backend"))
sys.path.insert(0, str(HERE.parent.parent / "backend" / "evaluation"))
sys.path.insert(0, str(HERE.parent))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--videos", required=True)
    ap.add_argument("--annotations", help="manual time labels exported by benchmark/annotate")
    a = ap.parse_args()
    if not os.environ.get("PIP_DATABASE_URL", "").endswith("/pip_devset"):
        sys.exit("refusing: development harness runs only against pip_devset")
    from app.db import session_scope
    from app.models import Recording
    from app.services.detectors import theft
    from make_splits import assert_dev
    from metrics import match_events, temporal_iou, wilson
    C = theft.CONFIG
    variants = {"I0": C, "I1": {**C, "localise": True, "slice_s": 2.0}, "I2": {**C, "dwell_min_s": 4.0},
                "I3": {**C, "relink_gap_s": 1.5},
                "I5": {**C, "localise": True, "slice_s": 2.0, "dwell_min_s": 4.0, "relink_gap_s": 1.5}}
    changes = {"I0": 0, "I1": 1, "I2": 1, "I3": 1, "I5": 3}
    clips = {r["video_id"]: r for r in csv.DictReader(open(HERE / "dev_clips.csv"))}
    labels = defaultdict(list)
    if a.annotations:
        for r in csv.DictReader(open(a.annotations)):
            if r["present"] == "yes" and r["interval_start_s"]:
                labels[r["video_id"]].append((float(r["interval_start_s"]), float(r["interval_end_s"])))
    out = {k: [] for k in variants}
    with session_scope() as db:
        for f in sorted((HERE / "runs").glob("*.json")):
            run = json.load(open(f))
            vid = run["video_id"]
            role = clips.get(vid, {}).get("item_role")
            if role not in ("positive", "negative", "secondary-positive"):
                continue
            assert_dev(vid)
            rec = db.get(Recording, run["recording_id"])
            people = theft.load_people(db, rec)
            dur = rec.duration_s or 0.0
            for k, cfg in variants.items():
                eps, _ = theft.find_episodes(people, str(Path(a.videos) / vid), dur, cfg=cfg) if people else ([], {})
                out[k].append({"video_id": vid, "role": role, "episodes": [(e["start"], e["end"]) for e in eps]})
    res = {}
    for k, rows in out.items():
        pos = [r for r in rows if r["role"] == "positive"]
        neg = [r for r in rows if r["role"] == "negative"]
        tp, fp = sum(bool(r["episodes"]) for r in pos), sum(bool(r["episodes"]) for r in neg)
        d = {"clip_tp": tp, "clip_fn": len(pos) - tp, "clip_fp": fp, "clip_tn": len(neg) - fp,
             "clip_recall": round(tp / len(pos), 4) if pos else None, "clip_recall_ci": wilson(tp, len(pos)),
             "clip_precision": round(tp / (tp + fp), 4) if tp + fp else None, "clip_precision_ci": wilson(tp, tp + fp),
             "clip_fpr": round(fp / len(neg), 4) if neg else None,
             "secondary_clips_flagged": sum(bool(r["episodes"]) for r in rows if r["role"] == "secondary-positive"),
             "median_episode_s": sorted(e[1] - e[0] for r in rows for e in r["episodes"])[len([1 for r in rows for e in r["episodes"]]) // 2] if any(r["episodes"] for r in rows) else None}
        lab = [r for r in pos if r["video_id"] in labels]
        if lab:
            ev = [match_events(labels[r["video_id"]], r["episodes"]) for r in lab]
            etp, efp, efn = sum(e.tp for e in ev), sum(e.fp for e in ev), sum(e.fn for e in ev)
            ious = [max((temporal_iou(e, g) for e in r["episodes"]), default=0.0) for r in lab for g in labels[r["video_id"]]]
            d.update({"labelled_clips": len(lab), "event_tp": etp, "event_fn": efn, "event_fp": efp,
                      "event_recall": round(etp / (etp + efn), 4) if etp + efn else None, "event_recall_ci": wilson(etp, etp + efn),
                      "median_best_tiou": sorted(ious)[len(ious) // 2] if ious else None})
        res[k] = d
    chosen = None
    if all("event_recall" in v for v in res.values()):
        floor = (res["I0"]["clip_precision"] or 0) - 0.05
        ok = {k: v for k, v in res.items() if (v["clip_precision"] or 0) >= floor}
        chosen = max(ok, key=lambda k: (ok[k]["event_recall"] or 0, -changes[k]))
    json.dump({"variants": {k: {kk: vv for kk, vv in v.items() if kk != "series"} for k, v in variants.items()},
               "results": res, "chosen": chosen, "temporal_labels": bool(labels), "per_clip": out},
              open(HERE / "results" / "item_candidates.json", "w"), indent=1, default=str)
    for k, v in res.items():
        print(k, json.dumps({kk: vv for kk, vv in v.items() if not kk.endswith("_ci")}))
    print("CHOSEN:", chosen if chosen else "none (needs manual time labels on the dev positives)")


if __name__ == "__main__":
    main()
