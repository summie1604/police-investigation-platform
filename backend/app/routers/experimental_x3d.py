"""EXPERIMENTAL X3D-M API (docs/18). Mirrors the MoViNet experimental API; separate routes, tables and setting.
Every response carries `experimental: true` and the disclaimer. Nothing here creates, edits or reviews events."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import Job, Recording, X3dPrediction, X3dRun
from app.routers.common import load
from app.security.deps import AuthContext, check_case_access, require_password_current
from app.services import experimental_x3d as x3d
from app.services import jobs

router = APIRouter(prefix="/api", tags=["experimental"])


def _run_out(r: X3dRun, job: Job | None = None) -> dict:
    return {"id": str(r.id), "experimental": True, "detector": "x3d_m", "status": r.status, "message": r.message,
            "case_id": str(r.case_id), "evidence_id": str(r.evidence_id), "recording_id": str(r.recording_id),
            "job_id": str(r.job_id) if r.job_id else None,
            "job_progress": job.progress if job else None, "job_message": job.message if job else None,
            "model_name": r.model_name, "model_version": r.model_version, "weights_sha256": r.weights_sha256,
            "runtime": r.runtime, "config": r.config, "config_hash": r.config_hash, "evidence_sha256": r.evidence_sha256,
            "windows_scored": r.windows_scored, "inference_seconds": r.inference_seconds, "wall_seconds": r.wall_seconds,
            "inference_windows_per_s": round(r.windows_scored / r.inference_seconds, 2) if r.inference_seconds else None,
            "created_at": r.created_at, "started_at": r.started_at, "finished_at": r.finished_at,
            "disclaimer": x3d.DISCLAIMER}


def _pred_out(p: X3dPrediction) -> dict:
    return {"id": str(p.id), "experimental": True, "run_id": str(p.run_id), "case_id": str(p.case_id),
            "evidence_id": str(p.evidence_id), "model_name": p.model_name, "weights_sha256": p.weights_sha256,
            "config_hash": p.config_hash, "window_index": p.window_index, "window_start": p.window_start,
            "window_end": p.window_end, "frame_start": p.frame_start, "frame_end": p.frame_end,
            "violent_score": p.violent_score, "class_scores": p.class_scores, "flagged_for_review": p.flagged,
            "inference_ms": p.inference_ms, "processed_at": p.processed_at}


def _get_run(db: Session, auth: AuthContext, run_id: uuid.UUID, capability: str = "view") -> X3dRun:
    run = db.get(X3dRun, run_id)
    if run is None:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, run.case_id, capability)
    return run


@router.get("/experimental/x3d/status")
def status(auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    s, av = x3d.setting(db), x3d.availability()
    return {"experimental": True, "enabled": s["enabled"], "available": av["available"], "problems": av["problems"],
            "model_name": av["model_name"], "model_version": av["model_version"],
            "weights_sha256": av.get("weights_sha256"), "runtime": av.get("runtime"), "config": x3d.CONFIG,
            "disclaimer": x3d.DISCLAIMER,
            "requires_experimental_worker": "runs execute only on a worker started with PIP_WORKER_JOB_TYPES=x3d_analyse"}


def _start(db: Session, auth: AuthContext, rec: Recording) -> X3dRun:
    if not x3d.setting(db)["enabled"]:
        raise HTTPException(403, "Experimental X3D-M analysis is disabled by the administrator")
    av = x3d.availability()
    if not av["available"]:
        raise HTTPException(409, "X3D-M is not available on this server: " + "; ".join(av["problems"]))
    if rec.evidence.processing_status == "invalid":
        raise HTTPException(409, "Evidence is not decodable video")
    if x3d.active_run(db, rec.id):
        raise HTTPException(409, "An X3D-M run is already queued or running for this recording")
    run = x3d.create_run(db, rec, auth.user)
    audit.record(db, "experimental.x3d.requested", actor=auth.user, case_id=rec.case_id, object_type="x3d_run",
                 object_id=run.id, ip=auth.ip, details={"recording_id": str(rec.id), "config_hash": run.config_hash})
    db.commit()
    return run


@router.post("/recordings/{recording_id}/experimental/x3d", status_code=202)
def start(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """The configuration is fixed (original pipeline); no settings are accepted."""
    return _run_out(_start(db, auth, load(db, auth, "recording", recording_id, "edit")))


@router.get("/recordings/{recording_id}/experimental/x3d/runs")
def runs(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    load(db, auth, "recording", recording_id, "view")
    rows = db.execute(select(X3dRun).where(X3dRun.recording_id == recording_id).order_by(X3dRun.created_at.desc())).scalars().all()
    return [_run_out(r, db.get(Job, r.job_id) if r.job_id else None) for r in rows]


@router.get("/experimental/x3d/runs/{run_id}")
def run_detail(run_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    run = _get_run(db, auth, run_id)
    preds = db.execute(select(X3dPrediction).where(X3dPrediction.run_id == run.id)
                       .order_by(X3dPrediction.window_start)).scalars().all()
    return {**_run_out(run, db.get(Job, run.job_id) if run.job_id else None), "predictions": [_pred_out(p) for p in preds]}


@router.post("/experimental/x3d/runs/{run_id}/cancel")
def cancel(run_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    run = _get_run(db, auth, run_id, "edit")
    if run.status not in ("queued", "running"):
        raise HTTPException(409, f"Run is {run.status}")
    job = db.get(Job, run.job_id) if run.job_id else None
    if run.status == "queued" and job and job.status == "queued":
        jobs.finish(db, job, jobs.JobStatus.cancelled, "cancelled before start")
        run.status, run.message = "cancelled", "cancelled before start"
    elif job:
        job.cancel_requested = True
    audit.record(db, "experimental.x3d.cancel", actor=auth.user, case_id=run.case_id, object_type="x3d_run",
                 object_id=run.id, ip=auth.ip)
    db.commit()
    return {"ok": True, "status": run.status}


@router.post("/experimental/x3d/runs/{run_id}/retry", status_code=202)
def retry(run_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """A NEW run; the previous run and its predictions stay as they are."""
    old = _get_run(db, auth, run_id, "edit")
    if old.status in ("queued", "running"):
        raise HTTPException(409, "Run is still active")
    return _run_out(_start(db, auth, db.get(Recording, old.recording_id)))


@router.get("/experimental/x3d/runs/{run_id}/comparison")
def compare(run_id: uuid.UUID, threshold: float | None = Query(None, ge=0, le=1), merge_s: float | None = Query(None, ge=0, le=120),
            auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    run = _get_run(db, auth, run_id)
    return {"experimental": True, "run_id": str(run.id), **x3d.comparison(db, run, threshold, merge_s)}
