"""Experimental theft / shoplifting detector (docs/20, phase 3). Rule-based: NO model weights.

No commercially usable pretrained theft model exists (docs/20). The research baseline (OPear VideoMAE, CC BY-NC) is
deliberately NOT part of the application. So this detector does not try to recognise theft. It points out
"handling" episodes worth a look: a tracked person who stays at one spot while their upper body keeps moving (hands
working at a shelf, a bag, a counter). Browsing shoppers, staff stocking shelves and people on phones look the same,
so every episode is for an investigator to review and the wording never asserts a crime.

Signs (all measured; the episode "score" is the NUMBER of signs met, not a probability):
  core     : stayed at one spot (feet within a fraction of body height) for at least `dwell_min_s`;
             sustained upper-body movement while the feet stay put (frame differences inside the person's box);
  support  : left the camera view soon after; the scene is dark.
An episode needs both core signs. All thresholds are fixed (CONFIG, versioned) and were set before any testing.

A future classifier can be plugged in to score episodes (person-centred clips). None is configured: a commercially
compatible one would have to be fine-tuned first, which is a separate, approved project.
"""

from __future__ import annotations

import statistics
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Recording, Track, TrackObservation

DETECTOR = "theft"
SETTING_KEY = "experimental_theft"
JOB_TYPE = "theft_analyse"
TITLE = "Item handling (experimental theft check)"
SUMMARY = ("Points out people who stay at one spot while their hands and upper body keep moving, for example at a "
           "shelf, counter or bag. Rule-based, using the people already tracked in this recording. It does not "
           "recognise theft.")
DISCLAIMER = ("Experimental and not validated. An episode means someone handled something at one spot for a while, "
              "which is worth reviewing; it is never evidence of theft. Browsing shoppers, staff and people using "
              "phones cause the same pattern, and concealment that happens quickly or out of view is missed.")
MODEL_NAME = "Item-handling rules"
MODEL_VERSION = "item-handling-rules v1"
MODEL_VERSIONS = {1: MODEL_VERSION, 2: "item-handling-rules v2 (4 s minimum stay instead of 8 s)"}
CONFIG = {
    "version": 1,
    "min_person_px": 30,          # people shorter than this are too small to judge hand movement
    "dwell_radius": 0.6,          # feet stay within 0.6 x body height of where the stay began ...
    "dwell_min_s": 8.0,           # ... for at least this long
    "motion_fps": 4.0,            # frames per second sampled for the movement measurement
    "upper_share": 0.6,           # the upper 60% of the person's box (head, arms, hands)
    "handling_min": 0.03,         # sign: median upper-body change (0-1) at least this ...
    "handling_ratio": 1.5,        # ... and at least 1.5 x the change in the lower body (feet still, hands busy)
    "left_soon_s": 15.0,          # supporting sign: the person's track ends within this after the stay
    "low_light_luma": 60.0,
    "merge_gap_s": 3.0,           # stays of one person closer than this are one episode
}

# Version 2 (docs/25 phase 3): opt-in, chosen by an administrator; v1 above stays the default and is unchanged.
# Chosen on the development set by the pre-registered rule (benchmark/dev/RESULTS.md): of I1 localise, I2 4 s dwell and
# I3 track rejoining, only I2 raised event recall against the manual time labels, so v2 = v1 + I2.
CONFIG_V2 = {**CONFIG, "version": 2,
             "dwell_min_s": 4.0}       # I2: grab-and-go thefts are shorter than 8 s (labelled median 6.5 s)
# Development-only switches compared by benchmark/dev/item_candidates.py and kept testable; not in any version.
DEV_OPTIONS = {"localise": True,       # I1: the episode's time = where hands moved most inside the stay (2 s slices)
               "slice_s": 2.0,
               "relink_gap_s": 1.5}    # I3: rejoin a person's track broken for <= 1.5 s before looking for stays
CONFIGS = {1: CONFIG, 2: CONFIG_V2}
VISION_KEYS = ("person_visible", "handling_items", "item_into_bag_or_clothing", "what_is_handled", "visibility_issues", "description")
VISION_PROMPT = (
    "These are still frames from one CCTV camera, in time order (before, during, after). The person of interest is "
    "outlined in blue. Describe ONLY what is visible. Do not guess intent, identity, guilt or anything not shown. "
    "Return JSON with keys: person_visible ('yes'|'no'|'unclear'), handling_items ('yes'|'no'|'unclear'), "
    "item_into_bag_or_clothing ('yes'|'no'|'unclear'), what_is_handled (short phrase or 'nothing visible'), "
    "visibility_issues (list of short strings, e.g. 'hands hidden', 'too small', 'blurred', 'dark'), description "
    "(one or two plain sentences).")


def availability() -> dict:
    """Rule-based: needs only stored tracks and the original video, so it is always available."""
    return {"available": True, "problems": [], "weights_sha256": None}


def _fmt(s: float) -> str:
    s = max(0, int(round(s)))
    return f"{s // 60}:{s % 60:02d}"


def _dur(s: float) -> str:
    s = int(round(s))
    return f"{s} s" if s < 90 else f"{s // 60} min {s % 60:02d} s"


# ---------------------------------------------------------------- people
def load_people(db: Session, rec: Recording) -> dict:
    """{track_id: {"number": n, "obs": [(t, x1, y1, x2, y2), ...]}} for the recording's person tracks."""
    tracks = {t.id: t for t in db.execute(select(Track).where(Track.recording_id == rec.id, Track.class_name == "person")).scalars()}
    obs: dict = defaultdict(list)
    if tracks:
        for tid, t, x1, y1, x2, y2 in db.execute(
                select(TrackObservation.track_id, TrackObservation.media_t, TrackObservation.x1, TrackObservation.y1,
                       TrackObservation.x2, TrackObservation.y2)
                .where(TrackObservation.recording_id == rec.id, TrackObservation.track_id.in_(list(tracks)))
                .order_by(TrackObservation.media_t)):
            obs[tid].append((t, x1, y1, x2, y2))
    return {tid: {"number": tr.track_number, "obs": obs.get(tid, [])} for tid, tr in tracks.items()}


def stays(o: list, cfg: dict = CONFIG) -> list[tuple[int, int]]:
    """Index ranges where the person's feet stay within dwell_radius x body height for at least dwell_min_s."""
    out, i, n = [], 0, len(o)
    while i < n:
        h = o[i][4] - o[i][2]
        if h < cfg["min_person_px"]:
            i += 1
            continue
        fx, fy = (o[i][1] + o[i][3]) / 2, o[i][4]
        r = cfg["dwell_radius"] * h
        j = i
        while j + 1 < n and (((o[j + 1][1] + o[j + 1][3]) / 2 - fx) ** 2 + (o[j + 1][4] - fy) ** 2) ** 0.5 <= r:
            j += 1
        if o[j][0] - o[i][0] >= cfg["dwell_min_s"]:
            out.append((i, j))
            i = j + 1
        else:
            i += 1
    return out


# ---------------------------------------------------------------- movement inside the person's box (read-only video)
def _box_at(o: list, t: float):
    best = min(o, key=lambda x: abs(x[0] - t))
    return best[1:]


def measure_stays(path: str, requests: list[tuple[list, float, float]], heartbeat=lambda *a: None) -> list[dict | None]:
    """For each (observations, t0, t1): median frame-to-frame change (0-1) in the upper and lower part of the
    person's box, sampled at motion_fps, plus median brightness. ONE sequential pass over the video serves every
    request (seeking per frame was far too slow on long 1080p recordings)."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return [None] * len(requests)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = 1.0 / CONFIG["motion_fps"]
    wanted: dict = defaultdict(list)                      # frame index -> [(request, t)]
    for k, (_, t0, t1) in enumerate(requests):
        t = t0
        while t <= t1 + 1e-6:
            wanted[int(round(t * fps))].append((k, t))
            t += step
    acc = [{"up": [], "low": [], "luma": [], "t": [], "prev": None} for _ in requests]
    last = max(wanted, default=-1)
    i = 0
    try:
        while i <= last:
            if not cap.grab():
                break
            if i in wanted:
                ok, f = cap.retrieve()
                if ok:
                    g = cv2.GaussianBlur(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (3, 3), 0)
                    H, W = g.shape
                    luma = float(g.mean())
                    for k, t in wanted[i]:
                        a = acc[k]
                        b = _box_at(requests[k][0], t)
                        x1, y1, x2, y2 = max(0, int(b[0])), max(0, int(b[1])), min(W, int(b[2])), min(H, int(b[3]))
                        a["luma"].append(luma)
                        if a["prev"] is not None and x2 - x1 > 4 and y2 - y1 > 8:
                            split = y1 + int(CONFIG["upper_share"] * (y2 - y1))
                            cur, prv = g[y1:y2, x1:x2].astype(np.int16), a["prev"][y1:y2, x1:x2].astype(np.int16)
                            d = np.abs(cur - prv).astype(np.float32) / 255.0
                            a["up"].append(float(d[:split - y1].mean()))
                            a["low"].append(float(d[split - y1:].mean()))
                            a["t"].append(round(t, 3))
                        a["prev"] = g
                if n and i % 500 == 0:
                    heartbeat(0.1 + 0.8 * i / n, "measuring movement")
            i += 1
    finally:
        cap.release()
    out = []
    for a in acc:
        if len(a["up"]) < 3:
            out.append(None)
        else:
            out.append({"upper": round(statistics.median(a["up"]), 4), "lower": round(statistics.median(a["low"]), 4),
                        "luma": round(statistics.median(a["luma"]), 1),
                        "series": list(zip(a["t"], a["up"], a["low"]))})     # per-sample, used only by v2 (localise)
    return out


def relink(people: dict, cfg: dict) -> dict:
    """I3: join a track that ends to one that starts within relink_gap_s near the same place (centre within half a
    body height). The earlier track's number is kept and the joined numbers are recorded, so nothing is hidden."""
    gap = cfg.get("relink_gap_s")
    if not gap:
        return people
    items = sorted(((tid, p) for tid, p in people.items() if p["obs"]), key=lambda x: x[1]["obs"][0][0])
    merged: dict = {}
    order: list = []
    for tid, p in items:
        joined = None
        s0 = p["obs"][0]
        for mid in order:
            m = merged[mid]
            e = m["obs"][-1]
            if 0 <= s0[0] - e[0] <= gap:
                h = max(1.0, e[4] - e[2])
                dx = (s0[1] + s0[3]) / 2 - (e[1] + e[3]) / 2
                dy = s0[4] - e[4]
                if (dx * dx + dy * dy) ** 0.5 <= 0.5 * h:
                    joined = mid
                    break
        if joined is None:
            merged[tid] = {"number": p["number"], "obs": list(p["obs"]), "joined": []}
            order.append(tid)
        else:
            merged[joined]["obs"] += p["obs"]
            merged[joined]["joined"].append(p["number"])
    return merged


def localise(series: list, t0: float, t1: float, cfg: dict) -> tuple[float, float, float]:
    """I1: inside a stay, the stretch where the upper body moved most. 2 s slices; a slice is 'active' when its median
    upper-body change meets both core thresholds; the longest-scoring run of active slices (one quiet slice allowed
    inside a run) is the moment. Falls back to the single busiest slice. Returns (start, end, share of active slices)."""
    w = cfg.get("slice_s", 2.0)
    bins = []
    t = t0
    while t < t1 - 1e-6:
        sel = [(u, l) for (ts, u, l) in series if t <= ts < t + w]
        if sel:
            up = statistics.median(u for u, _ in sel)
            low = statistics.median(l for _, l in sel)
            bins.append((t, min(t + w, t1), up, up >= cfg["handling_min"] and up >= cfg["handling_ratio"] * max(low, 1e-4)))
        t += w
    if not bins:
        return t0, t1, 0.0
    runs, cur, quiet = [], [], 0
    for b in bins:
        if b[3]:
            cur.append(b)
            quiet = 0
        elif cur and quiet == 0:
            quiet = 1
            cur.append(b)
        else:
            if cur:
                runs.append(cur)
            cur, quiet = [], 0
    if cur:
        runs.append(cur)
    runs = [[b for b in r] for r in runs]
    for r in runs:
        while r and not r[-1][3]:
            r.pop()
    runs = [r for r in runs if r]
    share = round(sum(b[3] for b in bins) / len(bins), 3)
    if not runs:
        b = max(bins, key=lambda b: b[2])
        return b[0], b[1], share
    best = max(runs, key=lambda r: sum(b[2] for b in r))
    return best[0][0], best[-1][1], share


def find_episodes(people: dict, path: str, dur: float, heartbeat=lambda *a: None, cfg: dict = CONFIG) -> tuple[list[dict], dict]:
    """The detector itself, on in-memory tracks (shared by the platform job and the offline check). cfg = CONFIG (v1,
    default) or CONFIG_V2 / a development variant of it."""
    people = relink(people, cfg)
    stats = {"people_tracks": len(people), "stays": 0, "episodes": 0}
    cands = []                                            # (tid, i, j) for every stay of every person
    for tid, p in people.items():
        o = p["obs"]
        if len(o) >= 5:
            cands += [(tid, i, j) for i, j in stays(o, cfg)]
    stats["stays"] = len(cands)
    ms = measure_stays(path, [(people[tid]["obs"][i:j + 1], people[tid]["obs"][i][0], people[tid]["obs"][j][0])
                              for tid, i, j in cands], heartbeat)
    found: dict = defaultdict(list)
    for (tid, i, j), m in zip(cands, ms):
        if m and m["upper"] >= cfg["handling_min"] and m["upper"] >= cfg["handling_ratio"] * max(m["lower"], 1e-4):
            o = people[tid]["obs"]
            found[tid].append({"start": o[i][0], "end": o[j][0], "m": m, "i": i, "j": j})
    eps = []
    for tid, fs in found.items():
        merged: list[dict] = []
        for f in sorted(fs, key=lambda f: f["start"]):
            if merged and f["start"] - merged[-1]["end"] <= cfg["merge_gap_s"]:
                merged[-1]["end"], merged[-1]["j"] = f["end"], f["j"]
                merged[-1]["series"] = merged[-1].get("series", merged[-1]["m"].get("series", [])) + f["m"].get("series", [])
                merged[-1]["m"] = max(merged[-1]["m"], f["m"], key=lambda x: x["upper"])
            else:
                merged.append({**f, "series": f["m"].get("series", [])})
        if cfg.get("localise"):
            for f in merged:
                f["stay"] = (f["start"], f["end"])
                f["start"], f["end"], f["active_share"] = localise(f["series"], f["start"], f["end"], cfg)
        eps += [_episode(tid, people[tid], f, dur, cfg) for f in merged]
    eps.sort(key=lambda e: e["start"])
    stats["episodes"] = len(eps)
    return eps, stats


def _episode(tid, p: dict, f: dict, dur: float, cfg: dict = CONFIG) -> dict:
    o, m = p["obs"], f["m"]
    start, end = round(f["start"], 1), round(f["end"], 1)
    stay0, stay1 = f.get("stay", (f["start"], f["end"]))      # v2: the episode time is the moment, the stay is context
    length = round(stay1 - stay0, 1)
    t_before, t_mid, t_after = round(max(0.0, start - 2), 1), round((start + end) / 2, 1), round(min(dur, end + 2), 1)
    last = o[-1][0]
    left_soon = 0 <= last - stay1 <= cfg["left_soon_s"] and last < dur - 2
    cues = [
        {"key": "stayed", "met": True, "evidence_status": "measured", "value": round(length, 1),
         "text": f"Stayed at one spot for {_dur(length)} (sign at {int(cfg['dwell_min_s'])} s or more)."},
        {"key": "handling", "met": True, "evidence_status": "measured", "value": m["upper"],
         "text": f"Upper body and hands kept moving while the feet stayed still (movement {m['upper']:.2f} vs "
                 f"{m['lower']:.2f} below; sign at {cfg['handling_min']} and {cfg['handling_ratio']}x)."},
        {"key": "left_soon", "met": left_soon, "evidence_status": "measured", "value": round(last - stay1, 1),
         "text": (f"Left the camera view {_dur(last - stay1)} later." if left_soon else
                  "Did not leave the view soon after (or the recording ended).")},
        {"key": "dark", "met": m["luma"] < cfg["low_light_luma"], "evidence_status": "measured", "value": m["luma"],
         "text": (f"The scene is dark (brightness {m['luma']:.0f} of 255)." if m["luma"] < cfg["low_light_luma"] else
                  f"The scene is reasonably lit (brightness {m['luma']:.0f} of 255).")},
    ]
    met = sum(c["met"] for c in cues)
    if "stay" in f:                                    # v2 context cues: measured, not counted as signs
        cues.append({"key": "moment", "met": True, "evidence_status": "measured", "value": round(end - start, 1), "context": True,
                     "text": f"Hands and upper body moved most from {_fmt(start)} to {_fmt(end)}, inside a stay from "
                             f"{_fmt(stay0)} to {_fmt(stay1)} ({round(f.get('active_share', 0) * 100)}% of 2 s slices active)."})
    if p.get("joined"):
        cues.append({"key": "rejoined", "met": True, "evidence_status": "measured", "value": len(p["joined"]), "context": True,
                     "text": f"Track #{p['number']} was rejoined with track #{', #'.join(str(n) for n in p['joined'])} "
                             f"(the tracker lost this person for {cfg['relink_gap_s']} s or less)."})
    boxes = {}
    for t in (t_before, t_mid, t_after):
        b = _box_at(o, t)
        if min(abs(x[0] - t) for x in o) <= 0.6:
            boxes[f"{t:.1f}"] = [{"role": "person", "x1": b[0], "y1": b[1], "x2": b[2], "y2": b[3]}]
    return {"start": start, "end": end, "kind": "item_handling", "score": float(met),
            "title": (f"Person handled something at one spot for {_dur(length)}" if "stay" not in f else
                      f"Hands moving at one spot, {_fmt(start)}–{_fmt(end)} (stay of {_dur(length)})"),
            "explanation": (f"From {_fmt(stay0)} to {_fmt(stay1)}, tracked person #{p['number']} stayed in one place while "
                            f"their upper body kept moving. {met} of {sum(1 for c in cues if not c.get('context'))} signs met. Browsing, stocking shelves or "
                            "using a phone look the same. Review the footage before drawing any conclusion."),
            "track_ids": [{"track_id": str(tid), "track_number": p["number"], "class_name": "person"}],
            "cues": cues, "frame_times": [t_before, t_mid, t_after], "boxes": boxes}


def detect(db: Session, rec: Recording, path: str, heartbeat, cfg: dict = CONFIG) -> tuple[list[dict], dict]:
    heartbeat(0.05, "reading stored people tracks")
    people = load_people(db, rec)
    if not people:
        return [], {"people_tracks": 0, "stays": 0, "episodes": 0, "note": "no people tracked"}
    dur = rec.duration_s or max((p["obs"][-1][0] for p in people.values() if p["obs"]), default=0.0)
    return find_episodes(people, path, dur, heartbeat, cfg=cfg)
