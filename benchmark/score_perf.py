"""Performance-only scoring of a set of run records (no database needed): FPS per stage, latency, CPU and RAM.
Uses the same function as the main benchmark (score.perf). Clip duration and fps come from annotations.csv.

backend/.venv/bin/python benchmark/score_perf.py --runs benchmark/results_cpu/runs --out benchmark/results_cpu/perf.json
"""
import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "backend" / "evaluation"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    from score import perf
    ann = {r["video_id"]: r for r in csv.DictReader(open(HERE / "annotations.csv"))}
    clips = []
    for f in sorted(Path(a.runs).glob("*.json")):
        run = json.load(open(f))
        if run.get("wait") != "idle":
            print("skipping (did not finish):", run["video_id"])
            continue
        an = ann[run["video_id"]]
        clips.append({"vid": run["video_id"], "ann": an, "run": run,
                      "out": {"duration_s": float(an["duration_s"]), "fps": float(an["fps"])}})
    res = perf(clips, Path(a.runs))
    json.dump(res, open(a.out, "w"), indent=1)
    print({k: res[k] for k in ("clips", "footage_hours", "processing_hours", "overall_realtime_factor")})
    for k in ("fps_analysis", "fps_x3d", "fps_firearm", "fps_end_to_end", "cpu_mean_percent", "cpu_peak_percent", "rss_peak_mb"):
        print(k, res[k])


if __name__ == "__main__":
    main()
