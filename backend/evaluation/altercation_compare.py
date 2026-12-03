"""Fight-detection evaluation on LABELLED footage (docs/19 §8, framework in docs/07).

Systems scored on the same videos and the same ground truth:
  1. x3d_m       — the platform's fight detector: X3D-M, original pipeline, isolated interpreter, original alert
                   grouping (windows >= 0.7, merged within 20 s). Fixed; nothing here tunes it.
  2. rule_based  — the pairwise "altercation" heuristic, as a BASELINE only (never a substitute for X3D-M).
MoViNet was removed from the platform (docs/19) and is no longer evaluated.

Reports per system and per camera: TP/FP/FN, precision, recall, F1 (Wilson 95% CIs), false positives per camera-hour,
detection latency (prediction start − labelled start, matched events), processing throughput, and for X3D-M the
window-score distributions inside vs outside labelled fights plus window-level ROC AUC.

Anti-leakage rules (same as run_eval):
  - `--split test` requires `--frozen <config.json>` whose hash equals this run's config; each test run is appended
    to test_ledger.jsonl.
  - Videos marked `"exploratory": true` in the manifest, or whose hash is in DEV_ONLY_SHA256, are REFUSED in test.
  - Recall is only computed for videos with `events_complete: true`.

    python -m evaluation.altercation_compare --manifest /secure/eval/manifest.json --split dev --out results/
"""

from __future__ import annotations

import argparse
import getpass
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from evaluation.metrics import Breakdown, Counts, match_events, temporal_iou
from evaluation.run_eval import config_hash, git_commit, load_manifest, sha256

# Footage that has been inspected in detail during development. It can never be part of a test split.
DEV_ONLY_SHA256 = {
    "5d1dfd050cfc5427c1a7040c0d560bc014601c339802c188e0dbdf0301c41579":
        "Pune street-fight video (docs/14, docs/15): exploratory/development footage only",
}
SYSTEMS = ("x3d_m", "rule_based")


# ---------------------------------------------------------------- pure scoring helpers (unit-tested)
def union_intervals(*groups: list[tuple[float, float]]) -> list[tuple[float, float]]:
    iv = sorted(x for g in groups for x in g)
    out: list[list[float]] = []
    for s, e in iv:
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def latencies(gt: list[tuple[float, float]], pred: list[tuple[float, float]], tolerance_s: float = 2.0,
              min_tiou: float = 0.1) -> list[float]:
    """For each labelled event, start of the EARLIEST prediction that matches it (same rule as match_events) minus
    the labelled start. Negative = the prediction started before the labelled start."""
    out = []
    for g in gt:
        hits = [p[0] for p in pred if temporal_iou(p, g) >= min_tiou or abs(p[0] - g[0]) <= tolerance_s]
        if hits:
            out.append(round(min(hits) - g[0], 3))
    return out


def label_windows(windows: list[tuple[float, float, float]], gt: list[tuple[float, float]],
                  pos_overlap: float = 0.5) -> tuple[list[float], list[float]]:
    """Split window scores into (inside, outside). Inside: ≥ pos_overlap of the window lies in a labelled
    altercation. Outside: no overlap at all. Partial overlaps are excluded (ambiguous)."""
    inside, outside = [], []
    for s, e, score in windows:
        cov = sum(max(0.0, min(e, ge) - max(s, gs)) for gs, ge in gt) / max(1e-9, e - s)
        if cov >= pos_overlap:
            inside.append(score)
        elif cov == 0:
            outside.append(score)
    return inside, outside


def roc_auc(pos: list[float], neg: list[float]) -> float | None:
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return round(wins / (len(pos) * len(neg)), 4)


def histogram(xs: list[float], bins: int = 10) -> list[int]:
    h = [0] * bins
    for x in xs:
        h[min(bins - 1, int(x * bins))] += 1
    return h


def summarise_latency(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "median_s": round(statistics.median(xs), 3), "min_s": min(xs), "max_s": max(xs)}


def run_x3d(video: Path) -> list[tuple[float, float, float]]:
    """Score with X3D-M in its ISOLATED interpreter, exactly as the platform worker does."""
    import subprocess
    from app.services import experimental_x3d as x
    r = subprocess.run(x._command(Path(video)), capture_output=True, text=True)
    msgs = [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]
    if r.returncode != 0 or not msgs or msgs[-1].get("type") != "done":
        sys.exit(f"X3D-M failed on {video}: {msgs[-1] if msgs else r.stderr[-300:]}")
    return [(m["start"], m["end"], m["p_violent"]) for m in msgs if m["type"] == "window"]


# ---------------------------------------------------------------- runner
def current_config(args) -> dict:
    from ai_engine.events.altercation import AltercationConfig
    from app.services import experimental_x3d as x
    from dataclasses import asdict
    return {
        "x3d_m": {"weights_sha256": x.EXPECTED_SHA256, "config": x.CONFIG,
                  "pipeline": "original hotel-demo (32 frames / 4 s, stride 2 s, centre crop)"},
        "rule_baseline": {"detector_weights_sha256": sha256(Path(args.weights)), "detector_confidence": args.conf,
                          "sample_fps": args.sample_fps, "altercation_rule": asdict(AltercationConfig())},
        "match": {"tolerance_s": 2.0, "min_tiou": 0.1},
    }


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--frozen", type=Path)
    ap.add_argument("--weights", default="models/yolov8m.pt", help="YOLO weights for the rule-based baseline")
    ap.add_argument("--conf", type=float, default=0.40)
    ap.add_argument("--sample-fps", type=float, default=5.0)
    ap.add_argument("--out", type=Path, default=Path("results"))
    args = ap.parse_args(argv)

    cfg = current_config(args)
    chash = config_hash(cfg)
    if args.split == "test":
        if not args.frozen:
            sys.exit("--split test requires --frozen <config>; choose every setting on the dev split")
        frozen = json.loads(args.frozen.read_text())
        if config_hash(frozen) != chash:
            diff = sorted(k for k in set(frozen) | set(cfg) if frozen.get(k) != cfg.get(k))
            sys.exit(f"configuration differs from the frozen config in: {diff}. Refusing to run on test.")
    videos = load_manifest(args.manifest, args.split)
    if args.split == "test":
        for v in videos:
            if v.get("exploratory") or v.get("video_sha256") in DEV_ONLY_SHA256:
                sys.exit(f"{v['video']} is development/exploratory footage "
                         f"({DEV_ONLY_SHA256.get(v.get('video_sha256'), 'marked exploratory')}); refusing to use it as test data")

    from ai_engine.analyzer import AnalysisParams, VideoAnalyzer
    from ai_engine.detector import YOLODetector
    from app.services.experimental_x3d import original_episodes
    analyzer = VideoAnalyzer(YOLODetector(args.weights, args.conf), None)

    bd, hours, lat = Breakdown(), {}, {s: [] for s in SYSTEMS}
    perf = {s: {"video_s": 0.0, "wall_s": 0.0, "units": 0} for s in SYSTEMS}
    inside_all, outside_all, per_video = [], [], []
    for v in videos:
        ann = json.loads(v["_annotation_path"].read_text())
        if not ann.get("events_complete"):
            print(f"skip {v['video']}: events_complete is not true (recall would be meaningless)")
            continue
        gt = [(e["start"], e["end"]) for e in ann.get("events", []) if e["type"] in ("altercation", "fight")]
        dur = ann.get("duration_s") or 0
        hours[v["camera"]] = hours.get(v["camera"], 0) + dur / 3600

        t0 = time.monotonic()
        xw = run_x3d(v["_video_path"])
        perf["x3d_m"]["wall_s"] += time.monotonic() - t0
        perf["x3d_m"]["units"] += len(xw)
        perf["x3d_m"]["video_s"] += dur
        x3d = [(e["start"], e["end"]) for e in original_episodes(xw)]

        t0 = time.monotonic()
        res = analyzer.analyze(str(v["_video_path"]), AnalysisParams(sample_fps=args.sample_fps, events=("altercation",)))
        perf["rule_based"]["wall_s"] += time.monotonic() - t0
        perf["rule_based"]["units"] += res.stats["frames_analysed"]
        perf["rule_based"]["video_s"] += dur
        rule = [(e.start_t, e.end_t) for e in res.events if e.event_type == "altercation"]

        for name, pred in (("x3d_m", x3d), ("rule_based", rule)):
            bd.add(name, "fight", v["camera"], match_events(gt, pred))
            lat[name] += latencies(gt, pred)
        ins, outs = label_windows(xw, gt)
        inside_all += ins
        outside_all += outs
        per_video.append({"video": v["video"], "camera": v["camera"], "labelled": len(gt), "x3d_episodes": len(x3d),
                          "rule_based": len(rule), "x3d_window_auc": roc_auc(ins, outs)})

    rows = bd.report()
    for r in rows:
        h = sum(hours.values()) if r["camera"] == "*" else hours.get(r["camera"], 0)
        r["false_positives_per_hour"] = round(r["fp"] / h, 2) if h else None
    tp = lambda s, unit: ({unit: round(perf[s]["units"] / perf[s]["wall_s"], 2), "x_realtime": round(perf[s]["video_s"] / perf[s]["wall_s"], 2)}  # noqa: E731
                          if perf[s]["wall_s"] else None)
    report = {
        "split": args.split, "created_at": datetime.now(timezone.utc).isoformat(), "git_commit": git_commit(),
        "config_hash": chash, "config": cfg, "manifest_sha256": sha256(args.manifest),
        "note": "x3d_m is the platform's fight detector; rule_based is a baseline only",
        "systems": rows, "latency": {s: summarise_latency(x) for s, x in lat.items()},
        "throughput": {"x3d_m": tp("x3d_m", "windows_per_s"), "rule_based": tp("rule_based", "analysed_frames_per_s")},
        "x3d_scores": {"window_auc": roc_auc(inside_all, outside_all), "inside_hist10": histogram(inside_all),
                       "outside_hist10": histogram(outside_all), "n_inside": len(inside_all), "n_outside": len(outside_all)},
        "per_video": per_video,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"fight_{args.split}_{report['created_at'][:19].replace(':', '')}.json"
    out.write_text(json.dumps(report, indent=2))
    if args.split == "test":
        with open(args.out / "test_ledger.jsonl", "a") as f:
            f.write(json.dumps({"at": report["created_at"], "user": getpass.getuser(), "tool": "altercation_compare",
                                "config_hash": chash, "git_commit": report["git_commit"], "result_file": out.name}) + "\n")
    print(f"wrote {out}")
    for r in rows:
        if r["camera"] == "*" and r["label"] == "*":
            print(f"{r['task']:11s} P={r['precision']} R={r['recall']} F1={r['f1']} TP={r['tp']} FP={r['fp']} FN={r['fn']} "
                  f"FP/h={r['false_positives_per_hour']}")


if __name__ == "__main__":
    main()


__all__ = ["main", "union_intervals", "latencies", "label_windows", "roc_auc", "histogram", "Counts"]
