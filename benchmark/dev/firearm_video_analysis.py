"""Clip-level analysis of benchmark/dev/results/firearm_video_scores.jsonl (dev only).

An alert = at least `hits` frames scoring >= 0.40 within 4 s (votes counted per clip, not per track: an approximation),
shown if the best score in that 4 s window reaches the display threshold. 2 fps = every other 4 fps sample.
Selection (from the docs/25 acceptance criteria; no firearm-specific rule was pre-registered): among variants with
dev negative-clip FPR <= 0.17 at the display threshold, the highest positive-clip recall; ties -> cheapest
(2 fps before 4 fps, 3 hits before 2, G0 before G4/G5).
backend/.venv/bin/python -I benchmark/dev/firearm_video_analysis.py
"""
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
FRAME, WIN = 0.40, 4.0
DISPLAYS = [0.40, 0.50, 0.60, 0.66, 0.70, 0.77]


def best_alert(scores, hits):
    """Highest window-max among 4 s windows holding >= hits frames scoring >= FRAME; 0 if none."""
    h = [(t, s) for t, s, _ in scores if s >= FRAME]
    best = 0.0
    for i, (t0, _) in enumerate(h):
        w = [s for t, s in h[i:] if t - t0 <= WIN]
        if len(w) >= hits:
            best = max(best, max(w))
    return best


rows = [json.loads(l) for l in open(HERE / "results" / "firearm_video_scores.jsonl")]
res, per = {}, defaultdict(dict)
for var in ("G0", "G4", "G5"):
    for fps in (2, 4):
        for hits in (2, 3):
            key = f"{var}_{fps}fps_{hits}hits"
            clips = [r for r in rows if r["variant"] == var]
            for r in clips:
                sc = r["scores"] if fps == 4 else r["scores"][::2]
                per[key][r["video_id"]] = (r["role"], round(best_alert(sc, hits), 4))
            pos = [v for v in per[key].values() if v[0] == "positive"]
            neg = [v for v in per[key].values() if v[0] == "negative"]
            res[key] = {"n_pos": len(pos), "n_neg": len(neg), **{
                f"d{d}": {"recall": sum(s >= d for _, s in pos), "fp": sum(s >= d for _, s in neg),
                          "fpr": round(sum(s >= d for _, s in neg) / len(neg), 4)} for d in DISPLAYS}}
cost = lambda k: (int(k.split("_")[1][0]), -int(k.split("_")[2][0]), k.split("_")[0] != "G0")  # noqa: E731
choice = {}
for d in DISPLAYS:
    ok = [k for k in res if res[k][f"d{d}"]["fpr"] <= 0.17]
    choice[d] = max(ok, key=lambda k: (res[k][f"d{d}"]["recall"], tuple(-x for x in cost(k)))) if ok else None
json.dump({"frame": FRAME, "window_s": WIN, "results": res, "choice_by_display": choice, "per_clip": per},
          open(HERE / "results" / "firearm_video_analysis.json", "w"), indent=1)
print(f"{'variant':20}", "  ".join(f"d{d}: rec/fp" for d in DISPLAYS))
for k, v in res.items():
    print(f"{k:20}", "  ".join(f"{v[f'd{d}']['recall']:>2}/{v['n_pos']} {v[f'd{d}']['fp']:>2}/{v['n_neg']}" for d in DISPLAYS))
print("choice by display threshold:", choice)
