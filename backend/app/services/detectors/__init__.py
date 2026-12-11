"""Experimental detectors (docs/20): shared run lifecycle, settings, review workflow and local-only vision.

Each detector is a module registered in REGISTRY. They share the detector_* tables, but every read and write here is
filtered on the detector id, and the database rejects a review whose detector differs from its detection's.

Every detector is EXPERIMENTAL and OFF BY DEFAULT. It has its own setting, job type and worker, and it never reads or
writes the X3D-M fight-detection tables. A detection is a pointer to footage worth reviewing, never a finding.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
import urllib.request
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (DetectorDetection, DetectorReview, DetectorRun, Job, Recording, SystemSetting, User, utcnow)
from app.services.detectors import theft, weapon

# The vehicle break-in ("car theft") detector was removed on 2026-11-30 at the user's request (docs/22). Its past
# runs stay in the append-only detector_* tables for audit but are never read: only registered detectors are.
REGISTRY = {weapon.DETECTOR: weapon, theft.DETECTOR: theft}
JOB_TYPES = tuple(m.JOB_TYPE for m in REGISTRY.values())

DECISIONS = ("confirmed", "rejected", "uncertain", "insufficient_footage", "under_review")


def get(detector: str):
    m = REGISTRY.get(detector)
    if m is None:
        raise KeyError(detector)
    return m


def by_setting_key(key: str):
    return next((m for m in REGISTRY.values() if m.SETTING_KEY == key), None)


def by_job_type(job_type: str):
    return next((m for m in REGISTRY.values() if m.JOB_TYPE == job_type), None)


# ---------------------------------------------------------------- settings
def setting(db: Session, detector: str) -> dict:
    m = get(detector)
    row = db.get(SystemSetting, m.SETTING_KEY)
    v = row.value if row else {}
    # vision_enabled is always False: the local vision model is used only for firearm verification (docs/23).
    out = {"enabled": bool(v.get("enabled", False)), "vision_enabled": False}
    if hasattr(m, "DISPLAY_DEFAULT"):
        out["min_score"] = float(v.get("min_score", m.DISPLAY_DEFAULT))
    if hasattr(m, "CONFIGS"):                          # docs/25: versioned configurations, v1 = the original (default)
        cv = v.get("config_version", 1)
        out["config_version"] = cv if cv in m.CONFIGS else 1
    return out


def config_for(db: Session, detector: str) -> tuple[int, dict, str]:
    """(version, configuration, model_version string) an administrator selected; v1 unless changed on purpose."""
    m = get(detector)
    if not hasattr(m, "CONFIGS"):
        return 1, m.CONFIG, m.MODEL_VERSION
    v = setting(db, detector)["config_version"]
    return v, m.CONFIGS[v], m.MODEL_VERSIONS[v]


def validate_setting(detector: str, value: dict) -> dict:
    m = get(detector)
    allowed = ({"enabled", "vision_enabled"} | ({"min_score"} if hasattr(m, "DISPLAY_DEFAULT") else set())
               | ({"config_version"} if hasattr(m, "CONFIGS") else set()))
    if set(value) - allowed:
        raise ValueError(f"allowed keys: {', '.join(sorted(allowed))} (the detector configuration is fixed)")
    for k in ("enabled", "vision_enabled"):
        if not isinstance(value.get(k, False), bool):
            raise ValueError(f"{k} must be true or false")
    if value.get("vision_enabled"):
        raise ValueError("Gemma (the local vision model) is used only for the second-stage firearm verification (docs/23); detector descriptions are switched off")
    if value.get("enabled") and getattr(m, "LICENCE_KEY", None):
        from app import model_licences
        model_licences.require(m.LICENCE_KEY)      # production: refuse to switch on an uncleared model
    out = {"enabled": bool(value.get("enabled", False)), "vision_enabled": False}
    if hasattr(m, "DISPLAY_DEFAULT"):
        ms = value.get("min_score", m.DISPLAY_DEFAULT)
        lo, hi = m.DISPLAY_RANGE
        if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not lo <= ms <= hi:
            raise ValueError(f"min_score must be a number from {lo} to {hi} (detector scores are 0-1, not percentages)")
        out["min_score"] = round(float(ms), 3)
    if hasattr(m, "CONFIGS"):
        cv = value.get("config_version", 1)
        if isinstance(cv, bool) or cv not in m.CONFIGS:
            raise ValueError(f"config_version must be one of {sorted(m.CONFIGS)} (1 = the original configuration)")
        out["config_version"] = cv
    return out


def min_score(db: Session, detector: str) -> float | None:
    """The display threshold for detectors that have one (firearm); None means every episode is shown."""
    return setting(db, detector).get("min_score")


def run_threshold(db: Session, detector: str, run: DetectorRun | None) -> tuple[float | None, str]:
    """Roadmap Phase 2: the display threshold a run applied (frozen into its stats when it ran), so changing the
    setting later never changes what an earlier run shows. Only a run from before that was recorded falls back to
    the current setting, and the source says so."""
    frozen = (run.stats or {}).get("display_threshold_at_run") if run else None
    return (frozen, "run") if frozen is not None else (min_score(db, detector), "current_setting")


def shown(score: float | None, threshold: float | None) -> bool:
    return threshold is None or (score is not None and score >= threshold)


def config_hash(detector: str, config: dict | None = None, model_version: str | None = None) -> str:
    m = get(detector)
    return hashlib.sha256(json.dumps({"detector": detector, "config": config if config is not None else m.CONFIG,
                                      "version": model_version or m.MODEL_VERSION}, sort_keys=True).encode()).hexdigest()


def info(db: Session, detector: str) -> dict:
    m = get(detector)
    from app.services import analyst
    av = m.availability()
    vis = analyst.availability(db)
    return {"detector": detector, "job_type": m.JOB_TYPE, "title": m.TITLE, "summary": m.SUMMARY, "disclaimer": m.DISCLAIMER,
            "model_name": m.MODEL_NAME, "model_version": config_for(db, detector)[2], "config": config_for(db, detector)[1],
            "config_versions": {str(k): {"model_version": m.MODEL_VERSIONS[k], "config": c} for k, c in m.CONFIGS.items()}
            if hasattr(m, "CONFIGS") else None,
            "weights_sha256": av.get("weights_sha256"),
            "setting": setting(db, detector), "available": av["available"], "problems": av["problems"],
            "vision_available": vis["vision_available"], "vision_problem": vis["vision_problem"],
            "vision_model": vis["vision_model"]}


# ---------------------------------------------------------------- runs
def _runs(db: Session, detector: str, recording_id):
    return select(DetectorRun).where(DetectorRun.detector == detector, DetectorRun.recording_id == recording_id)


def active_run(db: Session, detector: str, recording_id) -> DetectorRun | None:
    return db.execute(_runs(db, detector, recording_id).where(DetectorRun.status.in_(["queued", "running"]))
                      ).scalars().first()


def latest_run(db: Session, detector: str, recording_id) -> DetectorRun | None:
    return db.execute(_runs(db, detector, recording_id).where(DetectorRun.status == "completed")
                      .order_by(DetectorRun.created_at.desc())).scalars().first()


def last_run(db: Session, detector: str, recording_id) -> DetectorRun | None:
    return db.execute(_runs(db, detector, recording_id).order_by(DetectorRun.created_at.desc())).scalars().first()


def create_run(db: Session, detector: str, rec: Recording, user: User) -> DetectorRun:
    from app import audit
    from app.services import jobs
    m = get(detector)
    _, cfg, mver = config_for(db, detector)          # the selected version is frozen into the run (reproducible)
    run = DetectorRun(detector=detector, case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id,
                      status="queued", model_name=m.MODEL_NAME, model_version=mver,
                      weights_sha256=m.availability().get("weights_sha256"), config=cfg,
                      config_hash=config_hash(detector, cfg, mver), evidence_sha256=rec.evidence.sha256, detections_count=0,
                      experimental=True, created_by=user.id)
    sp = db.begin_nested()      # roadmap Phase 3: a duplicate leaves no orphan run behind
    try:
        db.add(run)
        db.flush()
        job = jobs.enqueue(db, m.JOB_TYPE, {"run_id": str(run.id), "recording_id": str(rec.id), "detector": detector},
                           dedupe=jobs.dedupe_key(m.JOB_TYPE, rec.id),
                           case_id=rec.case_id, created_by=user.id, max_attempts=1)
        sp.commit()
    except jobs.DuplicateJob:
        sp.rollback()
        raise
    run.job_id = job.id
    audit.record(db, "experimental_detector.queued", actor=user, case_id=rec.case_id, object_type="recording",
                 object_id=rec.id, details={"detector": detector, "run_id": str(run.id)})
    return run


def maybe_queue(db: Session, rec: Recording, user_id) -> list[DetectorRun]:
    """After a recording is analysed: queue each detector that is switched on, available and not yet run."""
    out = []
    if user_id is None:
        return out
    for det, m in REGISTRY.items():
        if not setting(db, det)["enabled"] or active_run(db, det, rec.id) or latest_run(db, det, rec.id):
            continue
        if not m.availability()["available"]:
            continue
        out.append(create_run(db, det, rec, db.get(User, user_id)))
    return out


def run_job(db: Session, job: Job, heartbeat) -> dict:
    from app import audit, storage
    det = job.payload["detector"]
    m = get(det)
    if by_job_type(job.job_type) is not m:
        raise ValueError(f"job type {job.job_type} does not belong to detector {det}")
    run = db.get(DetectorRun, uuid.UUID(job.payload["run_id"]))
    if run is None or run.detector != det:
        raise ValueError("detector run not found")
    st = setting(db, det)
    if not st["enabled"]:
        run.status, run.message, run.finished_at = "cancelled", "the detector was switched off", utcnow()
        db.commit()
        return {"status": "cancelled"}
    run.status, run.started_at = "running", utcnow()
    db.commit()
    try:
        rec = db.get(Recording, run.recording_id)
        path = str(storage.path_for(rec.evidence.storage_key))
        # run with the configuration frozen into this run when it was created (v1 unless an administrator chose v2)
        episodes, stats = (m.detect(db, rec, path, heartbeat, cfg=run.config) if hasattr(m, "CONFIGS")
                           else m.detect(db, rec, path, heartbeat))
        vision_model, vision_problem = None, None
        if st["vision_enabled"] and episodes:
            from app.services import analyst
            av = analyst.availability(db)
            if av["vision_available"]:
                vision_model = av["vision_model"]
            else:
                vision_problem = av["vision_problem"] or "vision model not available"
        thr = st.get("min_score")
        for i, ep in enumerate(episodes, 1):
            vis = None
            if not shown(ep.get("score"), thr):
                pass                       # below the display threshold: stored for audit, not described
            elif vision_model:
                heartbeat(0.9 + 0.09 * i / len(episodes), f"local vision model: episode {i}/{len(episodes)}")
                try:
                    vis = {"evidence_status": "ai_suggested", "model": vision_model,
                           **describe(path, ep["frame_times"], ep.get("boxes"), m.VISION_PROMPT, m.VISION_KEYS, vision_model)}
                except Exception as e:  # noqa: BLE001 - descriptions are optional
                    vis = {"evidence_status": "insufficient", "problem": f"{type(e).__name__}: {e}"[:300]}
            elif st["vision_enabled"]:
                vis = {"evidence_status": "insufficient", "problem": vision_problem}
            db.add(DetectorDetection(run_id=run.id, detector=det, case_id=run.case_id, evidence_id=run.evidence_id,
                                     recording_id=run.recording_id, number=i, media_start=ep["start"], media_end=ep["end"],
                                     kind=ep["kind"], score=ep.get("score"), title=ep["title"],
                                     explanation=ep["explanation"], track_ids=ep["track_ids"], cues=ep["cues"],
                                     frame_times=ep["frame_times"], boxes=ep.get("boxes"), vision=vis))
        run.status, run.finished_at, run.detections_count = "completed", utcnow(), len(episodes)
        if thr is not None:
            stats = {**(stats or {}), "display_threshold_at_run": thr,
                     "below_display_threshold": sum(1 for ep in episodes if not shown(ep.get("score"), thr))}
        run.stats, run.vision_model = stats, (f"ollama:{vision_model}" if vision_model else None)
        audit.record(db, "experimental_detector.completed", case_id=run.case_id, object_type="recording",
                     object_id=run.recording_id, details={"detector": det, "run_id": str(run.id), "detections": len(episodes)})
        db.commit()
        from app.services import verification
        try:  # second-stage visual verification (docs/23): its own queue and worker; never fails this run
            if det in verification.DETECTOR_CATEGORY:          # firearm only
                verification.maybe_queue(db, rec, verification.DETECTOR_CATEGORY[det], run.created_by)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
        return {"detections": len(episodes), **(stats or {})}
    except Exception as e:
        db.rollback()
        run = db.get(DetectorRun, run.id)
        run.status, run.message, run.finished_at = "failed", f"{type(e).__name__}: {e}"[:1000], utcnow()
        db.commit()
        raise


# ---------------------------------------------------------------- local-only vision
def describe(path: str, times: list[float], boxes: dict | None, prompt: str, keys: tuple, model: str) -> dict:
    """Ask the LOCAL vision model (analyst's endpoint, local-host guard) to describe up to three stills."""
    import cv2

    from app.services import analyst
    url = analyst._ollama_url()
    analyst._local_only(url)
    cap = cv2.VideoCapture(path)
    imgs = []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, f = cap.read()
        if not ok:
            continue
        for b in (boxes or {}).get(f"{t:.1f}", []):
            colour = {"weapon": (40, 40, 230)}.get(b.get("role"), (255, 160, 60))
            cv2.rectangle(f, (int(b["x1"]), int(b["y1"])), (int(b["x2"]), int(b["y2"])), colour, 3)
        f = cv2.resize(f, (768, int(768 * f.shape[0] / f.shape[1])))
        imgs.append(base64.b64encode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 80])[1]).decode())
    cap.release()
    if not imgs:
        raise RuntimeError("could not read frames")
    body = {"model": model, "stream": False, "format": "json", "think": False, "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt, "images": imgs}]}
    t0 = time.monotonic()
    req = urllib.request.Request(url + "/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        out = json.loads(json.loads(r.read())["message"]["content"])
    return {**{k: out.get(k) for k in keys}, "seconds": round(time.monotonic() - t0, 1)}


# ---------------------------------------------------------------- read side and reviews
def _detections(db: Session, detector: str, run_id) -> list[DetectorDetection]:
    return list(db.execute(select(DetectorDetection).where(DetectorDetection.detector == detector,
                                                           DetectorDetection.run_id == run_id)
                           .order_by(DetectorDetection.number)).scalars())


def _reviews(db: Session, detector: str, detection_ids: list) -> dict:
    if not detection_ids:
        return {}
    rows = db.execute(select(DetectorReview).where(DetectorReview.detector == detector,
                                                   DetectorReview.detection_id.in_(detection_ids))
                      .order_by(DetectorReview.created_at)).scalars().all()
    out: dict = {}
    for r in rows:
        out.setdefault(r.detection_id, []).append(r)
    return out


def review_out(r: DetectorReview, db: Session) -> dict:
    u = db.get(User, r.created_by)
    return {"id": str(r.id), "detection_id": str(r.detection_id), "detector": r.detector, "decision": r.decision,
            "comment": r.comment, "supersedes_id": str(r.supersedes_id) if r.supersedes_id else None,
            "by": u.full_name if u else None, "at": r.created_at.isoformat()}


def _shown_cues(d: DetectorDetection) -> tuple[list, str]:
    """Lighting is a footage condition, not evidence for or against the detection: a reasonably lit scene is not listed
    as an unmet sign (and is not counted in "N of M signs met"). A dark scene is still listed, as a caveat. Display
    only: the stored cues, score and explanation are unchanged."""
    cues = d.cues or []
    shown = [c for c in cues if not (isinstance(c, dict) and c.get("key") == "dark" and not c.get("met"))]
    expl = d.explanation or ""
    if len(shown) < len(cues):                         # context cues (v2, measured but not signs) are never counted
        n_all = sum(1 for c in cues if not (isinstance(c, dict) and c.get("context")))
        n_shown = sum(1 for c in shown if not (isinstance(c, dict) and c.get("context")))
        expl = re.sub(rf"(\d+) of {n_all} signs met", rf"\1 of {n_shown} signs met", expl)
    return shown, expl


def detection_out(d: DetectorDetection, history: list, db: Session) -> dict:
    cur = history[-1] if history else None
    cues, expl = _shown_cues(d)
    return {"id": str(d.id), "detector": d.detector, "number": d.number, "start": d.media_start, "end": d.media_end,
            "duration": round(d.media_end - d.media_start, 1), "kind": d.kind, "score": d.score, "title": d.title,
            "explanation": expl, "track_ids": d.track_ids, "cues": cues, "frame_times": d.frame_times,
            "boxes": d.boxes, "vision": None,    # stored Gemma descriptions are kept but not shown (firearm verification only)
            "state": cur.decision if cur else "potential", "review": review_out(cur, db) if cur else None,
            "history": [review_out(r, db) for r in history]}


def run_out(r: DetectorRun | None) -> dict | None:
    if r is None:
        return None
    return {"id": str(r.id), "status": r.status, "message": r.message, "model_name": r.model_name,
            "model_version": r.model_version, "config_hash": r.config_hash, "vision_model": r.vision_model,
            "detections": r.detections_count, "stats": r.stats, "created_at": r.created_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None}


def overview(db: Session, detector: str, rec: Recording) -> dict:
    run, last, act = latest_run(db, detector, rec.id), last_run(db, detector, rec.id), active_run(db, detector, rec.id)
    dets = _detections(db, detector, run.id) if run else []
    revs = _reviews(db, detector, [d.id for d in dets])
    thr, thr_source = run_threshold(db, detector, run)
    # Below the display threshold and never reviewed: kept in the database for audit, not presented anywhere.
    hidden = [d for d in dets if not shown(d.score, thr) and not revs.get(d.id)]
    items = [detection_out(d, revs.get(d.id, []), db) for d in dets if d not in hidden]
    counts = {"identified": len(items), "awaiting_review": sum(i["state"] in ("potential", "under_review") for i in items),
              "confirmed": sum(i["state"] == "confirmed" for i in items),
              "rejected": sum(i["state"] == "rejected" for i in items)}
    return {**info(db, detector), "recording_id": str(rec.id), "duration_s": rec.duration_s, "run": run_out(run),
            "pending": run_out(act), "last_attempt": run_out(last), "counts": counts, "detections": items,
            "display_threshold": thr, "display_threshold_source": thr_source, "hidden_below_threshold": len(hidden)}


def add_review(db: Session, detector: str, detection_id, user: User, decision: str, comment: str | None,
               ip: str | None = None) -> DetectorReview:
    from app import audit
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
    d = db.get(DetectorDetection, detection_id)
    if d is None or d.detector != detector:
        raise LookupError("detection not found for this detector")
    prev = _reviews(db, detector, [d.id]).get(d.id, [])
    snap = {"title": d.title, "start": d.media_start, "end": d.media_end, "kind": d.kind, "score": d.score,
            "cues": d.cues, "run_id": str(d.run_id)}
    r = DetectorReview(detection_id=d.id, detector=detector, case_id=d.case_id, decision=decision,
                       comment=(comment or None), snapshot=snap, supersedes_id=prev[-1].id if prev else None,
                       created_by=user.id)
    db.add(r)
    db.flush()
    audit.record(db, "experimental_detector.reviewed", actor=user, ip=ip, case_id=d.case_id, object_type="detection",
                 object_id=d.id, details={"detector": detector, "decision": decision})
    return r
