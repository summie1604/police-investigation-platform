"""Phase 1 harness (docs/25 §3.1): compare the pre-registered fight corroboration candidates on the DEVELOPMENT set only.

Reads the X3D-M windows and person tracks stored by the pipeline in pip_devset (run records in benchmark/dev/runs),
groups windows with the platform's own incident rule, and scores every candidate at clip level:
  recall  = fight clips (Fighting, Assault) with >= 1 incident that passes
  FPR     = negative clips (Normal, Burglary, Shoplifting, Stealing) with >= 1 incident that passes
Decision rule (fixed in docs/25 before running): lowest FPR among candidates whose recall is NOT lower than the
baseline's; ties -> the simplest (fewest parts). Refuses to read any clip in the locked test split.

PIP_DATABASE_URL=.../pip_devset backend/.venv/bin/python benchmark/dev/fight_candidates.py
"""
from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "backend"))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "backend" / "evaluation"))

from make_splits import assert_dev  # noqa: E402
from metrics import wilson  # noqa: E402


def main():
    if not os.environ.get("PIP_DATABASE_URL", "").endswith("/pip_devset"):
        sys.exit("refusing: development harness runs only against pip_devset")
    from sqlalchemy import select, text

    from app.db import session_scope
    from app.models import X3dPrediction
    from app.services import experimental_x3d as x3d
    from app.services import fight, fight_corroboration as fc
    clips = {r["video_id"]: r for r in csv.DictReader(open(HERE / "dev_clips.csv"))}
    thr = x3d.CONFIG["review_threshold"]
    per_clip = []
    with session_scope() as db:
        for f in sorted((HERE / "runs").glob("*.json")):
            run = json.load(open(f))
            vid = run["video_id"]
            assert_dev(vid)
            role = clips[vid]["fight_role"]
            if role not in ("positive", "negative"):
                continue
            xr = fight.latest_run(db, run["recording_id"])
            if xr is None:
                continue
            preds = db.execute(select(X3dPrediction).where(X3dPrediction.run_id == xr.id)).scalars().all()
            wins = [(p.window_start, p.window_end, p.violent_score) for p in preds]
            obs = db.execute(text("SELECT o.media_t, o.x1, o.y1, o.x2, o.y2 FROM track_observations o JOIN tracks k ON k.id = o.track_id "
                                  "WHERE o.recording_id = :r AND k.class_name = 'person'"), {"r": run["recording_id"]}).all()
            people = fc.people_by_time(obs)
            incs = [{"start": e["start"], "end": e["end"], "peak": e["peak"],
                     "f": fc.features(e["start"], e["end"], wins, people, thr)} for e in x3d.episodes(preds)]
            per_clip.append({"video_id": vid, "category": clips[vid]["category"], "role": role, "incidents": incs})
    rules = {"F0_baseline": fc.V1, **fc.CANDIDATES}
    results = {}
    for name, rule in rules.items():
        tp = sum(any(fc.passes(i["f"], rule) for i in c["incidents"]) for c in per_clip if c["role"] == "positive")
        fp = sum(any(fc.passes(i["f"], rule) for i in c["incidents"]) for c in per_clip if c["role"] == "negative")
        npos = sum(c["role"] == "positive" for c in per_clip)
        nneg = sum(c["role"] == "negative" for c in per_clip)
        kept = sum(fc.passes(i["f"], rule) for c in per_clip for i in c["incidents"])
        results[name] = {"rule": rule, "tp": tp, "fn": npos - tp, "fp": fp, "tn": nneg - fp,
                         "recall": round(tp / npos, 4) if npos else None, "recall_ci": wilson(tp, npos),
                         "fpr": round(fp / nneg, 4) if nneg else None, "fpr_ci": wilson(fp, nneg),
                         "precision": round(tp / (tp + fp), 4) if tp + fp else None, "incidents_kept": kept}
    base = results["F0_baseline"]
    ok = {k: v for k, v in results.items() if k != "F0_baseline" and v["recall"] is not None and v["recall"] >= base["recall"]}
    parts = lambda k: len(rules[k].get("parts", [k]))  # noqa: E731
    chosen = min(ok, key=lambda k: (ok[k]["fpr"], parts(k), k)) if ok else None
    out = {"n_positive": sum(c["role"] == "positive" for c in per_clip), "n_negative": sum(c["role"] == "negative" for c in per_clip),
           "threshold": thr, "decision_rule": "lowest FPR with recall >= baseline recall; ties -> fewest parts",
           "chosen": chosen, "results": results, "per_clip": per_clip}
    (HERE / "results").mkdir(exist_ok=True)
    json.dump(out, open(HERE / "results" / "fight_candidates.json", "w"), indent=1)
    for k, v in results.items():
        print(f"{k:28s} recall {v['tp']}/{v['tp'] + v['fn']} = {v['recall']}  FPR {v['fp']}/{v['fp'] + v['tn']} = {v['fpr']}  precision {v['precision']}")
    print("CHOSEN:", chosen)


if __name__ == "__main__":
    main()
