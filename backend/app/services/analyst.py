"""AI Detection Analyst (docs/19). It never detects fights and never changes X3D-M.

It examines one completed X3D-M run of one recording and explains where the detector may be struggling:

1. MEASURED footage checks (OpenCV on the original, read-only; stored YOLO person boxes): brightness, sharpness,
   camera movement, where movement happens relative to X3D-M's centre crop, person size, crowding, overlap and speed.
   Fixed, documented thresholds (THRESHOLDS); they were set from general video rules of thumb, not tuned on any clip.
2. Rule-based explanations that tie those measurements to X3D-M's known design (centre crop, 4 s windows, 224 px).
3. (Switched off since 2026-12-01, docs/23 §0.) A local vision model used to describe three still frames per
   segment. The local vision model (gemma4:26b) is now used ONLY for second-stage firearm verification, so the
   setting refuses vision_enabled and findings of category visual_description from earlier runs are not served.
   The local-only endpoint guard (_ollama_url / _local_only) is still used by that firearm verification.

Every finding carries its time range, the frames it refers to and its supporting numbers, and an evidence status:
measured / ai_suggested / insufficient. Investigator labels are the only ground truth; without one, nothing is
called a false positive or a missed fight.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
import urllib.parse
import urllib.request
import uuid
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (AnalystFinding, AnalystFindingReview, AnalystRun, FightLabel, Job, Recording, SystemSetting,
                        Track, TrackObservation, User, X3dRun, utcnow)
from app.services import experimental_x3d as x3d
from app.services import fight

SETTING_KEY = "detection_analyst"
JOB_TYPE = "detection_analysis"
SAMPLE_S = 0.5
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal", "ollama"}
VERSION = "analyst-1"

# Fixed thresholds (docs/19 §4). Not tuned on Pune or video171; changing one is a documented decision.
THRESHOLDS = {
    "low_light_luma": 60.0,          # mean luma (0-255) below this: dark footage
    "blur_laplacian": 60.0,          # variance of Laplacian at 320 px width below this: soft / blurred
    "camera_motion": 0.02,           # global shift per 0.5 s as a fraction of frame width: moving camera
    "outside_crop_share": 0.5,       # share of movement or people outside X3D-M's centre crop
    "small_person_height": 0.15,     # median person box height / frame height: small or distant subjects
    "crowd_people": 6,               # distinct people in the segment: crowded scene
    "overlap_iou": 0.3,              # two person boxes overlapping this much: people obstruct each other
    "fast_speed": 1.0,               # body heights per second: running / rapid movement
    "brief_s": 4.0,                  # shorter than one X3D-M window
    "low_resolution_h": 480,         # frame height in pixels
    "activity_quantile": 0.9,        # unflagged segments: movement in the recording's top 10 %
}
CATEGORIES = {
    "outside_centre_crop": "Action outside the detector's view",
    "small_subjects": "Small or distant people",
    "occlusion": "People obstructing each other",
    "low_light": "Poor lighting",
    "motion_blur": "Blurred footage",
    "camera_motion": "Camera movement",
    "brief_incident": "Very short incident",
    "crowded_scene": "Crowded scene",
    "resembles_fighting": "Activity that can resemble fighting",
    "low_resolution": "Low resolution",
    "unflagged_activity": "High activity the detector scored low",
    "no_measured_cause": "No measured explanation",
    "visual_description": "What the frames show (vision model)",
    "footage_profile": "Footage quality overview",
}


# ---------------------------------------------------------------- settings & availability
def setting(db: Session) -> dict:
    v = (db.get(SystemSetting, SETTING_KEY).value if db.get(SystemSetting, SETTING_KEY) else {})
    s = get_settings()
    # vision_enabled is always False: the local vision model is used only for firearm verification (docs/23).
    return {"enabled": bool(v.get("enabled", True)), "vision_enabled": False,
            "vision_model": s.analyst_vision_model, "thresholds": THRESHOLDS}


def validate_setting(value: dict) -> dict:
    if set(value) - {"enabled", "vision_enabled"}:
        raise ValueError("allowed keys: enabled, vision_enabled (thresholds are fixed)")
    if not all(isinstance(value.get(k, False), bool) for k in ("enabled", "vision_enabled")):
        raise ValueError("enabled and vision_enabled must be true or false")
    if value.get("vision_enabled"):
        raise ValueError("Gemma (the local vision model) is used only for the second-stage firearm verification (docs/23); the analyst uses measurements only")
    return {"enabled": bool(value.get("enabled", True)), "vision_enabled": False}


def _ollama_url() -> str:
    s = get_settings()
    return (s.analyst_ollama_url or s.ollama_url).rstrip("/")


def _local_only(url: str) -> None:
    host = urllib.parse.urlparse(url).hostname or ""
    if host not in LOCAL_HOSTS:
        raise RuntimeError(f"vision model endpoint {host!r} is not local; images never leave this server")


def availability(db: Session) -> dict:
    """Measurements always work; the vision model needs a local Ollama that has the model and can see images."""
    s = get_settings()
    url, model = _ollama_url(), s.analyst_vision_model
    info = {"measurements": True, "vision_model": model, "vision_endpoint": url, "vision_available": False,
            "vision_problem": None}
    try:
        _local_only(url)
    except RuntimeError as e:
        info["vision_problem"] = str(e)
        return info
    try:
        with urllib.request.urlopen(url + "/api/tags", timeout=2) as r:
            names = [m["name"] for m in json.loads(r.read())["models"]]
        if model not in names:
            info["vision_problem"] = f"model {model} is not installed in the local Ollama"
        else:
            req = urllib.request.Request(url + "/api/show", data=json.dumps({"model": model}).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as r:
                caps = json.loads(r.read()).get("capabilities", [])
            info["vision_available"] = "vision" in caps
            if not info["vision_available"]:
                info["vision_problem"] = f"{model} cannot read images"
    except Exception as e:  # noqa: BLE001
        info["vision_problem"] = info["vision_problem"] or f"local Ollama not reachable ({type(e).__name__})"
    return info


# ---------------------------------------------------------------- run lifecycle
def active_run(db: Session, recording_id: uuid.UUID) -> AnalystRun | None:
    return db.execute(select(AnalystRun).where(AnalystRun.recording_id == recording_id,
                                               AnalystRun.status.in_(["queued", "running"]))).scalars().first()


def create_run(db: Session, rec: Recording, user_id: uuid.UUID | None) -> AnalystRun:
    from app.services import jobs
    xr = fight.latest_run(db, rec.id)
    if xr is None:
        raise ValueError("X3D-M has not finished analysing this recording yet")
    st = setting(db)
    run = AnalystRun(case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id, x3d_run_id=xr.id,
                     status="queued", config={"version": VERSION, "thresholds": THRESHOLDS, "sample_s": SAMPLE_S,
                                              "vision_requested": st["vision_enabled"], "vision_model": st["vision_model"]},
                     labels_seen=0, evidence_sha256=rec.evidence.sha256, created_by=user_id)
    sp = db.begin_nested()      # roadmap Phase 3: a duplicate leaves no orphan run behind
    try:
        db.add(run)
        db.flush()
        job = jobs.enqueue(db, JOB_TYPE, {"run_id": str(run.id)}, case_id=rec.case_id, created_by=user_id, max_attempts=1,
                           dedupe=jobs.dedupe_key(JOB_TYPE, rec.id))
        sp.commit()
    except jobs.DuplicateJob:
        sp.rollback()
        raise
    run.job_id = job.id
    return run


def maybe_queue(db: Session, rec: Recording, user_id: uuid.UUID | None) -> AnalystRun | None:
    """Queue a fresh analysis when enabled and nothing is already pending (after X3D-M finishes or a new label)."""
    if not setting(db)["enabled"] or active_run(db, rec.id) or fight.latest_run(db, rec.id) is None:
        return None
    return create_run(db, rec, user_id)


# ---------------------------------------------------------------- measurement
def _crop_cols(w: int, h: int) -> tuple[int, int]:
    """Columns of the frame X3D-M sees: short side resized to 224 then a centre 224x224 crop = the central square."""
    side = min(w, h)
    return (w - side) // 2, (w + side) // 2


def measure_video(path: str, width: int, height: int, duration: float, heartbeat=None) -> dict:
    """Sequential read (original file, read-only); one sample every SAMPLE_S seconds at 320 px width."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, int(round(fps * SAMPLE_S)))
    W = 320
    c0, c1 = _crop_cols(width or 1, height or 1)
    s0, s1 = int(c0 * W / (width or 1)), int(c1 * W / (width or 1))
    t_, luma, sharp, shift, zl, zc, zr = [], [], [], [], [], [], []
    prev, i = None, 0
    while True:
        if i % step:
            if not cap.grab():
                break
            i += 1
            continue
        ok, frame = cap.read()
        if not ok:
            break
        t = i / fps
        g = cv2.cvtColor(cv2.resize(frame, (W, max(1, int(frame.shape[0] * W / frame.shape[1])))), cv2.COLOR_BGR2GRAY)
        t_.append(round(t, 2))
        luma.append(round(float(g.mean()), 1))
        sharp.append(round(float(cv2.Laplacian(g, cv2.CV_64F).var()), 1))
        if prev is not None and prev.shape == g.shape:
            (dx, dy), _ = cv2.phaseCorrelate(prev.astype(np.float32), g.astype(np.float32))
            shift.append(round(float((dx * dx + dy * dy) ** 0.5) / W, 4))
            d = cv2.absdiff(prev, g).astype(np.float32)
            zl.append(round(float(d[:, :s0].sum()) / d.size, 3) if s0 > 0 else 0.0)
            zc.append(round(float(d[:, s0:s1].sum()) / d.size, 3))
            zr.append(round(float(d[:, s1:].sum()) / d.size, 3) if s1 < W else 0.0)
        else:
            shift.append(0.0); zl.append(0.0); zc.append(0.0); zr.append(0.0)
        prev = g
        i += 1
        if heartbeat and len(t_) % 40 == 0 and duration:
            heartbeat(min(0.5, 0.5 * t / duration), f"measuring footage {t:.0f}/{duration:.0f} s")
    cap.release()
    return {"t": t_, "luma": luma, "sharpness": sharp, "camera_shift": shift, "motion_left": zl, "motion_centre": zc,
            "motion_right": zr, "crop_columns": [c0, c1], "frame": [width, height], "sample_s": SAMPLE_S}


def people_in(db: Session, rec: Recording, start: float, end: float) -> dict:
    """Stored YOLO/ByteTrack person boxes in [start, end] (no new inference)."""
    rows = db.execute(select(TrackObservation.track_id, TrackObservation.media_t, TrackObservation.x1,
                             TrackObservation.y1, TrackObservation.x2, TrackObservation.y2)
                      .join(Track, Track.id == TrackObservation.track_id)
                      .where(TrackObservation.recording_id == rec.id, Track.class_name == "person",
                             TrackObservation.media_t >= start, TrackObservation.media_t <= end)
                      .order_by(TrackObservation.media_t)).all()
    w, h = rec.width or 1, rec.height or 1
    c0, c1 = _crop_cols(w, h)
    if not rows:
        return {"observed": False, "people": 0}
    heights = [(r.y2 - r.y1) / h for r in rows]
    outside = [((r.x1 + r.x2) / 2 < c0 or (r.x1 + r.x2) / 2 > c1) for r in rows]
    by_t: dict[float, list] = {}
    for r in rows:
        by_t.setdefault(round(r.media_t, 2), []).append(r)
    max_iou, close_pairs = 0.0, 0
    for boxes in by_t.values():
        for a in range(len(boxes)):
            for b in range(a + 1, len(boxes)):
                A, B = boxes[a], boxes[b]
                ix = max(0, min(A.x2, B.x2) - max(A.x1, B.x1)); iy = max(0, min(A.y2, B.y2) - max(A.y1, B.y1))
                inter = ix * iy
                u = (A.x2 - A.x1) * (A.y2 - A.y1) + (B.x2 - B.x1) * (B.y2 - B.y1) - inter
                iou = inter / u if u > 0 else 0
                max_iou = max(max_iou, iou)
                if iou > 0.05:
                    close_pairs += 1
    speeds = []
    last: dict = {}
    for r in rows:
        cx, cy, bh = (r.x1 + r.x2) / 2, (r.y1 + r.y2) / 2, max(1.0, r.y2 - r.y1)
        if r.track_id in last:
            t0, x0, y0 = last[r.track_id]
            if r.media_t > t0:
                speeds.append((((cx - x0) ** 2 + (cy - y0) ** 2) ** 0.5 / bh) / (r.media_t - t0))
        last[r.track_id] = (r.media_t, cx, cy)
    return {"observed": True, "people": len({r.track_id for r in rows}),
            "median_height_share": round(median(heights), 3), "outside_crop_share": round(sum(outside) / len(outside), 3),
            "max_overlap_iou": round(max_iou, 3), "overlapping_pairs": close_pairs,
            "p90_speed_bodies_per_s": round(sorted(speeds)[int(0.9 * (len(speeds) - 1))], 2) if speeds else 0.0}


def segment_stats(profile: dict, start: float, end: float) -> dict:
    idx = [i for i, t in enumerate(profile["t"]) if start <= t <= end]
    if not idx:
        return {"samples": 0}
    pick = lambda k: [profile[k][i] for i in idx]  # noqa: E731
    l, c, r = sum(pick("motion_left")), sum(pick("motion_centre")), sum(pick("motion_right"))
    tot = l + c + r
    return {"samples": len(idx), "mean_luma": round(sum(pick("luma")) / len(idx), 1),
            "median_sharpness": round(median(pick("sharpness")), 1),
            "median_camera_shift": round(median(pick("camera_shift")), 4),
            "motion_total": round(tot, 2), "motion_outside_crop_share": round((l + r) / tot, 3) if tot > 0 else 0.0}


# ---------------------------------------------------------------- explanations
def _fmt(t: float) -> str:
    m, s = divmod(int(round(max(0.0, t))), 60)
    return f"{m}:{s:02d}"


def conditions(seg: dict, ppl: dict, rec: Recording, start: float, end: float) -> list[dict]:
    """Measured conditions that are known to make X3D-M's job harder, each with its numbers."""
    T, out = THRESHOLDS, []
    if seg.get("samples"):
        if seg["motion_total"] > 0 and seg["motion_outside_crop_share"] >= T["outside_crop_share"]:
            out.append(("outside_centre_crop",
                        f"{seg['motion_outside_crop_share']:.0%} of the movement in this stretch happens at the left or "
                        "right edge of the picture. X3D-M only looks at the central square of each frame, so that part "
                        "of the scene never reaches it.", {"motion_outside_crop_share": seg["motion_outside_crop_share"]}))
        if seg["mean_luma"] < T["low_light_luma"]:
            out.append(("low_light", f"The footage is dark here (average brightness {seg['mean_luma']:.0f} of 255).",
                        {"mean_luma": seg["mean_luma"]}))
        if seg["median_sharpness"] < T["blur_laplacian"]:
            out.append(("motion_blur", f"The picture is soft or blurred here (sharpness {seg['median_sharpness']:.0f}; "
                        f"below {T['blur_laplacian']:.0f} counts as blurred).", {"median_sharpness": seg["median_sharpness"]}))
        if seg["median_camera_shift"] >= T["camera_motion"]:
            out.append(("camera_motion", "The camera itself moves here, so the whole picture changes and the detector "
                        "sees movement that is not people.", {"median_camera_shift": seg["median_camera_shift"]}))
    if ppl.get("observed"):
        if ppl["outside_crop_share"] >= T["outside_crop_share"] and not any(o[0] == "outside_centre_crop" for o in out):
            out.append(("outside_centre_crop", f"{ppl['outside_crop_share']:.0%} of the people detected here stand "
                        "outside the central square X3D-M looks at.", {"people_outside_crop_share": ppl["outside_crop_share"]}))
        if ppl["median_height_share"] < T["small_person_height"]:
            out.append(("small_subjects", f"People are small in the picture (typically {ppl['median_height_share']:.0%} "
                        "of the frame height), so after X3D-M shrinks each frame to 224 pixels they are only a few dozen "
                        "pixels tall.", {"median_height_share": ppl["median_height_share"]}))
        if ppl["people"] >= T["crowd_people"]:
            out.append(("crowded_scene", f"{ppl['people']} different people were tracked in this stretch.",
                        {"people": ppl["people"]}))
        if ppl["max_overlap_iou"] >= T["overlap_iou"]:
            out.append(("occlusion", "People overlap heavily in the picture, so some bodies and arms are hidden behind "
                        "others.", {"max_overlap_iou": ppl["max_overlap_iou"]}))
    if end - start < T["brief_s"]:
        out.append(("brief_incident", f"It lasts {end - start:.1f} s, shorter than one 4-second detector window, so "
                    "most of each window shows something else.", {"duration_s": round(end - start, 2)}))
    if rec.height and rec.height < T["low_resolution_h"]:
        out.append(("low_resolution", f"The recording is only {rec.height} pixels tall.", {"height": rec.height}))
    return [{"category": c, "text": t, "numbers": n} for c, t, n in out]


def _frames_for(start: float, end: float) -> list[float]:
    mid = (start + end) / 2
    return [round(max(0.0, start + 0.5), 1), round(mid, 1), round(max(start, end - 0.5), 1)]


def describe_frames(path: str, times: list[float], model: str) -> dict:
    """Ask the LOCAL vision model to describe three stills. Returns its parsed JSON plus timing."""
    import cv2
    url = _ollama_url()
    _local_only(url)
    cap = cv2.VideoCapture(path)
    imgs = []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, f = cap.read()
        if ok:
            f = cv2.resize(f, (768, int(768 * f.shape[0] / f.shape[1])))
            imgs.append(base64.b64encode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 80])[1]).decode())
    cap.release()
    if not imgs:
        raise RuntimeError("could not read frames")
    prompt = ("These are still frames from one CCTV camera, in time order. Describe ONLY what is visible. Do not guess "
              "intent, identity, guilt or anything not shown. Return JSON with keys: people_visible (integer), "
              "physical_contact_visible ('yes'|'no'|'unclear'), where_in_frame ('left'|'centre'|'right'|'multiple'|'none'), "
              "visibility_issues (list of short strings, e.g. 'people partly hidden', 'dark', 'blurred', 'far away'), "
              "description (one or two plain sentences).")
    body = {"model": model, "stream": False, "format": "json", "think": False, "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt, "images": imgs}]}
    t0 = time.monotonic()
    req = urllib.request.Request(url + "/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        content = json.loads(r.read())["message"]["content"]
    out = json.loads(content)
    keep = {k: out.get(k) for k in ("people_visible", "physical_contact_visible", "where_in_frame", "visibility_issues", "description")}
    return {**keep, "seconds": round(time.monotonic() - t0, 1)}


# ---------------------------------------------------------------- the job
def run_job(db: Session, job: Job, heartbeat) -> dict:
    from app import audit, storage
    run = db.get(AnalystRun, uuid.UUID(job.payload["run_id"]))
    if run is None:
        raise ValueError("analyst run not found")
    if not setting(db)["enabled"]:
        run.status, run.message, run.finished_at = "cancelled", "the AI Detection Analyst was switched off", utcnow()
        db.commit()
        return {"status": "cancelled"}
    run.status, run.started_at = "running", utcnow()
    db.commit()
    try:
        rec = db.get(Recording, run.recording_id)
        xr = db.get(X3dRun, run.x3d_run_id)
        path = str(storage.path_for(rec.evidence.storage_key))
        dur = rec.duration_s or 0.0
        profile = measure_video(path, rec.width or 0, rec.height or 0, dur, heartbeat)
        run.footage_profile = profile
        db.commit()

        preds = fight.predictions(db, xr)
        all_labels = fight.labels(db, rec.id)
        incs = fight.incidents(db, xr, preds, all_labels)
        missed = [lb for lb in all_labels if lb.kind == "missed_incident" and lb.decision == "fight_occurred"
                  and lb.id not in {x.supersedes_id for x in all_labels if x.supersedes_id}]
        st = setting(db)
        av = availability(db) if st["vision_enabled"] else {"vision_available": False, "vision_problem": "switched off"}
        use_vision = st["vision_enabled"] and av["vision_available"]
        run.vision_model = f"ollama:{st['vision_model']}" if use_vision else None
        if st["vision_enabled"] and not use_vision:
            run.message = f"vision model not used: {av.get('vision_problem')}"
        db.commit()

        findings: list[AnalystFinding] = []

        def add(subject, cat, status, start, end, title, text, support, label_id=None):
            findings.append(AnalystFinding(run_id=run.id, case_id=run.case_id, evidence_id=run.evidence_id,
                                           recording_id=run.recording_id, subject=subject, subject_label_id=label_id,
                                           category=cat, evidence_status=status, media_start=round(start, 2),
                                           media_end=round(end, 2), title=title[:300], explanation=text,
                                           support={**support, "frames": support.get("frames") or _frames_for(start, end)}))

        def scores_in(a, b):
            return [{"start": p.window_start, "end": p.window_end, "score": round(p.violent_score, 3)}
                    for p in preds if p.window_start < b and p.window_end > a]

        def vision(subject, start, end, label_id=None):
            if not use_vision:
                return
            times = _frames_for(start, end)
            try:
                v = describe_frames(path, times, st["vision_model"])
                add(subject, "visual_description", "ai_suggested", start, end,
                    f"Vision model description, {_fmt(start)}–{_fmt(end)}",
                    (v.get("description") or "").strip() or "The model returned no description.",
                    {"frames": times, "vision": v, "model": run.vision_model,
                     "note": "Generated by a local vision-language model from three still frames. Unverified; it is "
                             "not the fight detector and cannot confirm or rule out a fight."}, label_id)
            except Exception as e:  # noqa: BLE001
                add(subject, "visual_description", "insufficient", start, end,
                    f"Vision model could not describe {_fmt(start)}–{_fmt(end)}",
                    "The local vision model did not return a usable description, so there is no AI description here.",
                    {"frames": times, "error": f"{type(e).__name__}: {e}"[:300]}, label_id)

        steps = max(1, len(incs) + len(missed) + 6)
        done = 0

        def tick(msg):
            nonlocal done
            done += 1
            heartbeat(0.5 + 0.5 * min(1, done / steps), msg)

        # A. every X3D-M incident
        for inc in incs:
            a, b = inc["start"], inc["end"]
            seg, ppl = segment_stats(profile, a, b), people_in(db, rec, a, b)
            sup = {"x3d": {"peak": inc["peak"], "windows": scores_in(a, b)}, "footage": seg, "people": ppl}
            decision = inc["review"]["decision"] if inc["review"] else None
            label_id = uuid.UUID(inc["review"]["id"]) if inc["review"] else None
            for c in conditions(seg, ppl, rec, a, b):
                add("incident", c["category"], "measured", a, b, f"Incident {inc['number']}: {CATEGORIES[c['category']]}",
                    c["text"], {**sup, "measured": c["numbers"]}, label_id)
            if decision == "not_a_fight":
                hyp = []
                if ppl.get("observed") and ppl["p90_speed_bodies_per_s"] >= THRESHOLDS["fast_speed"]:
                    hyp.append(f"people move fast here (about {ppl['p90_speed_bodies_per_s']:.1f} body heights per "
                               "second), as in running or chasing")
                if ppl.get("observed") and ppl["people"] >= THRESHOLDS["crowd_people"]:
                    hyp.append(f"many people ({ppl['people']}) move at once")
                if ppl.get("observed") and ppl["max_overlap_iou"] >= THRESHOLDS["overlap_iou"]:
                    hyp.append("people are in close physical contact or very near each other")
                if seg.get("samples") and seg["median_camera_shift"] >= THRESHOLDS["camera_motion"]:
                    hyp.append("the camera moves, which the detector can mistake for fast action")
                if hyp:
                    add("incident", "resembles_fighting", "ai_suggested", a, b,
                        f"Incident {inc['number']}: why the detector may have reacted",
                        "An investigator marked this as not a fight. Possible reasons the detector still scored it "
                        f"{inc['peak']:.2f}: " + "; ".join(hyp) + ". These are suggestions from measurements, not "
                        "established causes.", sup, label_id)
                else:
                    add("incident", "no_measured_cause", "insufficient", a, b,
                        f"Incident {inc['number']}: no measured reason for the false alarm",
                        "An investigator marked this as not a fight. None of the measured conditions explains why the "
                        "detector reacted; the footage alone does not support a conclusion.", sup, label_id)
            vision("incident", a, b, label_id)
            tick(f"incident {inc['number']}")

        # B. every reported missed fight
        for lb in missed:
            a, b = lb.media_start, lb.media_end
            seg, ppl = segment_stats(profile, a, b), people_in(db, rec, a, b)
            sc = scores_in(a, b)
            mx = max((s["score"] for s in sc), default=0.0)
            sup = {"x3d": {"max_score": mx, "windows": sc}, "footage": seg, "people": ppl}
            add("missed_report", "unflagged_activity", "measured", a, b,
                f"Reported missed fight {_fmt(a)}–{_fmt(b)}: detector's highest score {mx:.2f}",
                f"An investigator reported a fight here. X3D-M's highest score in this stretch was {mx:.2f}, below the "
                f"{x3d.CONFIG['review_threshold']} needed to raise an incident." if mx < x3d.CONFIG["review_threshold"] else
                f"An investigator reported a fight here. X3D-M did score {mx:.2f} in part of this stretch; check whether "
                "an incident already covers it.", sup, lb.id)
            conds = conditions(seg, ppl, rec, a, b)
            for c in conds:
                add("missed_report", c["category"], "measured", a, b,
                    f"Possible reason for the miss: {CATEGORIES[c['category']].lower()}", c["text"] +
                    " This is a measured condition that can explain a miss; it is not proof of the cause.",
                    {**sup, "measured": c["numbers"]}, lb.id)
            if not conds:
                add("missed_report", "no_measured_cause", "insufficient", a, b, "No measured explanation for the miss",
                    "None of the measured conditions (view, lighting, sharpness, camera movement, person size, "
                    "crowding, overlap, duration) stands out here. The footage alone does not explain why X3D-M "
                    "scored it low.", sup, lb.id)
            vision("missed_report", a, b, lb.id)
            tick("reported miss")

        # C. stretches with high measured activity that X3D-M scored low (candidates to look at, NOT misses)
        mot = [l + c + r for l, c, r in zip(profile["motion_left"], profile["motion_centre"], profile["motion_right"])]
        if len(mot) > 10:
            cut = sorted(mot)[int(THRESHOLDS["activity_quantile"] * (len(mot) - 1))]
            covered = [(i["start"], i["end"]) for i in incs] + [(lb.media_start, lb.media_end) for lb in missed]
            segs, cur = [], None
            for t, m in zip(profile["t"], mot):
                hot = m >= cut and m > 0
                if hot and cur is None:
                    cur = [t, t]
                elif hot:
                    cur[1] = t
                elif cur is not None and t - cur[1] > 2.0:
                    segs.append(cur); cur = None
            if cur:
                segs.append(cur)
            cands = []
            for a, b in segs:
                a, b = max(0.0, a - 1.0), min(dur or b + 1, b + 1.0)
                if b - a < 2.0 or any(a < y and b > x for x, y in covered):
                    continue
                sc = scores_in(a, b)
                mx = max((s["score"] for s in sc), default=0.0)
                if mx >= x3d.CONFIG["review_threshold"]:
                    continue
                ppl = people_in(db, rec, a, b)
                if ppl.get("observed") and ppl["people"] < 2:
                    continue
                cands.append((sum(m for t, m in zip(profile["t"], mot) if a <= t <= b), a, b, mx, ppl))
            for _, a, b, mx, ppl in sorted(cands, reverse=True)[:5]:
                seg = segment_stats(profile, a, b)
                extra = (f" {seg['motion_outside_crop_share']:.0%} of that movement is outside the central square "
                         "the detector looks at." if seg.get("motion_outside_crop_share", 0) >= THRESHOLDS["outside_crop_share"] else "")
                add("unflagged_activity", "unflagged_activity", "measured", a, b,
                    f"High activity the detector scored low: {_fmt(a)}–{_fmt(b)}",
                    f"This stretch has some of the most movement in the recording" +
                    (f", with {ppl['people']} people tracked" if ppl.get("observed") else "") +
                    f", but X3D-M's highest score was {mx:.2f}.{extra} This does NOT mean a fight was missed: busy "
                    "scenes are often harmless. It is a place worth checking.",
                    {"x3d": {"max_score": mx, "windows": scores_in(a, b)}, "footage": seg, "people": ppl})
                vision("unflagged_activity", a, b)
            tick("activity scan")

        # D. recording-level footage overview (measured)
        whole = segment_stats(profile, 0, dur or 1e9)
        notes = []
        if whole.get("samples"):
            T = THRESHOLDS
            notes.append("dark" if whole["mean_luma"] < T["low_light_luma"] else "reasonably lit")
            notes.append("blurred" if whole["median_sharpness"] < T["blur_laplacian"] else "sharp")
            notes.append("a moving camera" if whole["median_camera_shift"] >= T["camera_motion"] else "a fixed camera")
            edge = whole["motion_outside_crop_share"]
            tail = (f" {edge:.0%} of all movement happens at the left and right edges, which the detector does not see."
                    if edge > 0.05 else "")
        else:
            tail = ""
        add("recording", "footage_profile", "measured", 0, dur, "Footage quality overview",
            f"{rec.width}×{rec.height} pixels, {rec.fps or 0:.0f} frames per second, {_fmt(dur)} long. The picture is "
            + (f"{notes[0]} and {notes[1]}, from {notes[2]}" if len(notes) == 3 else "unmeasured") + "." + tail,
            {"footage": whole, "frames": [round(dur * f, 1) for f in (0.2, 0.5, 0.8)]})

        db.add_all(findings)
        r = db.get(AnalystRun, run.id)
        r.labels_seen = len(all_labels)
        r.status, r.finished_at = "completed", utcnow()
        r.message = (r.message + "; " if r.message else "") + f"{len(findings)} finding(s)"
        audit.record(db, "analyst.completed", case_id=run.case_id, object_type="analyst_run", object_id=run.id,
                     details={"findings": len(findings), "vision_model": run.vision_model, "x3d_run_id": str(xr.id)})
        db.commit()
        return {"run_id": str(run.id), "findings": len(findings)}
    except Exception as exc:  # noqa: BLE001 - recorded on the run; nothing else is touched
        db.rollback()
        r = db.get(AnalystRun, run.id)
        r.status, r.message, r.finished_at = "failed", f"{type(exc).__name__}: {exc}"[:2000], utcnow()
        db.commit()
        raise ValueError(f"analysis failed: {exc}") from exc


# ---------------------------------------------------------------- read side
def finding_out(f: AnalystFinding, reviews: list[AnalystFindingReview], db: Session) -> dict:
    cur = reviews[-1] if reviews else None
    u = db.get(User, cur.created_by) if cur else None
    return {"id": str(f.id), "run_id": str(f.run_id), "subject": f.subject,
            "subject_label_id": str(f.subject_label_id) if f.subject_label_id else None, "category": f.category,
            "category_label": CATEGORIES.get(f.category, f.category), "evidence_status": f.evidence_status,
            "media_start": f.media_start, "media_end": f.media_end, "title": f.title, "explanation": f.explanation,
            "support": f.support, "created_at": f.created_at,
            "investigator": {"decision": cur.decision, "comment": cur.comment, "by": u.full_name if u else None,
                             "at": cur.created_at} if cur else None,
            "review_history": [{"decision": r.decision, "comment": r.comment, "at": r.created_at} for r in reviews]}


def run_out(r: AnalystRun, job: Job | None = None) -> dict:
    return {"id": str(r.id), "status": r.status, "message": r.message, "vision_model": r.vision_model,
            "x3d_run_id": str(r.x3d_run_id), "config": r.config, "labels_seen": r.labels_seen,
            "created_at": r.created_at, "finished_at": r.finished_at,
            "progress": job.progress if job else None, "progress_message": job.message if job else None}


def reviews_for(db: Session, finding_ids: list[uuid.UUID]) -> dict:
    out: dict = {}
    if not finding_ids:
        return out
    for rv in db.execute(select(AnalystFindingReview).where(AnalystFindingReview.finding_id.in_(finding_ids))
                         .order_by(AnalystFindingReview.created_at)).scalars():
        out.setdefault(rv.finding_id, []).append(rv)
    return out


def latest(db: Session, recording_id: uuid.UUID) -> dict:
    runs = db.execute(select(AnalystRun).where(AnalystRun.recording_id == recording_id)
                      .order_by(AnalystRun.created_at.desc())).scalars().all()
    done = next((r for r in runs if r.status == "completed"), None)
    newest = runs[0] if runs else None
    findings = db.execute(select(AnalystFinding).where(AnalystFinding.run_id == done.id,
                                                       AnalystFinding.category != "visual_description")   # Gemma: firearm only
                          .order_by(AnalystFinding.media_start)).scalars().all() if done else []
    rv = reviews_for(db, [f.id for f in findings])
    return {"run": run_out(done) if done else None,
            "pending": run_out(newest, db.get(Job, newest.job_id) if newest.job_id else None)
            if newest and newest.status in ("queued", "running", "failed") and newest is not done else None,
            "findings": [finding_out(f, rv.get(f.id, []), db) for f in findings],
            "profile": done.footage_profile if done else None}


def review_finding(db: Session, f: AnalystFinding, user: User, decision: str, comment: str | None, ip) -> AnalystFindingReview:
    from app import audit
    if decision not in ("agree", "disagree", "unsure"):
        raise ValueError("decision must be agree, disagree or unsure")
    rv = AnalystFindingReview(finding_id=f.id, case_id=f.case_id, decision=decision,
                              comment=(comment or "").strip() or None, created_by=user.id)
    db.add(rv)
    db.flush()
    audit.record(db, "analyst.finding_review", actor=user, case_id=f.case_id, object_type="analyst_finding",
                 object_id=f.id, ip=ip, details={"decision": decision})
    return rv


def weaknesses(db: Session, case_ids: list[uuid.UUID]) -> list[dict]:
    """Recurring categories across the latest completed analysis of each recording the user can see.

    'reviewed_cases' counts findings tied to an investigator-labelled incident or missed report; 'confirmed'
    counts findings an investigator agreed with. Patterns without confirmation are shown as AI-suggested."""
    if not case_ids:
        return []
    runs = db.execute(select(AnalystRun).where(AnalystRun.case_id.in_(case_ids), AnalystRun.status == "completed")
                      .order_by(AnalystRun.created_at.desc())).scalars().all()
    latest_by_rec: dict = {}
    for r in runs:
        latest_by_rec.setdefault(r.recording_id, r)
    ids = [r.id for r in latest_by_rec.values()]
    if not ids:
        return []
    fs = db.execute(select(AnalystFinding).where(AnalystFinding.run_id.in_(ids))).scalars().all()
    rv = reviews_for(db, [f.id for f in fs])
    labelled = {lb.id: lb for lb in db.execute(select(FightLabel).where(FightLabel.case_id.in_(case_ids))).scalars()}
    out: dict = {}
    for f in fs:
        if f.category in ("visual_description", "footage_profile"):
            continue
        g = out.setdefault(f.category, {"category": f.category, "label": CATEGORIES.get(f.category, f.category),
                                        "findings": 0, "recordings": set(), "reviewed_cases": 0, "confirmed": 0,
                                        "rejected": 0, "examples": []})
        g["findings"] += 1
        g["recordings"].add(str(f.recording_id))
        lb = labelled.get(f.subject_label_id) if f.subject_label_id else None
        if lb and lb.decision in ("confirmed_fight", "not_a_fight", "fight_occurred"):
            g["reviewed_cases"] += 1
        cur = rv.get(f.id, [])
        if cur and cur[-1].decision == "agree":
            g["confirmed"] += 1
        if cur and cur[-1].decision == "disagree":
            g["rejected"] += 1
        if len(g["examples"]) < 4:
            g["examples"].append({"finding_id": str(f.id), "recording_id": str(f.recording_id), "case_id": str(f.case_id),
                                  "evidence_id": str(f.evidence_id), "start": f.media_start, "end": f.media_end,
                                  "title": f.title, "explanation": f.explanation, "evidence_status": f.evidence_status,
                                  "subject": f.subject})
    res = []
    for g in out.values():
        g["recordings"] = len(g["recordings"])
        g["status"] = ("confirmed_by_investigators" if g["confirmed"] > 0 else
                       "linked_to_reviewed_cases" if g["reviewed_cases"] > 0 else "ai_suggested")
        res.append(g)
    return sorted(res, key=lambda g: (-g["confirmed"], -g["reviewed_cases"], -g["findings"]))


def digest(profile: dict | None) -> str:
    return hashlib.sha256(json.dumps(profile or {}, sort_keys=True).encode()).hexdigest()
