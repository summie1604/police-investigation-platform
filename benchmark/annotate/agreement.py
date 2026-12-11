"""Inter-annotator agreement (roadmap Phase 2). Labels are used for evaluation only when two people agree well enough.

For every pair of annotation files (same task, exported by the marking page):
  clip level      Cohen's kappa on "is the behaviour visible?" (clips both answered yes or no; "unsure" is reported)
  interval level  matching as in the benchmark (temporal IoU >= 0.1 or start within 2 s): agreement F1, and for
                  matched pairs the median temporal IoU and start / end differences
  per annotator   interval lengths (median, share over 60 s), which catches "whole stay" marking instead of the moment

Acceptance (fixed in the roadmap): kappa >= 0.6 and interval F1 >= 0.7. Clips where the two disagree are listed for
adjudication by a third person.

backend/.venv/bin/python -I benchmark/annotate/agreement.py a.csv b.csv [--out agreement.json]
"""
from __future__ import annotations

import argparse
import csv
import itertools
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend" / "evaluation"))
from metrics import match_events, temporal_iou  # noqa: E402

KAPPA_MIN, F1_MIN = 0.6, 0.7


def load(path: str) -> tuple[str, dict]:
    clips, who = {}, None
    for r in csv.DictReader(open(path, newline="")):
        who = who or r["annotator"]
        c = clips.setdefault(r["video_id"], {"present": r["present"], "intervals": []})
        if r["interval_start_s"]:
            c["intervals"].append((float(r["interval_start_s"]), float(r["interval_end_s"])))
    return who or Path(path).stem, clips


def kappa(a: list[str], b: list[str]) -> float | None:
    n = len(a)
    if not n:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(k) / n) * (b.count(k) / n) for k in ("yes", "no"))
    return None if pe == 1 else round((po - pe) / (1 - pe), 4)


def med(xs):
    return round(st.median(xs), 3) if xs else None


def pair(na: str, a: dict, nb: str, b: dict) -> dict:
    common = sorted(set(a) & set(b))
    both = [v for v in common if a[v]["present"] in ("yes", "no") and b[v]["present"] in ("yes", "no")]
    k = kappa([a[v]["present"] for v in both], [b[v]["present"] for v in both])
    tp = fp = fn = 0
    tious, ds, de, disagree = [], [], [], []
    for v in common:
        ia, ib = sorted(a[v]["intervals"]), sorted(b[v]["intervals"])
        c = match_events(ia, ib)
        tp, fp, fn = tp + c.tp, fp + c.fp, fn + c.fn
        for x in ib:                                            # best partner for each of B's intervals
            best = max(ia, key=lambda y: temporal_iou(x, y), default=None)
            if best and (temporal_iou(x, best) >= 0.1 or abs(x[0] - best[0]) <= 2.0):
                tious.append(temporal_iou(x, best))
                ds.append(abs(x[0] - best[0]))
                de.append(abs(x[1] - best[1]))
        if a[v]["present"] != b[v]["present"] or c.fp or c.fn:
            disagree.append({"video_id": v, na: {"present": a[v]["present"], "intervals": ia},
                             nb: {"present": b[v]["present"], "intervals": ib}})
    f1 = round(2 * tp / (2 * tp + fp + fn), 4) if tp + fp + fn else None
    return {"annotators": [na, nb], "clips_in_common": len(common), "clips_both_answered": len(both),
            "unsure": {na: sum(a[v]["present"] == "unsure" for v in common), nb: sum(b[v]["present"] == "unsure" for v in common)},
            "kappa": k, "interval_matched": tp, "only_" + na: fn, "only_" + nb: fp, "interval_f1": f1,
            "median_tiou_matched": med(tious), "median_start_diff_s": med(ds), "median_end_diff_s": med(de),
            "accepted": bool(k is not None and k >= KAPPA_MIN and f1 is not None and f1 >= F1_MIN),
            "for_adjudication": disagree}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    if len(a.files) < 2:
        sys.exit("agreement needs at least two annotators' files")
    data = [load(f) for f in a.files]
    per = {}
    for who, clips in data:
        lens = [e - s for c in clips.values() for s, e in c["intervals"]]
        per[who] = {"clips": len(clips), "intervals": len(lens), "median_interval_s": med(lens),
                    "share_over_60s": round(sum(x > 60 for x in lens) / len(lens), 3) if lens else None}
    pairs = [pair(na, ca, nb, cb) for (na, ca), (nb, cb) in itertools.combinations(data, 2)]
    res = {"thresholds": {"kappa_min": KAPPA_MIN, "interval_f1_min": F1_MIN}, "annotators": per, "pairs": pairs}
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)
    for who, p in per.items():
        print(f"{who}: {p['intervals']} intervals, median {p['median_interval_s']} s, {p['share_over_60s']} over 60 s")
    for p in pairs:
        print(f"{p['annotators'][0]} vs {p['annotators'][1]}: kappa {p['kappa']}, interval F1 {p['interval_f1']}, "
              f"median tIoU {p['median_tiou_matched']}, {len(p['for_adjudication'])} clip(s) to adjudicate -> "
              f"{'ACCEPTED' if p['accepted'] else 'NOT ACCEPTED'}")


if __name__ == "__main__":
    main()
