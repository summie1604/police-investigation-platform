"""X3D-M fight detector (docs/18, docs/19): administrator switch, availability, run lifecycle, read-only comparison.

The platform's only fight detector. The model never runs in the platform's interpreter: a worker started with
PIP_WORKER_JOB_TYPES=x3d_analyse drives ai_engine/action/x3d_infer.py in the ISOLATED interpreter (.venv-x3d: the
original torch 2.14.1 / OpenCV 5.0.0 / pytorchvideo versions) and stores its JSON-line output in x3d_* tables, which
are never events and never modified. On by default (the user's decision, 2026-11-29); an administrator can switch
it off. The weights' licence is unresolved (docs/18 §2).

The configuration is the ORIGINAL hotel-demo pipeline and is deliberately NOT user-tunable.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Event, Job, Recording, SystemSetting, X3dPrediction, X3dRun, utcnow

SETTING_KEY = "experimental_x3d"
JOB_TYPE = "x3d_analyse"
EXPECTED_SHA256 = "5b8e4f95d3b7aa0d9df941f3fffbf07b8b35dac82ded4e994c60b91daa138a50"
MODEL_NAME = "X3D-M violence classifier"
MODEL_VERSION = "visionlab-ai x3d_m_best.pt (hotel-demo pipeline, commit 816db79)"
# The original pipeline, unchanged (FIGHT_* defaults of the hotel demo). Not tunable until labelled dev data exists.
CONFIG = {"num_frames": 32, "window_s": 4.0, "stride_s": 2.0, "sample_step_s": 0.125, "size": 224, "crop": "centre",
          "normalise": {"mean": 0.45, "std": 0.225}, "review_threshold": 0.7, "merge_s": 20.0}
PINNED = {"torch": "2.14.1", "opencv": "5.0.0"}
DISCLAIMER = ("Fight scores from the X3D-M detector. A score shows how strongly the detector reacted to footage; it is "
              "not proof that a fight happened and never a finding about any person. The detector has not yet been "
              "validated on independently labelled CCTV. Review the footage.")
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "ai_engine" / "action" / "x3d_infer.py"


def _abs(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else ROOT / q


def config_hash() -> str:
    return hashlib.sha256(json.dumps({"config": CONFIG, "weights": EXPECTED_SHA256}, sort_keys=True).encode()).hexdigest()


def setting(db: Session) -> dict:
    from app.services import fight_corroboration as fc
    row = db.get(SystemSetting, SETTING_KEY)
    v = row.value if row else {}
    cor = v.get("corroboration", "none")
    return {"enabled": bool(v.get("enabled", False)), "config": CONFIG,          # off until its licence is cleared
            # docs/25 phase 1: "none" = the original incident rule (default); otherwise a pre-registered candidate
            "corroboration": cor if cor == "none" or cor in fc.CANDIDATES else "none"}


def validate_setting(value: dict) -> dict:
    from app.services import fight_corroboration as fc
    if set(value) - {"enabled", "acknowledged_experimental", "corroboration"}:
        raise ValueError("allowed keys: enabled, acknowledged_experimental, corroboration (the X3D-M configuration is fixed)")
    if not isinstance(value.get("enabled", False), bool):
        raise ValueError("enabled must be true or false")
    cor = value.get("corroboration", "none")
    if cor != "none" and cor not in fc.CANDIDATES:
        raise ValueError(f"corroboration must be 'none' or one of: {', '.join(fc.CANDIDATES)}")
    if value.get("enabled"):
        from app import model_licences
        model_licences.require("x3d")       # production: refuse to switch on an uncleared model
    return {"enabled": bool(value.get("enabled", False)), "acknowledged_experimental": bool(value.get("acknowledged_experimental", False)),
            "corroboration": cor}


_lock = threading.Lock()
_cache: dict = {}


def availability() -> dict:
    """Weights present with the approved hash, isolated interpreter running the pinned versions, and (production)
    the licence cleared. The licence check is never cached: it depends on the environment, not on files."""
    from app import model_licences
    info = _file_availability()
    if lic := model_licences.problem("x3d"):
        info = {**info, "available": False, "problems": [*info["problems"], lic]}
    return info


def _file_availability() -> dict:
    s = get_settings()
    w, py = _abs(s.x3d_weights), _abs(s.x3d_python)
    key = tuple((str(p), p.stat().st_mtime_ns) if p.exists() else (str(p), None) for p in (w, py, SCRIPT))
    with _lock:
        if _cache.get("key") == key:
            return _cache["value"]
        info = {"model_name": MODEL_NAME, "model_version": MODEL_VERSION, "expected_sha256": EXPECTED_SHA256,
                "weights_present": w.is_file(), "isolated_python_present": py.exists(), "runtime": None}
        problems = []
        if not w.is_file():
            problems.append("weights file not found")
        else:
            h = hashlib.sha256()
            with open(w, "rb") as f:
                while chunk := f.read(1 << 20):
                    h.update(chunk)
            info["weights_sha256"] = h.hexdigest()
            if info["weights_sha256"] != EXPECTED_SHA256:
                problems.append("weights hash does not match the approved X3D-M checkpoint")
        if not py.exists():
            problems.append("isolated X3D-M environment not installed (requirements-x3d.lock.txt)")
        else:
            try:
                out = subprocess.run([str(py), "-I", "-B", "-c", "import torch, cv2, numpy, pytorchvideo, json;"
                                      "print(json.dumps({'torch': torch.__version__, 'opencv': cv2.__version__, "
                                      "'numpy': numpy.__version__}))"], capture_output=True, text=True, timeout=120)
                info["runtime"] = json.loads(out.stdout.strip().splitlines()[-1])
                for k, v in PINNED.items():
                    # compare the release; a local build tag ("2.14.1+cpu", "+cu121") names the CPU/GPU variant of it
                    if str(info["runtime"].get(k) or "").split("+")[0] != v:
                        problems.append(f"isolated environment has {k} {info['runtime'].get(k)}, pinned {v}")
            except Exception as e:  # noqa: BLE001
                problems.append(f"isolated environment does not start: {type(e).__name__}")
        info["available"], info["problems"] = not problems, problems
        _cache.update(key=key, value=info)
        return info


def active_run(db: Session, recording_id: uuid.UUID) -> X3dRun | None:
    return db.execute(select(X3dRun).where(X3dRun.recording_id == recording_id,
                                           X3dRun.status.in_(["queued", "running"]))).scalars().first()


def create_run(db: Session, rec: Recording, user) -> X3dRun:
    from app.services import jobs
    av = availability()
    run = X3dRun(case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id, model_name=MODEL_NAME,
                 model_version=MODEL_VERSION, weights_sha256=av.get("weights_sha256") or EXPECTED_SHA256,
                 runtime=av.get("runtime"), config=CONFIG, config_hash=config_hash(), evidence_sha256=rec.evidence.sha256,
                 status="queued", windows_scored=0, experimental=True, created_by=user.id,
                 # roadmap Phase 2: the corroboration rule in force now applies to this run for good
                 corroboration={"rule": setting(db)["corroboration"], "incidents": None, "frozen_at": None,
                                "backfilled": False})
    sp = db.begin_nested()      # roadmap Phase 3: a duplicate leaves no orphan run behind
    try:
        db.add(run)
        db.flush()
        job = jobs.enqueue(db, JOB_TYPE, {"run_id": str(run.id), "recording_id": str(rec.id)}, case_id=rec.case_id,
                           dedupe=jobs.dedupe_key(JOB_TYPE, rec.id),
                           created_by=user.id, max_attempts=1)
        sp.commit()
    except jobs.DuplicateJob:
        sp.rollback()
        raise
    run.job_id = job.id
    return run


# ---------------------------------------------------------------- worker side
def _command(video: Path) -> list[str]:
    s = get_settings()
    return [str(_abs(s.x3d_python)), "-I", "-B", "-W", "ignore", str(SCRIPT), "--weights", str(_abs(s.x3d_weights)),
            "--video", str(video), "--device", s.x3d_device]


def run_job(db: Session, job: Job, heartbeat) -> dict:
    from app import audit, storage
    run = db.get(X3dRun, uuid.UUID(job.payload["run_id"]))
    if run is None:
        raise ValueError("X3D-M run not found")

    def finish(status: str, message: str | None) -> None:
        r = db.get(X3dRun, run.id)
        r.status, r.message, r.finished_at = status, (message or "")[:2000] or None, utcnow()
        db.commit()

    if not setting(db)["enabled"]:
        finish("cancelled", "experimental X3D-M analysis was disabled by an administrator before this run started")
        return {"run_id": str(run.id), "status": "cancelled"}
    from app import model_licences
    if lic := model_licences.problem("x3d"):           # defence in depth: never run an uncleared model in production
        finish("failed", lic)
        return {"run_id": str(run.id), "status": "failed"}
    run.status, run.started_at = "running", utcnow()
    db.commit()
    rec = db.get(Recording, run.recording_id)
    src = storage.path_for(rec.evidence.storage_key)
    duration = rec.duration_s or 0
    t_wall = time.monotonic()
    proc = None
    try:
        proc = subprocess.Popen(_command(src), stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                text=True, cwd=str(ROOT))
        batch, scored, infer_ms, meta, error, done, cancelled = [], 0, 0.0, None, None, None, False
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg["type"] == "meta":
                meta = msg
                if msg.get("weights_sha256") != run.weights_sha256:
                    raise RuntimeError("isolated process loaded different weights than recorded for this run")
                r = db.get(X3dRun, run.id)
                r.runtime = {k: msg[k] for k in ("torch", "opencv", "numpy", "device")}
                db.commit()
            elif msg["type"] == "window":
                p = msg["p_violent"]
                batch.append(X3dPrediction(
                    run_id=run.id, case_id=run.case_id, evidence_id=run.evidence_id, recording_id=run.recording_id,
                    model_name=run.model_name, weights_sha256=run.weights_sha256, config_hash=run.config_hash,
                    window_index=msg["index"], window_start=msg["start"], window_end=msg["end"],
                    frame_start=msg["frame_start"], frame_end=msg["frame_end"], violent_score=p,
                    class_scores={"violent": p, "non-violent": msg["p_non_violent"]},
                    flagged=p >= CONFIG["review_threshold"], inference_ms=msg.get("ms"), experimental=True))
                scored, infer_ms = scored + 1, infer_ms + (msg.get("ms") or 0)
                if len(batch) >= 10:
                    _flush(db, run.id, batch, scored, infer_ms)
                    batch = []
                    frac = min(0.99, msg["end"] / duration) if duration else 0.5
                    if not heartbeat(frac, f"window {scored}"):
                        cancelled = True
                        proc.terminate()
                        break
            elif msg["type"] == "error":
                error = msg["error"]
            elif msg["type"] == "done":
                done = msg
        _flush(db, run.id, batch, scored, infer_ms)
        proc.wait(timeout=30)
        r = db.get(X3dRun, run.id)
        r.wall_seconds = round(time.monotonic() - t_wall, 2)
        db.commit()
        if cancelled:
            finish("cancelled", f"cancelled by user after {scored} window(s); those are kept and labelled")
            return {"run_id": str(run.id), "status": "cancelled", "windows_scored": scored}
        if error or proc.returncode != 0 or done is None:
            err = error or (proc.stderr.read()[-500:] if proc.stderr else "") or f"exit code {proc.returncode}"
            raise RuntimeError(f"isolated X3D-M process failed: {err}")
        finish("completed", f"{scored} window(s) scored on {meta.get('device') if meta else '?'}")
        try:  # freeze the corroboration measurements now if tracking has already finished
            from app.services import fight
            if fight.freeze_corroboration(db, db.get(X3dRun, run.id)):
                db.commit()
        except Exception:  # noqa: BLE001 - a missing freeze is retried after tracking; never fail the run over it
            db.rollback()
        from app.services import analyst
        try:  # the AI Detection Analyst follows automatically (its own job, its own worker)
            analyst.maybe_queue(db, rec, run.created_by)
            db.commit()
        except Exception:  # noqa: BLE001 - never let the follow-up fail the detector run
            db.rollback()
        audit.record(db, "experimental.x3d.completed", case_id=run.case_id, object_type="x3d_run", object_id=run.id,
                     details={"windows_scored": scored, "config_hash": run.config_hash, "runtime": meta and
                              {k: meta[k] for k in ("torch", "opencv", "device")}})
        db.commit()
        return {"run_id": str(run.id), "status": "completed", "windows_scored": scored}
    except Exception as exc:  # noqa: BLE001 - recorded; nothing outside x3d_* tables is touched
        if proc and proc.poll() is None:
            proc.kill()
        db.rollback()
        finish("failed", f"{type(exc).__name__}: {exc}")
        audit.record(db, "experimental.x3d.failed", case_id=run.case_id, object_type="x3d_run", object_id=run.id,
                     outcome="failure", details={"error": f"{type(exc).__name__}: {exc}"[:500]})
        db.commit()
        raise ValueError(f"X3D-M run failed: {exc}") from exc


def _flush(db: Session, run_id, batch, scored, infer_ms) -> None:
    db.add_all(batch)
    r = db.get(X3dRun, run_id)
    r.windows_scored, r.inference_seconds = scored, round(infer_ms / 1000, 3)
    db.commit()


# ---------------------------------------------------------------- read side
def episodes(preds: list[X3dPrediction], threshold: float | None = None, merge_s: float | None = None) -> list[dict]:
    """The original alert grouping: windows ≥ threshold (0.7); a positive within merge_s (20 s) of the open episode's
    last positive extends it. Viewer/evaluation aid only; never stored, never an event."""
    thr = CONFIG["review_threshold"] if threshold is None else threshold
    gap = CONFIG["merge_s"] if merge_s is None else merge_s
    return original_episodes([(p.window_start, p.window_end, p.violent_score) for p in preds], thr, gap)


def original_episodes(windows: list[tuple[float, float, float]], threshold: float = 0.7, merge_s: float = 20.0) -> list[dict]:
    """Exactly FightMonitor's rule (hotel commit 816db79, fight_detection.py:335): a positive window extends the open
    episode when its END is within merge_s of the episode's last positive END; otherwise it opens a new one."""
    out: list[dict] = []
    for start, end, score in sorted(windows, key=lambda w: w[1]):
        if score < threshold:
            continue
        if out and end - out[-1]["end"] <= merge_s:
            e = out[-1]
            e["end"], e["windows"] = end, e["windows"] + 1
            if score > e["peak"]:
                e["peak"], e["peak_start"] = score, start
        else:
            out.append({"start": start, "end": end, "peak": score, "peak_start": start, "windows": 1})
    return out


def comparison(db: Session, run: X3dRun, threshold: float | None, merge_s: float | None) -> dict:
    preds = db.execute(select(X3dPrediction).where(X3dPrediction.run_id == run.id)).scalars().all()
    eps = episodes(preds, threshold, merge_s)
    evs = db.execute(select(Event).where(Event.recording_id == run.recording_id)).scalars().all()
    rule = [e for e in evs if e.event_type == "altercation" and e.detection_method != "manual"]
    human = [e for e in evs if e.detection_method == "manual" or e.review_status != "pending"]

    def ev(e: Event) -> dict:
        return {"id": str(e.id), "type": e.event_type, "start": e.media_start, "end": e.media_end,
                "method": e.detection_method, "certainty": e.certainty, "review_status": e.review_status}

    def ov(a0, a1, b0, b1):
        return b0 is not None and a0 < (b1 if b1 is not None else b0 + 0.001) and a1 > b0

    for e in eps:
        e["overlaps_rule_based"] = [str(x.id) for x in rule if ov(e["start"], e["end"], x.media_start, x.media_end)]
        e["overlaps_investigator"] = [str(x.id) for x in human if ov(e["start"], e["end"], x.media_start, x.media_end)]
    return {"disclaimer": "Investigative comparison only. Overlap is not accuracy: no labelled ground truth is involved.",
            "aggregation": {"threshold": threshold if threshold is not None else CONFIG["review_threshold"],
                            "merge_s": merge_s if merge_s is not None else CONFIG["merge_s"],
                            "note": "defaults are the original hotel-demo alert rule; not a validated operating point"},
            "x3d_episodes": eps, "rule_based_altercation_events": [ev(e) for e in rule],
            "investigator_events": [ev(e) for e in human]}


def maybe_queue(db: Session, rec: Recording, user_id) -> X3dRun | None:
    """Queue X3D-M for a newly analysed recording when switched on, available and not yet run."""
    if user_id is None or not setting(db)["enabled"] or active_run(db, rec.id):
        return None
    if db.execute(select(X3dRun).where(X3dRun.recording_id == rec.id, X3dRun.status == "completed")).first():
        return None
    if not availability()["available"]:
        return None
    from app.models import User
    return create_run(db, rec, db.get(User, user_id))
