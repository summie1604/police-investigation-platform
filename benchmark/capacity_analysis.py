"""Detection-and-tracking throughput with and without batching on a fixed clip set (roadmap Phase 3, capacity).

Runs the platform's own VideoAnalyzer (5 fps sampling, yolov8s) over every clip in a list, once with one frame per
detector call and once with B frames, and reports frames per second, real-time factor and the implied number of
cameras one process can analyse continuously at 5 fps. It also checks the two runs found the same tracks.

backend/.venv/bin/python benchmark/capacity_analysis.py --list benchmark/cpu_subset.txt --videos <ucf> --device cpu
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", required=True)
    ap.add_argument("--videos", required=True)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--out", default=str(ROOT / "benchmark" / "results_v2" / "capacity_analysis.json"))
    a = ap.parse_args()
    from ai_engine.analyzer import AnalysisParams, VideoAnalyzer
    from ai_engine.detector import YOLODetector
    det = YOLODetector(str(ROOT / "backend" / "models" / "yolov8s.pt"), device=a.device)
    clips = [l.strip() for l in open(a.list) if l.strip()]
    rows, totals = [], {1: [0, 0.0, 0.0], a.batch: [0, 0.0, 0.0]}      # frames, seconds, footage seconds
    for c in clips:
        path = str(Path(a.videos) / c)
        row = {"clip": c}
        sigs = {}
        for b in (1, a.batch):
            t0 = time.perf_counter()
            r = VideoAnalyzer(det, None).analyze(path, AnalysisParams(detect_batch=b, events=()))
            el = time.perf_counter() - t0
            n = r.stats["frames_analysed"]
            dur = n / 5.0
            totals[b][0] += n
            totals[b][1] += el
            totals[b][2] += dur
            row[f"fps_b{b}"] = round(n / el, 1)
            sigs[b] = sorted((k, len(v.observations)) for k, v in r.tracks.items())
        row["same_tracks"] = sigs[1] == sigs[a.batch]
        rows.append(row)
        print(json.dumps(row), flush=True)
    summary = {}
    for b, (n, el, dur) in totals.items():
        fps = n / el
        summary[f"batch{b}"] = {"frames": n, "seconds": round(el, 1), "frames_per_second": round(fps, 1),
                                "realtime_factor_at_5fps": round(dur / el, 2),
                                "cameras_per_process_at_5fps": round(fps / 5.0, 1)}
    out = {"device": det.device, "model": "yolov8s.pt", "clips": len(clips), "stage": "detection and tracking only",
           "summary": summary, "same_tracks_all_clips": all(r["same_tracks"] for r in rows), "per_clip": rows}
    json.dump(out, open(a.out, "w"), indent=1)
    print(json.dumps({k: out[k] for k in ("device", "summary", "same_tracks_all_clips")}))


if __name__ == "__main__":
    main()
