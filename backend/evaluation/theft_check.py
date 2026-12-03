"""Offline check for the experimental item-handling (theft) detector (docs/20, phase 3). RESEARCH ONLY.

Runs the platform's own analysis (YOLOv8 + ByteTrack, as for uploaded evidence) on UCF-Crime TEST clips, then the
detector's rules exactly as the platform job does, and compares episodes with the published temporal annotations.
UCF-Crime has no clear licence: research use only; the clips are never added to the platform. The rules were fixed
before this check and are not changed by it.

python -I evaluation/theft_check.py --videos <dir> --annotations <Temporal_Anomaly_Annotation_for_Testing_Videos.txt> \
    --names Shoplifting001_x264.mp4 ... --out results.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--videos", required=True)
    ap.add_argument("--annotations", required=True)
    ap.add_argument("--names", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    import cv2

    from ai_engine.analyzer import AnalysisParams, VideoAnalyzer
    from app.services.detectors import theft
    from worker.handlers import models
    ann = {}
    for line in open(a.annotations):
        p = line.split()
        if p:
            ann[p[0]] = (p[1], [(int(p[i]), int(p[i + 1])) for i in (2, 4) if int(p[i]) >= 0])
    detector, embedder = models()
    out = json.load(open(a.out)) if os.path.exists(a.out) else {}
    for name in a.names:
        if name in out:
            continue
        path = os.path.join(a.videos, name)
        cap = cv2.VideoCapture(path)
        fps, n = cap.get(cv2.CAP_PROP_FPS) or 30.0, cap.get(cv2.CAP_PROP_FRAME_COUNT)
        cap.release()
        dur = n / fps
        t0 = time.time()
        res = VideoAnalyzer(detector, embedder).analyze(path, AnalysisParams(events=()), lambda *x: None, lambda: False)
        t1 = time.time()
        people = {k: {"number": k, "obs": [(o.t, *o.bbox) for o in tr.observations]}
                  for k, tr in res.tracks.items() if tr.class_name == "person"}
        eps, stats = theft.find_episodes(people, path, dur)
        cls, iv = ann[name]
        events = [(s / fps, e / fps) for s, e in iv]
        out[name] = {"class": cls, "duration_s": dur, "events_s": events, "stats": stats,
                     "analysis_s": round(t1 - t0, 1), "rules_s": round(time.time() - t1, 1),
                     "episodes": [{"start": e["start"], "end": e["end"], "score": e["score"]} for e in eps]}
        hit = [any(e["start"] < b and e["end"] > s for e in eps) for s, b in events]
        print(f"{name}: {dur:.0f}s, {len(eps)} episodes, events found {sum(hit)}/{len(events)}", flush=True)
        json.dump(out, open(a.out, "w"), indent=1)
    pos = {k: v for k, v in out.items() if v["class"] != "Normal"}
    neg = {k: v for k, v in out.items() if v["class"] == "Normal"}
    ev = [(any(e["start"] < b and e["end"] > s for e in v["episodes"])) for v in pos.values() for s, b in v["events_s"]]
    outside = sum(1 for v in pos.values() for e in v["episodes"] if not any(e["start"] < b and e["end"] > s for s, b in v["events_s"]))
    hours_pos, hours_neg = sum(v["duration_s"] for v in pos.values()) / 3600, sum(v["duration_s"] for v in neg.values()) / 3600
    summary = {"shoplifting_clips": len(pos), "annotated_events": len(ev), "events_found": sum(ev),
               "episodes_on_normal_clips": sum(len(v["episodes"]) for v in neg.values()),
               "normal_hours": round(hours_neg, 2),
               "episodes_per_hour_normal": round(sum(len(v["episodes"]) for v in neg.values()) / hours_neg, 1) if hours_neg else None,
               "episodes_outside_events_in_shoplifting_clips": outside,
               "episodes_per_hour_outside_events": round(outside / hours_pos, 1) if hours_pos else None}
    print("SUMMARY", json.dumps(summary))


if __name__ == "__main__":
    main()
