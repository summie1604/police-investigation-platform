"""Score the benchmark (docs/24). Reads ONLY: benchmark/annotations.csv (published labels), the per-clip run records
written by run_pipeline.py, and the model outputs stored in the isolated pip_bench database. Writes
benchmark/results/scores.json. Nothing here changes a threshold; every operating point is the platform's own.

Levels, scored separately:
  model     every output the model/rule produced and stored, before any display rule
            (fight: X3D-M windows >= 0.7 grouped by the platform's own episode rule; firearm: every stored episode, i.e.
            frame score >= 0.40 with >= 3 hits in 4 s; item handling: every stored episode; altercation: rule events)
  pipeline  what the Investigation results page lists for the clip (investigation_overview.overview -> timeline,
            minus investigator-rejected items, which is exactly the frontend's rule)
Matching (evaluation/metrics.py): a prediction matches an unmatched labelled interval if temporal IoU >= 0.1 or the
starts are within 2 s; a second prediction on the same interval is a false positive.
"""
from __future__ import annotations

import csv
import json
import os
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))
sys.path.insert(0, str(HERE.parent / "backend" / "evaluation"))

from metrics import match_events, temporal_iou, wilson  # noqa: E402

TASKS = {"fight": "fight_role", "firearm": "firearm_role", "item": "item_role", "altercation": "fight_role"}
PIPE_SOURCE = {"fight": "fight", "firearm": "weapon", "item": "theft", "altercation": "altercation"}


def gt_intervals(row) -> list[tuple[float, float]]:
    out = []
    for k in (1, 2):
        s, e = row[f"interval{k}_start_s"], row[f"interval{k}_end_s"]
        if s != "":
            out.append((float(s), float(e)))
    return out


def rate(n, d):
    return round(n / d, 4) if d else None


def binary(tp, fp, fn, tn) -> dict:
    p, n = tp + fn, fp + tn
    prec, rec = rate(tp, tp + fp), rate(tp, p)
    f1 = round(2 * prec * rec / (prec + rec), 4) if prec and rec else (0.0 if prec == 0 or rec == 0 else None)
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "n_pos": p, "n_neg": n,
            "accuracy": rate(tp + tn, p + n), "accuracy_ci": wilson(tp + tn, p + n),
            "precision": prec, "precision_ci": wilson(tp, tp + fp),
            "recall": rec, "recall_ci": wilson(tp, p), "f1": f1,
            "fpr": rate(fp, n), "fpr_ci": wilson(fp, n), "fnr": rate(fn, p), "fnr_ci": wilson(fn, p),
            "balanced_accuracy": round((rate(tp, p) + rate(tn, n)) / 2, 4) if p and n else None}


def extract(db, rec_id: str) -> dict:
    from sqlalchemy import select, text

    from app.models import DetectorDetection, Event, Recording, Verification, X3dPrediction
    from app.services import investigation_overview as io
    rec = db.get(Recording, rec_id)
    from app.services import fight
    run = fight.latest_run(db, rec.id)                       # the platform's own choice of run (status completed)
    wins = []
    if run:
        wins = [(p.window_start, p.window_end, p.violent_score) for p in db.execute(
            select(X3dPrediction).where(X3dPrediction.run_id == run.id).order_by(X3dPrediction.window_index)).scalars()]
    # model level = every window >= 0.7 grouped by the platform's own incident rule (fight.incidents), no display rule
    fight_eps = [(i["start"], i["end"], i["peak"]) for i in fight.incidents(db, run)] if run else []
    dets = db.execute(select(DetectorDetection).where(DetectorDetection.recording_id == rec.id)).scalars().all()
    evs = db.execute(select(Event).where(Event.recording_id == rec.id)).scalars().all()
    ver = {str(v.detection_id): v.outcome for v in db.execute(select(Verification).where(Verification.recording_id == rec.id)).scalars()}
    ov = io.overview(db, rec)
    listed = [i for i in ov["timeline"] if i["state"] != "rejected"]
    persons = db.execute(text("SELECT count(*) FROM tracks WHERE recording_id = :r AND class_name = 'person'"), {"r": rec.id}).scalar()
    return {
        "duration_s": rec.duration_s, "fps": rec.fps, "persons": persons,
        "x3d_windows": wins, "x3d_run": {"windows": run.windows_scored, "inference_s": run.inference_seconds,
                                         "wall_s": run.wall_seconds} if run else None,
        "model": {"fight": fight_eps,
                  "firearm": [(d.media_start, d.media_end, d.score, str(d.id)) for d in dets if d.detector == "weapon"],
                  "item": [(d.media_start, d.media_end, d.score, str(d.id)) for d in dets if d.detector == "theft"],
                  "altercation": [(e.media_start, e.media_end, e.confidence) for e in evs if e.event_type == "altercation"]},
        "rule_events": Counter(e.event_type for e in evs),
        "verification": ver,
        "pipeline": {k: [(i["start"], i["end"], i.get("score"), i["id"]) for i in listed if i["source"] == src]
                     for k, src in PIPE_SOURCE.items()},
        "item_cues": {str(d.id): [c.get("evidence_status") for c in (d.cues or [])] for d in dets if d.detector == "theft"},
        "capabilities": {r["key"]: r["status"] for r in ov["capabilities"]},
        "listed_total": len(listed),
    }


def score_task(task: str, clips: list[dict], level: str) -> dict:
    role = TASKS[task]
    tp = fp = fn = tn = 0
    ev = Counter()
    matched, missed, false_alarms, timing = [], [], [], []
    neg_hours = sum(c["duration_s"] for c in clips if c["ann"][role] == "negative") / 3600
    for c in clips:
        r = c["ann"][role]
        if r not in ("positive", "negative"):
            continue
        preds = [(p[0], p[1]) for p in c["out"][level][task]]
        gt = gt_intervals(c["ann"]) if r == "positive" else []
        hit = bool(preds)
        if r == "positive":
            tp += hit
            fn += not hit
        else:
            fp += hit
            tn += not hit
        m = match_events(gt, preds)
        ev["tp"] += m.tp
        ev["fp"] += m.fp
        ev["fn"] += m.fn
        used = set()
        for g in gt:
            best = None
            for j, p in enumerate(sorted(preds)):
                if j in used:
                    continue
                if temporal_iou(p, g) >= 0.1 or abs(p[0] - g[0]) <= 2.0:
                    best = j
                    break
            if best is None:
                missed.append({"video_id": c["vid"], "gt": g})
            else:
                used.add(best)
                p = sorted(preds)[best]
                matched.append({"video_id": c["vid"], "gt": g, "pred": p})
                timing.append({"start_err": round(p[0] - g[0], 2), "end_err": round(p[1] - g[1], 2),
                               "tiou": round(temporal_iou(p, g), 3)})
        for j, p in enumerate(sorted(preds)):
            if j not in used:
                false_alarms.append({"video_id": c["vid"], "pred": p, "clip_role": r})
    clip = binary(tp, fp, fn, tn)
    evp, evr = rate(ev["tp"], ev["tp"] + ev["fp"]), rate(ev["tp"], ev["tp"] + ev["fn"])
    event = {"tp": ev["tp"], "fp": ev["fp"], "fn": ev["fn"], "precision": evp, "precision_ci": wilson(ev["tp"], ev["tp"] + ev["fp"]),
             "recall": evr, "recall_ci": wilson(ev["tp"], ev["tp"] + ev["fn"]),
             "f1": round(2 * evp * evr / (evp + evr), 4) if evp and evr else (0.0 if evp == 0 or evr == 0 else None),
             "false_alarms_on_negative_clips": sum(1 for f in false_alarms if f["clip_role"] == "negative"),
             "false_alarms_per_hour_negative_footage": round(sum(1 for f in false_alarms if f["clip_role"] == "negative") / neg_hours, 2) if neg_hours else None,
             "negative_footage_hours": round(neg_hours, 3)}
    tm = {}
    if timing:
        for k in ("start_err", "end_err", "tiou"):
            v = [t[k] for t in timing]
            tm[k] = {"median": st.median(v), "mean": round(st.mean(v), 3), "abs_median": st.median([abs(x) for x in v]) if k != "tiou" else None}
    return {"clip_level": clip, "event_level": event, "timestamp": tm, "matched": matched, "missed": missed,
            "false_alarms": false_alarms}


def secondary(task: str, clips: list[dict], level: str, role_value: str) -> dict:
    role = TASKS[task]
    out = []
    for c in clips:
        if c["ann"][role] == role_value:
            preds = [(p[0], p[1]) for p in c["out"][level][task]]
            m = match_events(gt_intervals(c["ann"]), preds)
            out.append({"video_id": c["vid"], "category": c["ann"]["category"], "predictions": len(preds), "matched": m.tp, "gt": m.tp + m.fn})
    return {"clips": len(out), "clips_with_any_prediction": sum(o["predictions"] > 0 for o in out),
            "gt_events": sum(o["gt"] for o in out), "events_matched": sum(o["matched"] for o in out), "rows": out}


def funnel(task: str, clips: list[dict]) -> dict:
    """For every labelled positive interval: the last pipeline stage it reached."""
    role = TASKS[task]
    stages = Counter()
    rows = []
    for c in clips:
        if c["ann"][role] != "positive":
            continue
        for g in gt_intervals(c["ann"]):
            ov = lambda ps: [p for p in ps if temporal_iou((p[0], p[1]), g) >= 0.1 or abs(p[0] - g[0]) <= 2.0]  # noqa: E731
            # "queued" is the status right after upload once the investigation was started; "invalid" = rejected file
            s = {"ingested": bool(c["run"]["recording_id"]) and c["run"]["processing_status"] in ("ready", "queued"),
                 "analysis_ok": c["out"]["capabilities"].get("people") in ("found", "none"),
                 "detector_ran": c["out"]["capabilities"].get({"fight": "fight", "firearm": "weapon", "item": "theft",
                                                               "altercation": "altercation"}.get(task, "")) in ("found", "none")
                                 or task == "altercation",
                 "person_tracked": (c["out"]["persons"] or 0) > 0}
            if task == "fight":
                s["model_signal_any"] = any(w[2] >= 0.5 and temporal_iou((w[0], w[1]), g) > 0 for w in c["out"]["x3d_windows"])
            s["model_output"] = bool(ov(c["out"]["model"][task]))
            s["listed_in_results"] = bool(ov(c["out"]["pipeline"][task]))
            last = "listed_in_results"
            for k in s:
                if not s[k]:
                    last = "lost_before:" + k
                    break
            stages[last] += 1
            rows.append({"video_id": c["vid"], "gt": g, **s, "outcome": last})
    return {"counts": dict(stages), "rows": rows}


def perf(clips: list[dict], runs_dir: Path | None = None) -> dict:
    per_clip = []
    for c in clips:
        r, d = c["run"], c["out"]["duration_s"] or 0
        jobs = defaultdict(float)
        lat = {}
        for j in r["jobs"]:
            if j["started_at"] and j["finished_at"]:
                jobs[j["job_type"]] += j["finished_at"] - j["started_at"]
                lat[j["job_type"]] = max(lat.get(j["job_type"], 0), j["finished_at"] - r["t_upload"])
        res = defaultdict(lambda: {"cpu": [], "rss": []})
        with open((runs_dir or HERE / "results" / "runs") / f"{c['vid']}.resources.csv") as fh:
            for row in csv.DictReader(fh):
                res[row["process"]]["cpu"].append(float(row["cpu_percent"]))
                res[row["process"]]["rss"].append(float(row["rss_mb"]))
        total_cpu = [sum(x) for x in zip(*[v["cpu"] for k, v in res.items() if k != "ollama"])] if res else []
        total_rss = [sum(x) for x in zip(*[v["rss"] for k, v in res.items() if k != "ollama"])] if res else []
        frames = d * (c["out"]["fps"] or 0)
        per_clip.append({
            "video_id": c["vid"], "duration_s": d, "fps": c["out"]["fps"], "resolution": c["ann"]["resolution"],
            "ingest_s": r["ingest_s"], "wall_s": r["wall_s"],
            "stage_s": {k: round(v, 2) for k, v in jobs.items()},
            "latency_s": {k: round(v, 2) for k, v in lat.items()},
            "realtime_factor_total": round(d / r["wall_s"], 3) if r["wall_s"] else None,
            "fps_analysis": round(frames / jobs["analyse_recording"], 1) if jobs.get("analyse_recording") else None,
            "fps_x3d": round(frames / jobs["x3d_analyse"], 1) if jobs.get("x3d_analyse") else None,
            "fps_firearm": round(frames / jobs["weapon_analyse"], 1) if jobs.get("weapon_analyse") else None,
            "fps_end_to_end": round(frames / r["wall_s"], 1) if r["wall_s"] else None,
            "cpu_mean_percent": round(st.mean(total_cpu), 1) if total_cpu else None,
            "cpu_peak_percent": round(max(total_cpu), 1) if total_cpu else None,
            "rss_peak_mb": round(max(total_rss), 1) if total_rss else None,
            "per_process": {k: {"cpu_mean": round(st.mean(v["cpu"]), 1), "cpu_peak": round(max(v["cpu"]), 1),
                                "rss_peak_mb": round(max(v["rss"]), 1)} for k, v in res.items() if v["cpu"]},
        })
    def agg(key):
        v = [p[key] for p in per_clip if p.get(key) is not None]
        return {"median": st.median(v), "min": min(v), "max": max(v), "n": len(v)} if v else None
    tot_d, tot_w = sum(p["duration_s"] for p in per_clip), sum(p["wall_s"] for p in per_clip)
    return {"clips": len(per_clip), "footage_hours": round(tot_d / 3600, 3), "processing_hours": round(tot_w / 3600, 3),
            "overall_realtime_factor": round(tot_d / tot_w, 3) if tot_w else None,
            **{k: agg(k) for k in ("ingest_s", "fps_analysis", "fps_x3d", "fps_firearm", "fps_end_to_end",
                                   "cpu_mean_percent", "cpu_peak_percent", "rss_peak_mb", "realtime_factor_total")},
            "per_clip": per_clip}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(HERE / "results"),
                    help="results folder holding runs/ (default: the locked baseline; v2 uses benchmark/results_v2)")
    RES = Path(ap.parse_args().results)
    from app.db import session_scope
    if not os.environ.get("PIP_DATABASE_URL", "").endswith("/pip_bench"):
        sys.exit("refusing: point PIP_DATABASE_URL at pip_bench")
    ann = {r["video_id"]: r for r in csv.DictReader(open(HERE / "annotations.csv"))}
    clips = []
    with session_scope() as db:
        for f in sorted((RES / "runs").glob("*.json")):
            run = json.load(open(f))
            vid = run["video_id"]
            if vid not in ann or not run.get("recording_id"):
                continue
            clips.append({"vid": vid, "ann": ann[vid], "run": run, "out": extract(db, run["recording_id"])})
    for c in clips:
        c["duration_s"] = c["out"]["duration_s"] or float(c["ann"]["duration_s"])
    res = {"n_clips": len(clips), "categories": dict(Counter(c["ann"]["category"] for c in clips)),
           "not_run": sorted(set(ann) - {c["vid"] for c in clips}), "tasks": {}}
    for t in TASKS:
        res["tasks"][t] = {"model": score_task(t, clips, "model"), "pipeline": score_task(t, clips, "pipeline"),
                           "funnel": funnel(t, clips)}
        if t == "item":
            res["tasks"][t]["secondary_burglary_robbery"] = {lv: secondary(t, clips, lv, "secondary-positive") for lv in ("model", "pipeline")}
        res["tasks"][t]["ambiguous_clips"] = {lv: secondary(t, clips, lv, "ambiguous") for lv in ("model", "pipeline")}
    # fight model, window level (each 4 s window labelled by >= 50% overlap with a labelled interval)
    wl = []
    for c in clips:
        r = c["ann"]["fight_role"]
        if r not in ("positive", "negative"):
            continue
        g = gt_intervals(c["ann"]) if r == "positive" else []
        for s, e, p in c["out"]["x3d_windows"]:
            ov = sum(max(0, min(e, b) - max(s, a)) for a, b in g) / max(e - s, 1e-6)
            wl.append({"video_id": c["vid"], "label": int(ov >= 0.5), "score": round(p, 4)})
    res["fight_windows"] = wl
    # firearm detections: score and second-stage check outcome, by whether they matched a labelled Shooting interval
    fa = []
    for c in clips:
        r = c["ann"]["firearm_role"]
        g = gt_intervals(c["ann"]) if r == "positive" else []
        for s, e, sc, did in c["out"]["model"]["firearm"]:
            hit = any(temporal_iou((s, e), x) >= 0.1 or abs(s - x[0]) <= 2.0 for x in g)
            fa.append({"video_id": c["vid"], "role": r, "start": s, "end": e, "score": sc, "matched_gt": hit,
                       "displayed": sc is not None and sc >= 0.77, "verification": c["out"]["verification"].get(did)})
    res["firearm_detections"] = fa
    # measured-but-not-listed audit (the earlier user question): item-handling episodes whose every cue is measured
    mnl = []
    for c in clips:
        listed = {p[3] for p in c["out"]["pipeline"]["item"]}
        for s, e, sc, did in c["out"]["model"]["item"]:
            if all(x == "measured" for x in c["out"]["item_cues"].get(did, [])) and did not in listed:
                mnl.append({"video_id": c["vid"], "id": did, "start": s})
    res["item_measured_but_not_listed"] = mnl
    res["rule_events"] = {c["vid"]: dict(c["out"]["rule_events"]) for c in clips}
    res["rule_event_totals"] = dict(sum((Counter(c["out"]["rule_events"]) for c in clips), Counter()))
    res["perf"] = perf(clips, RES / "runs")
    # condition breakdown, pipeline clip level (measured tags from conditions.py)
    cp = RES / "conditions.csv"
    if cp.exists():
        cond = {r["video_id"]: r for r in csv.DictReader(open(cp))}
        br = {}
        for t in ("fight", "firearm", "item"):
            role, rows_ = TASKS[t], []
            for key in ("lighting", "greyscale", "event_length", "resolution"):
                vals = sorted({cond[c["vid"]][key] for c in clips if c["vid"] in cond} - {""})
                for v in vals:
                    sel = [c for c in clips if c["vid"] in cond and cond[c["vid"]][key] == v]
                    pos = [c for c in sel if c["ann"][role] == "positive"]
                    neg = [c for c in sel if c["ann"][role] == "negative"]
                    if not pos and not neg:
                        continue
                    tp = sum(bool(c["out"]["pipeline"][t]) for c in pos)
                    fp = sum(bool(c["out"]["pipeline"][t]) for c in neg)
                    rows_.append({"cond": key, "value": v, "pos": len(pos), "tp": tp, "recall": rate(tp, len(pos)),
                                  "neg": len(neg), "fp": fp, "fpr": rate(fp, len(neg))})
            br[t] = rows_
        json.dump(br, open(RES / "conditions_breakdown.json", "w"), indent=1)
    res["per_clip_outputs"] = {c["vid"]: {"category": c["ann"]["category"], "duration_s": c["duration_s"],
                                         "gt": gt_intervals(c["ann"]), "persons": c["out"]["persons"],
                                         "model": c["out"]["model"], "pipeline": c["out"]["pipeline"],
                                         "x3d_peak": max((w[2] for w in c["out"]["x3d_windows"]), default=None),
                                         "capabilities": c["out"]["capabilities"]} for c in clips}
    json.dump(res, open(RES / "scores.json", "w"), indent=1, default=str)
    for t in TASKS:
        m, p = res["tasks"][t]["model"], res["tasks"][t]["pipeline"]
        print(t, "model clip", {k: m["clip_level"][k] for k in ("tp", "fp", "fn", "tn", "precision", "recall", "f1")},
              "| pipeline clip", {k: p["clip_level"][k] for k in ("tp", "fp", "fn", "tn", "precision", "recall", "f1")})


if __name__ == "__main__":
    main()
