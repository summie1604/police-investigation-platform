"""Experimental weapon detector (docs/20, phase 2): FIREARMS ONLY. Knife detection is not offered: no candidate model
detected knives usefully on real CCTV in testing, so the platform makes no knife claim of any kind.

Model: the PAWS project's `cctv_gun_detector.pt` (YOLOv8m fine-tune; class 1 = "weapon", i.e. firearm), copied in
by hand and pinned by SHA-256. It is never downloaded, retrained or modified. Weights licence: Ultralytics YOLOv8
fine-tunes carry AGPL-3.0 (the same question as the platform's existing YOLOv8 person detector); the PAWS repository
itself is MIT/GPL-3.0. Its training data ("sample-weapon-detection") is undocumented.

Pipeline, per sampled frame (CONFIG["sample_fps"]):
  1. people come from the tracks the standard analysis already stored (no new person detection);
  2. the gun detector looks at the frame and/or at zoomed crops around each tracked person (CONFIG["mode"]): CCTV
     firearms are tiny (median about 47x47 px at 1080p), and cropping around a person makes them larger for the model;
  3. a detection must sit on or next to a tracked person, otherwise it is discarded (signs, shoes, bins);
  4. temporal vote: a person's track needs at least `vote_min` hits within `vote_window_s` seconds.

No super-resolution or image enhancement is applied: it can invent detail, which is unacceptable for evidence.
The episode score is the detector's highest confidence for that episode: a model output, not a probability.
"""

from __future__ import annotations

import hashlib
import threading
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Recording, Track, TrackObservation

DETECTOR = "weapon"
LICENCE_KEY = "weapon"          # app/model_licences.py
SETTING_KEY = "experimental_weapon"
JOB_TYPE = "weapon_analyse"
TITLE = "Firearm detection (experimental)"
SUMMARY = ("Looks for firearms held or carried by the people tracked in this recording, using a pretrained gun detector "
           "on zoomed views around each person. Firearms only: it does not detect knives.")
DISCLAIMER = ("Experimental and not validated on this platform's footage. On held-out cameras of a public CCTV test set "
              "(staged attack, research-only data) it flagged about half of the frames showing a gun at its detector "
              "cut-off, with about 8% false alarms (phones, bags, dark clothing, shadows). At the default 0.77 display "
              "threshold it caught only about 1 in 10 gun frames, with 0.3% false alarms: most guns produce no episode. "
              "No episode never means no weapon. An episode means the footage is worth checking, never that a person "
              "had a weapon. It does not detect knives.")
MODEL_NAME = "PAWS CCTV gun detector (YOLOv8m)"
MODEL_VERSION = "PAWS cctv_gun_detector.pt (YanKylee/PAWS, 2026-05-06), firearm class only"
EXPECTED_SHA256 = "b51fdc4c17f977721a21296ed6b2afc4954dd14e44386459d6ff1f72ce5872c3"
WEAPON_CLASS = 1           # the checkpoint's classes are {0: person, 1: weapon}
ROOT = Path(__file__).resolve().parents[3]

# Chosen on the Seville Mock Attack dataset's camera 1 only (docs/20 §phase 2); cameras 5 and 7 were held out.
CONFIG = {
    "version": 1,
    "classes": ["firearm"],
    "sample_fps": 2.0,
    "mode": "crops",            # zoomed crops around each tracked person (chosen: lowest false-alarm rate on camera 1;
                                # no candidate met the 5% target there; scanning the full frame added false alarms)
    "full_imgsz": 640,          # used only by modes that include "full"
    "crop_imgsz": 640,          # each person crop is resized to this, which enlarges small firearms
    "crop_margin": 0.25,        # crop = person box + 25% of its longer side on every edge (PAWS used a fixed 30 px)
    "min_person_px": 24,        # people shorter than this are too small to crop usefully
    "conf": 0.40,
    "link_margin": 0.25,        # a detection's centre must fall inside the person box grown by 25%
    "vote_min": 3,              # hits on one person's track ...
    "vote_window_s": 4.0,       # ... within this many seconds
    "merge_gap_s": 4.0,         # hits closer than this belong to one episode
    "small_px": 24,             # firearm boxes smaller than this are hard to judge (stated on the episode)
    "low_light_luma": 60.0,
}
# Display threshold (episode score = the detector's highest confidence, 0-1). Episodes scoring below it are STORED for
# audit but not shown, counted as results, described by the vision model or passed to the assistant or reports.
# Administrators can change it (setting experimental_weapon.min_score) within DISPLAY_RANGE; per-frame detection still
# uses CONFIG["conf"], so nothing below that is ever stored.
DISPLAY_DEFAULT = 0.77
DISPLAY_RANGE = (0.40, 1.0)
VISION_KEYS = ("person_visible", "firearm_visible", "what_is_held", "visibility_issues", "description")
VISION_PROMPT = (
    "These are still frames from one CCTV camera, in time order. The person of interest is outlined in blue and the "
    "object a detector flagged is outlined in red. Describe ONLY what is visible. Do not guess intent, identity, "
    "guilt or anything not shown. Return JSON with keys: person_visible ('yes'|'no'|'unclear'), firearm_visible "
    "('yes'|'no'|'unclear'), what_is_held (short phrase, e.g. 'phone', 'nothing visible', 'possible handgun'), "
    "visibility_issues (list of short strings, e.g. 'too small', 'blurred', 'dark', 'hand hidden'), description "
    "(one or two plain sentences).")


def _abs(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else ROOT / q


_lock = threading.Lock()
_cache: dict = {}


def availability() -> dict:
    """Pinned weights present and (production) the licence cleared; the licence check is never cached."""
    from app import model_licences
    out = _file_availability()
    if lic := model_licences.problem("weapon"):
        out = {**out, "available": False, "problems": [*out["problems"], lic]}
    return out


def _file_availability() -> dict:
    w = _abs(get_settings().weapon_weights)
    key = (str(w), w.stat().st_mtime_ns if w.exists() else None)
    with _lock:
        if _cache.get("key") == key:
            return _cache["value"]
        problems, sha = [], None
        if not w.is_file():
            problems.append("weights file not found (copy cctv_gun_detector.pt to " + str(get_settings().weapon_weights) + ")")
        else:
            h = hashlib.sha256()
            with open(w, "rb") as f:
                while chunk := f.read(1 << 20):
                    h.update(chunk)
            sha = h.hexdigest()
            if sha != EXPECTED_SHA256:
                problems.append("weights hash does not match the approved PAWS checkpoint")
        try:
            import ultralytics  # noqa: F401
        except Exception:  # noqa: BLE001
            problems.append("ultralytics is not installed")
        out = {"available": not problems, "problems": problems, "weights_sha256": sha}
        _cache.update(key=key, value=out)
        return out


_model: dict = {}


def load_model():
    """The pinned checkpoint, loaded once per worker process (never trained or modified)."""
    if not availability()["available"]:
        raise RuntimeError("weapon detector unavailable: " + "; ".join(availability()["problems"]))
    with _lock:
        if "m" not in _model:
            from ultralytics import YOLO

            from ai_engine.detector import best_device
            _model["m"] = YOLO(str(_abs(get_settings().weapon_weights)))
            _model["device"] = best_device(get_settings().yolo_device)
        return _model["m"], _model["device"]


# ---------------------------------------------------------------- per-frame detection (shared with the offline check)
def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def frame_detections(model, device, frame, people: list, cfg: dict = CONFIG) -> list[dict]:
    """Firearm detections in one BGR frame. `people` = [(person_key, [x1, y1, x2, y2]), ...].
    Returns [{"box", "conf", "person", "source"}] for detections linked to a person, duplicates merged."""
    h, w = frame.shape[:2]
    raw = []
    if "full" in cfg["mode"]:
        r = model(frame, imgsz=cfg["full_imgsz"], conf=cfg["conf"], classes=[WEAPON_CLASS], device=device, verbose=False)[0]
        for b, c in zip(r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()):
            raw.append({"box": [float(x) for x in b], "conf": float(c), "source": "full"})
    if "crops" in cfg["mode"]:
        crops, offs = [], []
        for _, pb in people:
            pw, ph = pb[2] - pb[0], pb[3] - pb[1]
            if ph < cfg["min_person_px"]:
                continue
            m = cfg["crop_margin"] * max(pw, ph)
            x1, y1, x2, y2 = int(max(0, pb[0] - m)), int(max(0, pb[1] - m)), int(min(w, pb[2] + m)), int(min(h, pb[3] + m))
            if x2 - x1 > 8 and y2 - y1 > 8:
                crops.append(frame[y1:y2, x1:x2]); offs.append((x1, y1))
        if crops:
            for (ox, oy), r in zip(offs, model(crops, imgsz=cfg["crop_imgsz"], conf=cfg["conf"], classes=[WEAPON_CLASS],
                                               device=device, verbose=False)):
                for b, c in zip(r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()):
                    raw.append({"box": [float(b[0] + ox), float(b[1] + oy), float(b[2] + ox), float(b[3] + oy)],
                                "conf": float(c), "source": "crop"})
    kept: list[dict] = []
    for d in sorted(raw, key=lambda d: -d["conf"]):          # merge the same object seen in the frame and in a crop
        if all(_iou(d["box"], k["box"]) < 0.5 for k in kept):
            kept.append(d)
    out = []
    for d in kept:
        cx, cy = (d["box"][0] + d["box"][2]) / 2, (d["box"][1] + d["box"][3]) / 2
        best, best_area = None, None
        for key, pb in people:
            pw, ph = pb[2] - pb[0], pb[3] - pb[1]
            m = cfg["link_margin"] * max(pw, ph)
            if pb[0] - m <= cx <= pb[2] + m and pb[1] - m <= cy <= pb[3] + m:
                area = pw * ph
                if best is None or area < best_area:             # the tightest person box that contains it
                    best, best_area = (key, pb), area
        if best is not None:
            out.append({**d, "person": best[0], "person_box": [float(x) for x in best[1]]})
    return out


# ---------------------------------------------------------------- recording
def _people_index(db: Session, rec: Recording):
    tracks = {t.id: t for t in db.execute(select(Track).where(Track.recording_id == rec.id, Track.class_name == "person")).scalars()}
    by_t: dict = defaultdict(list)
    if tracks:
        for tid, t, x1, y1, x2, y2 in db.execute(
                select(TrackObservation.track_id, TrackObservation.media_t, TrackObservation.x1, TrackObservation.y1,
                       TrackObservation.x2, TrackObservation.y2)
                .where(TrackObservation.recording_id == rec.id, TrackObservation.track_id.in_(list(tracks)))):
            by_t[round(t * 10)].append((tid, [x1, y1, x2, y2]))
    return tracks, by_t


def _people_at(by_t: dict, t: float, tol: float = 0.3) -> list:
    seen, out = set(), []
    base = round(t * 10)
    for d in sorted(range(-int(tol * 10), int(tol * 10) + 1), key=abs):   # nearest observation of each track
        for tid, box in by_t.get(base + d, []):
            if tid not in seen:
                seen.add(tid); out.append((tid, box))
    return out


def _fmt(s: float) -> str:
    s = max(0, int(round(s)))
    return f"{s // 60}:{s % 60:02d}"


def detect(db: Session, rec: Recording, path: str, heartbeat) -> tuple[list[dict], dict]:
    import cv2
    import numpy as np
    cfg = CONFIG
    model, device = load_model()
    tracks, by_t = _people_index(db, rec)
    stats = {"people_tracks": len(tracks), "frames_checked": 0, "raw_hits": 0, "episodes": 0}
    if not tracks:
        stats["note"] = "no people tracked"
        return [], stats
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(fps / cfg["sample_fps"])))
    hits: dict = defaultdict(list)
    luma: dict = {}
    i = 0
    try:
        while True:
            ok = cap.grab()
            if not ok:
                break
            if i % step == 0:
                ok, frame = cap.retrieve()
                if ok:
                    t = i / fps
                    people = _people_at(by_t, t)
                    stats["frames_checked"] += 1
                    if people:
                        for d in frame_detections(model, device, frame, people, cfg):
                            hits[d["person"]].append({"t": round(t, 2), **d})
                            stats["raw_hits"] += 1
                            luma.setdefault(round(t, 2), float(np.mean(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))))
                    if stats["frames_checked"] % 20 == 0 and n:
                        heartbeat(0.05 + 0.8 * i / n, f"checked {stats['frames_checked']} frames")
            i += 1
    finally:
        cap.release()
    dur = rec.duration_s or (n / fps if fps else 0.0)
    episodes = []
    for tid, hs in hits.items():
        hs.sort(key=lambda x: x["t"])
        groups, cur = [], [hs[0]]
        for x in hs[1:]:
            if x["t"] - cur[-1]["t"] <= cfg["merge_gap_s"]:
                cur.append(x)
            else:
                groups.append(cur); cur = [x]
        groups.append(cur)
        for g in groups:
            ts = [x["t"] for x in g]
            voted = any(sum(1 for u in ts if s <= u <= s + cfg["vote_window_s"]) >= cfg["vote_min"] for s in ts)
            if voted:
                episodes.append(_episode(tracks[tid], g, luma, dur))
    episodes.sort(key=lambda e: e["start"])
    stats["episodes"] = len(episodes)
    return episodes, stats


def _episode(track, g: list, luma: dict, dur: float) -> dict:
    cfg = CONFIG
    peak = max(g, key=lambda x: x["conf"])
    start, end = g[0]["t"], g[-1]["t"]
    wb = peak["box"]
    size = round(max(wb[2] - wb[0], wb[3] - wb[1]))
    lum = luma.get(peak["t"])
    t_before, t_peak, t_after = round(max(0.0, start - 2), 1), round(peak["t"], 1), round(min(dur, end + 2), 1)
    cues = [
        {"key": "repeated", "met": True, "evidence_status": "measured", "value": len(g),
         "text": f"Flagged in {len(g)} checked frames between {_fmt(start)} and {_fmt(end)} "
                 f"(needs {cfg['vote_min']} within {int(cfg['vote_window_s'])} s)."},
        {"key": "on_person", "met": True, "evidence_status": "measured", "value": track.track_number,
         "text": f"Each flagged object sits on or next to tracked person #{track.track_number}."},
        {"key": "size", "met": size >= cfg["small_px"], "evidence_status": "measured", "value": size,
         "text": (f"The flagged object is {size} px across: large enough to check on screen." if size >= cfg["small_px"] else
                  f"The flagged object is only {size} px across: too small to judge reliably.")},
        {"key": "dark", "met": lum is not None and lum < cfg["low_light_luma"], "evidence_status": "measured" if lum is not None else "insufficient",
         "value": round(lum, 1) if lum is not None else None,
         "text": "Brightness not measured." if lum is None else (f"The scene is dark (brightness {lum:.0f} of 255): more false alarms are likely."
                                                               if lum < cfg["low_light_luma"] else f"The scene is reasonably lit (brightness {lum:.0f} of 255).")},
    ]
    boxes = {f"{t_peak:.1f}": [{"role": "person", "x1": peak["person_box"][0], "y1": peak["person_box"][1],
                                "x2": peak["person_box"][2], "y2": peak["person_box"][3]},
                               {"role": "weapon", "x1": wb[0], "y1": wb[1], "x2": wb[2], "y2": wb[3]}]}
    return {"start": round(start, 1), "end": round(end, 1), "kind": "possible_firearm", "score": round(peak["conf"], 4),
            "title": f"Possible firearm with person #{track.track_number}",
            "explanation": (f"The gun detector flagged an object with tracked person #{track.track_number} from {_fmt(start)} "
                            f"to {_fmt(end)} (highest detector score {peak['conf']:.2f}). Phones, bags, dark clothing and "
                            "shadows cause the same reaction. Check the footage before drawing any conclusion."),
            "track_ids": [{"track_id": str(track.id), "track_number": track.track_number, "class_name": "person"}],
            "cues": cues, "frame_times": [t_before, t_peak, t_after], "boxes": boxes,
            "hits": [{"t": x["t"], "conf": round(x["conf"], 3), "source": x["source"]} for x in g]}
