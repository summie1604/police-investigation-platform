"""Camera registry, connection probing, live viewing tokens, recording and analysis control."""

from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import Camera, CaseCamera, CaseMember, GlobalRole, Job, User, utcnow
from app.schemas import CameraAnalyseIn, CameraIn, CameraOut, CameraRecordIn, CameraUpdate, JobOut
from app.security.deps import AuthContext, check_case_access, require_password_current, require_role
from app.services import cameras as cam_svc
from app.services import jobs

router = APIRouter(prefix="/api", tags=["cameras"])


def _out(c: Camera) -> CameraOut:
    o = CameraOut.model_validate(c)
    url = cam_svc.decrypt_url(c.rtsp_url_encrypted)
    o.has_stream_url, o.rtsp_url_redacted = bool(url), cam_svc.redact(url)
    return o


def _can_use_camera(db: Session, user: User, cam: Camera) -> bool:
    """Admins manage cameras; other users may operate a camera linked to a case they work on."""
    if user.role == GlobalRole.admin.value:
        return True
    linked = db.execute(select(CaseCamera.case_id).join(CaseMember, CaseMember.case_id == CaseCamera.case_id)
                        .where(CaseCamera.camera_id == cam.id, CaseMember.user_id == user.id)).first()
    return linked is not None


def _get(db: Session, auth: AuthContext, camera_id: uuid.UUID) -> Camera:
    cam = db.get(Camera, camera_id)
    if not cam or not _can_use_camera(db, auth.user, cam):
        raise HTTPException(404, "Not found")
    return cam


@router.get("/cameras", response_model=list[CameraOut])
def list_cameras(auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    rows = db.execute(select(Camera).order_by(Camera.name)).scalars()
    return [_out(c) for c in rows if _can_use_camera(db, auth.user, c)]


@router.get("/cameras/registry", response_model=list[CameraOut])
def registry(auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """All registered cameras (names/locations only) so investigators can link one to a case."""
    out = []
    for c in db.execute(select(Camera).order_by(Camera.name)).scalars():
        o = _out(c)
        o.rtsp_url_redacted, o.stream_info, o.last_error = None, None, None
        out.append(o)
    return out


@router.post("/cameras", response_model=CameraOut, status_code=201)
def create_camera(body: CameraIn, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    if auth.user.role not in ("admin", "investigator", "supervisor"):
        raise HTTPException(403, "Insufficient role")
    cam = Camera(name=body.name, location=body.location, description=body.description, clock_note=body.clock_note,
                 rtsp_url_encrypted=cam_svc.encrypt_url(body.rtsp_url), stream_path=f"cam-{secrets.token_hex(6)}",
                 created_by=auth.user.id)
    db.add(cam)
    db.flush()
    audit.record(db, "camera.create", actor=auth.user, object_type="camera", object_id=cam.id, ip=auth.ip,
                 details={"name": cam.name, "url": cam_svc.redact(body.rtsp_url)})
    db.commit()
    code, msg = cam_svc.sync_path(cam.stream_path, body.rtsp_url)
    return _out(cam)


@router.patch("/cameras/{camera_id}", response_model=CameraOut)
def update_camera(camera_id: uuid.UUID, body: CameraUpdate, auth: AuthContext = Depends(require_role(GlobalRole.admin)),
                  db: Session = Depends(get_db)):
    cam = _get(db, auth, camera_id)
    changes = body.model_dump(exclude_unset=True)
    if "rtsp_url" in changes:
        url = changes.pop("rtsp_url")
        if url and not url.lower().startswith(("rtsp://", "rtsps://")):
            raise HTTPException(422, "camera URL must be rtsp:// or rtsps://")
        cam.rtsp_url_encrypted = cam_svc.encrypt_url(url)
        cam_svc.sync_path(cam.stream_path, url)
        changes["rtsp_url"] = cam_svc.redact(url)
    for k, v in changes.items():
        if k != "rtsp_url":
            setattr(cam, k, v)
    audit.record(db, "camera.update", actor=auth.user, object_type="camera", object_id=cam.id, ip=auth.ip, details=changes)
    db.commit()
    return _out(cam)


@router.post("/cameras/{camera_id}/probe", response_model=CameraOut)
def probe(camera_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """Connect to the RTSP stream, read one frame, disconnect. Updates connection status."""
    cam = _get(db, auth, camera_id)
    if not cam.rtsp_url_encrypted:
        raise HTTPException(409, "Camera has no stream URL")
    result = cam_svc.probe_rtsp(cam_svc.source_url(cam))
    cam.status = "online" if result["ok"] else "offline"
    cam.last_checked_at, cam.last_error = utcnow(), result.get("error")
    cam.stream_info = result if result["ok"] else cam.stream_info
    audit.record(db, "camera.probe", actor=auth.user, object_type="camera", object_id=cam.id, ip=auth.ip,
                 outcome="success" if result["ok"] else "failure", details=result)
    db.commit()
    return _out(cam)


@router.post("/cameras/{camera_id}/live-token")
def live_token(camera_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    cam = _get(db, auth, camera_id)
    token, exp = cam_svc.issue_live_token(str(auth.user.id), cam.stream_path)
    audit.record(db, "camera.live_view", actor=auth.user, object_type="camera", object_id=cam.id, ip=auth.ip)
    db.commit()
    from app.config import get_settings
    base = get_settings().mediamtx_public_base.rstrip("/")
    return {"token": token, "expires_at": exp, "webrtc_url": f"{base}/{cam.stream_path}/whep?token={token}",
            "hls_url": f"{base}-hls/{cam.stream_path}/index.m3u8?token={token}", "stream_path": cam.stream_path}


@router.post("/mediamtx/auth")
async def mediamtx_auth(request: Request, db: Session = Depends(get_db)):
    """HTTP auth hook called by MediaMTX for every read/publish/API request (authMethod: http).

    200 = allow, 401 = deny. Browsers get read access only with a valid short-lived token for the exact path.
    """
    body = await request.json()
    action, path, query = body.get("action"), body.get("path") or "", body.get("query") or ""
    user, pw = cam_svc.internal_credentials()
    if body.get("user") == user and secrets.compare_digest(body.get("password") or "", pw):
        return {"ok": True}  # worker/back-end internal access
    if action in ("read", "playback"):
        token = next((v for k, v in (p.split("=", 1) for p in query.split("&") if "=" in p) if k == "token"), "")
        uid = cam_svc.verify_live_token(token, path) if token else None
        if uid and db.get(User, uuid.UUID(uid)) and db.get(User, uuid.UUID(uid)).is_active:
            return {"ok": True}
    raise HTTPException(401, "denied")


def _start_job(db: Session, auth: AuthContext, cam: Camera, case_id: uuid.UUID, job_type: str, payload: dict) -> Job:
    check_case_access(db, auth.user, case_id, "edit")
    if not db.execute(select(CaseCamera).where(CaseCamera.case_id == case_id, CaseCamera.camera_id == cam.id)).first():
        db.add(CaseCamera(case_id=case_id, camera_id=cam.id, linked_by=auth.user.id))
    if jobs.active_job_for(db, job_type, "camera_id", str(cam.id)):
        raise HTTPException(409, f"{job_type.replace('_', ' ')} already active for this camera")
    return jobs.enqueue(db, job_type, {"camera_id": str(cam.id), "case_id": str(case_id), "user_id": str(auth.user.id),
                                       **payload}, case_id=case_id, created_by=auth.user.id, max_attempts=1,
                        dedupe=jobs.dedupe_key(job_type, cam.id))


@router.post("/cameras/{camera_id}/recording/start", response_model=JobOut, status_code=202)
def start_recording(camera_id: uuid.UUID, body: CameraRecordIn, auth: AuthContext = Depends(require_password_current),
                    db: Session = Depends(get_db)):
    cam = db.get(Camera, camera_id)
    if not cam:
        raise HTTPException(404, "Not found")
    job = _start_job(db, auth, cam, body.case_id, "record_camera",
                     {"duration_s": body.duration_s, "authorisation": body.authorisation})
    audit.record(db, "camera.recording.start", actor=auth.user, case_id=body.case_id, object_type="camera",
                 object_id=cam.id, ip=auth.ip, details={"duration_s": body.duration_s, "authorisation": body.authorisation})
    db.commit()
    return job


@router.post("/cameras/{camera_id}/analysis/start", response_model=JobOut, status_code=202)
def start_analysis(camera_id: uuid.UUID, body: CameraAnalyseIn, auth: AuthContext = Depends(require_password_current),
                   db: Session = Depends(get_db)):
    cam = db.get(Camera, camera_id)
    if not cam:
        raise HTTPException(404, "Not found")
    job = _start_job(db, auth, cam, body.case_id, "analyse_camera", {"duration_s": body.duration_s})
    audit.record(db, "camera.analysis.start", actor=auth.user, case_id=body.case_id, object_type="camera",
                 object_id=cam.id, ip=auth.ip, details={"duration_s": body.duration_s})
    db.commit()
    return job


@router.post("/cameras/{camera_id}/{operation}/stop")
def stop(camera_id: uuid.UUID, operation: str, auth: AuthContext = Depends(require_password_current),
         db: Session = Depends(get_db)):
    job_type = {"recording": "record_camera", "analysis": "analyse_camera"}.get(operation)
    if not job_type:
        raise HTTPException(404, "Not found")
    cam = _get(db, auth, camera_id)
    job = jobs.active_job_for(db, job_type, "camera_id", str(cam.id))
    if not job:
        raise HTTPException(409, f"No active {operation}")
    check_case_access(db, auth.user, job.case_id, "edit")
    if job.status == "queued":
        jobs.finish(db, job, jobs.JobStatus.cancelled, "stopped before start")
    else:
        job.cancel_requested = True
    audit.record(db, f"camera.{operation}.stop", actor=auth.user, case_id=job.case_id, object_type="camera",
                 object_id=cam.id, ip=auth.ip)
    db.commit()
    return {"ok": True, "job_id": str(job.id)}
