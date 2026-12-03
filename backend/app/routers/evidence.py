"""Evidence endpoints. Originals are only ever streamed out after an access check + custody entry."""

from __future__ import annotations

import uuid
from datetime import datetime
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import (CustodyEvent, DerivedClip, EvidenceItem, Recording, TimestampCorrection, User, utcnow)
from app.routers.common import evidence_out, load, range_response, recording_out
from app.schemas import (ClipIn, ClipOut, CorrectionIn, CustodyOut, EvidenceMetadataIn, EvidenceOut, RecordingOut,
                         TransferIn)
from app.security.deps import AuthContext, check_case_access, require_password_current
from app.services import evidence as ev_svc
from app.services import jobs

router = APIRouter(prefix="/api", tags=["evidence"])


@router.post("/cases/{case_id}/evidence", response_model=EvidenceOut, status_code=201)
async def upload(case_id: uuid.UUID, request: Request, x_filename: str = Header(..., max_length=1024),
                 description: str | None = Query(None, max_length=5000),
                 source_description: str | None = Query(None, max_length=500),
                 camera_id: uuid.UUID | None = None, camera_label: str | None = Query(None, max_length=200),
                 auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """Raw streaming upload: body = file bytes, `X-Filename` = URL-encoded original filename.

    Streaming the body directly (rather than multipart) lets multi-GB CCTV exports be hashed and stored
    in one pass without a second temporary copy.
    """
    check_case_access(db, auth.user, case_id, "edit")
    from app.models import Case
    case = db.get(Case, case_id)
    ev = await ev_svc.ingest_upload(db, case, auth.user, unquote(x_filename), request.stream(),
                                    description=description, source_description=source_description,
                                    camera_id=camera_id, camera_label=camera_label, ip=auth.ip)
    db.refresh(ev)
    from app.services import investigation_overview as io
    if io.auto_setting(db)["enabled"] and ev.recording is not None and ev.processing_status == "ready":
        try:  # docs/21: one upload starts every enabled capability (never fails the upload itself)
            io.start(db, ev.recording, auth.user)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
        db.refresh(ev)
    return evidence_out(ev)


@router.get("/cases/{case_id}/evidence", response_model=list[EvidenceOut])
def list_evidence(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    rows = db.execute(select(EvidenceItem).where(EvidenceItem.case_id == case_id)
                      .order_by(EvidenceItem.evidence_number)).scalars().all()
    return [evidence_out(e) for e in rows]


@router.get("/evidence")
def evidence_library(q: str | None = None, kind: str | None = None, auth: AuthContext = Depends(require_password_current),
                     db: Session = Depends(get_db)):
    """Evidence across every case the user is a member of (never other cases)."""
    from sqlalchemy import func

    from app.models import Case, CaseMember
    stmt = (select(EvidenceItem, Case.case_number, Case.title).join(Case, Case.id == EvidenceItem.case_id)
            .join(CaseMember, CaseMember.case_id == Case.id).where(CaseMember.user_id == auth.user.id))
    if kind:
        stmt = stmt.where(EvidenceItem.kind == kind)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(EvidenceItem.original_filename).like(like) |
                          func.lower(EvidenceItem.evidence_number).like(like) | EvidenceItem.sha256.like(like))
    rows = db.execute(stmt.order_by(EvidenceItem.uploaded_at.desc()).limit(500)).all()
    return [{**evidence_out(e).model_dump(mode="json"), "case_number": n, "case_title": t} for e, n, t in rows]


@router.get("/evidence/{evidence_id}", response_model=EvidenceOut)
def get_evidence(evidence_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                 db: Session = Depends(get_db)):
    return evidence_out(load(db, auth, "evidence", evidence_id))


@router.get("/evidence/{evidence_id}/content")
def content(evidence_id: uuid.UUID, request: Request, download: bool = False,
            auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    ev = load(db, auth, "evidence", evidence_id)
    # Log once per playback session, not once per Range chunk.
    rng = request.headers.get("range", "")
    if download or not rng or rng.startswith("bytes=0-"):
        ev_svc.custody(db, ev, "downloaded" if download else "viewed", auth.user, None, {"ip": auth.ip})
        audit.record(db, "evidence.download" if download else "evidence.view", actor=auth.user, case_id=ev.case_id,
                     object_type="evidence", object_id=ev.id, ip=auth.ip)
        db.commit()
    return range_response(request, ev.storage_key, ev.mime_type or "application/octet-stream",
                          ev.original_filename, attachment=download or ev.kind not in ("video", "image"))


@router.get("/recordings/{recording_id}/playback")
def playback(recording_id: uuid.UUID, request: Request, auth: AuthContext = Depends(require_password_current),
             db: Session = Depends(get_db)):
    """Browser-playable video: the original if it is already H.264/MP4, else the derived proxy."""
    rec = load(db, auth, "recording", recording_id)
    ev = rec.evidence
    if rec.playback_status == "original":
        key, mime = ev.storage_key, "video/mp4"
    elif rec.playback_status == "ready" and rec.playback_key:
        key, mime = rec.playback_key, "video/mp4"
    else:
        raise HTTPException(409, f"Playback copy not available (status: {rec.playback_status})")
    rng = request.headers.get("range", "")
    if not rng or rng.startswith("bytes=0-"):
        ev_svc.custody(db, ev, "viewed", auth.user, None, {"via": "playback", "ip": auth.ip})
        db.commit()
    return range_response(request, key, mime)


@router.post("/evidence/{evidence_id}/verify")
def verify(evidence_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    ev = load(db, auth, "evidence", evidence_id, "review")
    return ev_svc.verify_integrity(db, ev, auth.user, auth.ip)


@router.get("/evidence/{evidence_id}/custody", response_model=list[CustodyOut])
def custody_log(evidence_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                db: Session = Depends(get_db)):
    load(db, auth, "evidence", evidence_id)
    return db.execute(select(CustodyEvent).where(CustodyEvent.evidence_id == evidence_id)
                      .order_by(CustodyEvent.at)).scalars().all()


@router.post("/evidence/{evidence_id}/transfer")
def transfer(evidence_id: uuid.UUID, body: TransferIn, auth: AuthContext = Depends(require_password_current),
             db: Session = Depends(get_db)):
    ev = load(db, auth, "evidence", evidence_id, "edit")
    if not body.to_user_id and not body.to_external:
        raise HTTPException(422, "Specify a receiving user or an external recipient")
    to_user = db.get(User, body.to_user_id) if body.to_user_id else None
    if body.to_user_id and not to_user:
        raise HTTPException(404, "Receiving user not found")
    observed = ev_svc.storage.sha256_of(ev.storage_key)
    details = {"from_user_id": str(ev.current_custodian_id) if ev.current_custodian_id else None,
               "to_user_id": str(to_user.id) if to_user else None, "to_external": body.to_external,
               "purpose": body.purpose, "hash_matches": observed == ev.sha256}
    if to_user:
        ev.current_custodian_id = to_user.id
    ev_svc.custody(db, ev, "transferred", auth.user, observed, details)
    audit.record(db, "evidence.transfer", actor=auth.user, case_id=ev.case_id, object_type="evidence", object_id=ev.id,
                 ip=auth.ip, details=details)
    db.commit()
    return {"ok": True, **details, "sha256_at_transfer": observed}


@router.patch("/evidence/{evidence_id}/metadata", response_model=EvidenceOut)
def update_metadata(evidence_id: uuid.UUID, body: EvidenceMetadataIn, auth: AuthContext = Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """Descriptive metadata only. The file, hash, size and original filename can never be changed."""
    ev = load(db, auth, "evidence", evidence_id, "edit")
    changes = body.model_dump(exclude_unset=True)
    before = {}
    for k in ("description", "source_description"):
        if k in changes:
            before[k], _ = getattr(ev, k), setattr(ev, k, changes[k])
    rec: Recording | None = ev.recording
    if rec is not None:
        if "camera_id" in changes:
            before["camera_id"], rec.camera_id = str(rec.camera_id), changes["camera_id"]
            ev.source_camera_id = changes["camera_id"]
        if "camera_label" in changes:
            before["camera_label"], rec.camera_label = rec.camera_label, changes["camera_label"]
        if "reported_start" in changes:
            if rec.start_locked and rec.reported_start is not None:
                raise HTTPException(409, "Recording start time is locked once set and analysed; record a timestamp "
                                         "correction instead so the original value is preserved")
            before["reported_start"] = rec.reported_start.isoformat() if rec.reported_start else None
            rec.reported_start, rec.start_source = changes["reported_start"], "investigator"
            rec.start_set_by, rec.start_set_at, rec.start_locked = auth.user.id, utcnow(), True
    elif {"camera_id", "camera_label", "reported_start"} & changes.keys():
        raise HTTPException(400, "Camera and recording time apply to video evidence only")
    ev_svc.custody(db, ev, "metadata_updated", auth.user, None,
                   {"before": before, "after": {k: str(v) for k, v in changes.items()}})
    audit.record(db, "evidence.metadata", actor=auth.user, case_id=ev.case_id, object_type="evidence", object_id=ev.id,
                 ip=auth.ip, details={"before": before, "after": {k: str(v) for k, v in changes.items()}})
    db.commit()
    db.refresh(ev)
    return evidence_out(ev)


# ---------------------------------------------------------------- recordings: time corrections
@router.get("/recordings/{recording_id}", response_model=RecordingOut)
def get_recording(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                  db: Session = Depends(get_db)):
    return recording_out(load(db, auth, "recording", recording_id))


@router.get("/recordings/{recording_id}/timestamp-corrections")
def corrections(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                db: Session = Depends(get_db)):
    rec = load(db, auth, "recording", recording_id)
    return [{"id": c.id, "offset_seconds": c.offset_seconds, "reason": c.reason, "basis": c.basis, "status": c.status,
             "created_by": c.created_by, "created_at": c.created_at, "revoked_at": c.revoked_at} for c in rec.corrections]


@router.post("/recordings/{recording_id}/timestamp-corrections", status_code=201)
def add_correction(recording_id: uuid.UUID, body: CorrectionIn, auth: AuthContext = Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """Record an investigator-approved clock offset. The original reported time is preserved."""
    rec = load(db, auth, "recording", recording_id, "edit")
    if rec.reported_start is None:
        raise HTTPException(409, "Set the recording's reported start time before applying a clock correction")
    c = TimestampCorrection(recording_id=rec.id, case_id=rec.case_id, offset_seconds=body.offset_seconds,
                            reason=body.reason, basis=body.basis, created_by=auth.user.id)
    db.add(c)
    db.flush()
    audit.record(db, "recording.timestamp_correction", actor=auth.user, case_id=rec.case_id, object_type="recording",
                 object_id=rec.id, ip=auth.ip, details={"offset_seconds": body.offset_seconds, "reason": body.reason})
    db.commit()
    return {"id": c.id, "offset_seconds": c.offset_seconds, "status": c.status}


@router.post("/timestamp-corrections/{correction_id}/revoke")
def revoke_correction(correction_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                      db: Session = Depends(get_db)):
    c = db.get(TimestampCorrection, correction_id)
    if not c:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, c.case_id, "edit")
    c.status, c.revoked_by, c.revoked_at = "revoked", auth.user.id, utcnow()
    audit.record(db, "recording.timestamp_correction.revoke", actor=auth.user, case_id=c.case_id,
                 object_type="timestamp_correction", object_id=c.id, ip=auth.ip)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- derived clips
@router.post("/evidence/{evidence_id}/clips", response_model=ClipOut, status_code=202)
def create_clip(evidence_id: uuid.UUID, body: ClipIn, auth: AuthContext = Depends(require_password_current),
                db: Session = Depends(get_db)):
    ev = load(db, auth, "evidence", evidence_id, "edit")
    if ev.recording is None:
        raise HTTPException(400, "Clips can only be extracted from video evidence")
    dur = ev.recording.duration_s or 0
    if body.media_end <= body.media_start or (dur and body.media_start >= dur):
        raise HTTPException(422, "Invalid clip range")
    end = min(body.media_end, dur) if dur else body.media_end
    clip = DerivedClip(case_id=ev.case_id, source_evidence_id=ev.id, source_sha256=ev.sha256,
                       media_start=body.media_start, media_end=end, reason=body.reason, created_by=auth.user.id)
    db.add(clip)
    db.flush()
    jobs.enqueue(db, "extract_clip", {"clip_id": str(clip.id)}, case_id=ev.case_id, created_by=auth.user.id)
    audit.record(db, "clip.request", actor=auth.user, case_id=ev.case_id, object_type="clip", object_id=clip.id,
                 ip=auth.ip, details={"source": str(ev.id), "start": body.media_start, "end": end})
    db.commit()
    return clip


@router.get("/cases/{case_id}/clips", response_model=list[ClipOut])
def list_clips(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    return db.execute(select(DerivedClip).where(DerivedClip.case_id == case_id).order_by(DerivedClip.created_at)).scalars().all()


@router.get("/clips/{clip_id}/content")
def clip_content(clip_id: uuid.UUID, request: Request, download: bool = False,
                 auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    clip = load(db, auth, "clip", clip_id)
    if clip.status != "ready":
        raise HTTPException(409, f"Clip is {clip.status}")
    if download:
        audit.record(db, "clip.download", actor=auth.user, case_id=clip.case_id, object_type="clip", object_id=clip.id,
                     ip=auth.ip)
        db.commit()
    return range_response(request, clip.storage_key, "video/mp4", f"clip_{clip.id}.mp4", attachment=download)
