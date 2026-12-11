"""Analysis jobs, tracks, overlays, events + reviews, timeline, person search (Re-ID candidates)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, storage
from app.db import get_db
from app.models import (Event, EventReview, Job, ProcessingStatus, Recording, ReidCandidate, Track, TrackObservation,
                        utcnow)
from app.routers.common import load
from app.schemas import (AnalyseIn, EventReviewIn, JobOut, ManualEventIn, ReidDecisionIn, SimilarIn)
from app.security.deps import AuthContext, check_case_access, require_password_current
from app.services import analysis as analysis_svc
from app.services import jobs
from app.services import reid as reid_svc
from app.services import timeline as tl
from app.services.analysis import EVENT_LABELS
from app.services.timeutil import time_info

router = APIRouter(prefix="/api", tags=["investigation"])


# ---------------------------------------------------------------- analysis jobs
@router.post("/recordings/{recording_id}/analyse", response_model=JobOut, status_code=202)
def analyse(recording_id: uuid.UUID, body: AnalyseIn, auth: AuthContext = Depends(require_password_current),
            db: Session = Depends(get_db)):
    rec = load(db, auth, "recording", recording_id, "edit")
    if rec.evidence.processing_status in (ProcessingStatus.invalid.value,):
        raise HTTPException(409, "Evidence is not decodable video")
    if jobs.active_job_for(db, "analyse_recording", "recording_id", str(rec.id)):
        raise HTTPException(409, "Analysis already queued or running for this recording")
    analysis_svc.assert_reanalysable(db, rec)
    for line in body.lines:
        if not {"name", "a", "b"} <= line.keys():
            raise HTTPException(422, "each line needs name, a=[x,y], b=[x,y] (normalised 0..1)")
    job = jobs.enqueue(db, "analyse_recording", {"recording_id": str(rec.id), "params": body.model_dump()},
                       case_id=rec.case_id, created_by=auth.user.id, dedupe=jobs.dedupe_key("analyse_recording", rec.id))
    rec.evidence.processing_status = ProcessingStatus.queued.value
    audit.record(db, "analysis.request", actor=auth.user, case_id=rec.case_id, object_type="recording",
                 object_id=rec.id, ip=auth.ip, details=body.model_dump())
    db.commit()
    return job


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    return load(db, auth, "job", job_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    job = load(db, auth, "job", job_id, "edit")
    if job.status == "queued":
        jobs.finish(db, job, jobs.JobStatus.cancelled, "cancelled before start")
        if job.job_type == "analyse_recording":
            rec = db.get(Recording, uuid.UUID(job.payload["recording_id"]))
            rec.evidence.processing_status = ProcessingStatus.ready.value
    elif job.status == "running":
        job.cancel_requested = True
    audit.record(db, "job.cancel", actor=auth.user, case_id=job.case_id, object_type="job", object_id=job.id, ip=auth.ip)
    db.commit()
    return job


@router.get("/cases/{case_id}/jobs", response_model=list[JobOut])
def case_jobs(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    return db.execute(select(Job).where(Job.case_id == case_id).order_by(Job.created_at.desc()).limit(200)).scalars().all()


# ---------------------------------------------------------------- tracks & overlays
def _track_dict(t: Track, rec=None) -> dict:
    ti = time_info(rec, t.first_media_t) if rec else None
    return {"id": str(t.id), "recording_id": str(t.recording_id), "track_number": t.track_number,
            "class_name": t.class_name, "first_media_t": t.first_media_t, "last_media_t": t.last_media_t,
            "observation_count": t.observation_count, "max_confidence": round(t.max_confidence, 3),
            "mean_confidence": round(t.mean_confidence, 3), "dominant_color": t.dominant_color,
            "has_thumbnail": bool(t.thumbnail_key), "best_media_t": t.best_media_t, "best_bbox": t.best_bbox,
            "time": ti.to_dict() if ti else None,
            "note": "Track numbers are valid only within this recording; they are not identities."}


@router.get("/recordings/{recording_id}/tracks")
def tracks(recording_id: uuid.UUID, class_name: str | None = None, auth: AuthContext = Depends(require_password_current),
           db: Session = Depends(get_db)):
    rec = load(db, auth, "recording", recording_id)
    q = select(Track).where(Track.recording_id == rec.id)
    if class_name:
        q = q.where(Track.class_name == class_name)
    return [_track_dict(t, rec) for t in db.execute(q.order_by(Track.first_media_t)).scalars()]


@router.get("/cases/{case_id}/tracks")
def case_tracks(case_id: uuid.UUID, class_name: str = "person", auth: AuthContext = Depends(require_password_current),
                db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    recs = tl.recordings_for_case(db, case_id)
    out = []
    for t in db.execute(select(Track).where(Track.case_id == case_id, Track.class_name == class_name)
                        .order_by(Track.recording_id, Track.first_media_t)).scalars():
        d = _track_dict(t, recs.get(t.recording_id))
        d["source"] = tl.source_label(recs.get(t.recording_id))
        out.append(d)
    return out


@router.get("/tracks/{track_id}")
def get_track(track_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    t = load(db, auth, "track", track_id)
    recs = tl.recordings_for_case(db, t.case_id)
    d = _track_dict(t, recs.get(t.recording_id))
    d["source"] = tl.source_label(recs.get(t.recording_id))
    return d


@router.get("/tracks/{track_id}/thumbnail")
def thumbnail(track_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    t = load(db, auth, "track", track_id)
    if not t.thumbnail_key or not storage.exists(t.thumbnail_key):
        raise HTTPException(404, "No thumbnail")
    data = b"".join(storage.iter_range(t.thumbnail_key))
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.get("/recordings/{recording_id}/overlay")
def overlay(recording_id: uuid.UUID, start: float = 0.0, end: float | None = None,
            auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """Bounding boxes for a media-time window (for drawing detection overlays on the player)."""
    rec = load(db, auth, "recording", recording_id)
    end = end if end is not None else start + 60.0
    if end - start > 600:
        raise HTTPException(422, "window too large (max 600 s)")
    rows = db.execute(select(TrackObservation, Track.track_number, Track.class_name, Track.id)
                      .join(Track, Track.id == TrackObservation.track_id)
                      .where(TrackObservation.recording_id == rec.id, TrackObservation.media_t >= start,
                             TrackObservation.media_t <= end).order_by(TrackObservation.media_t)).all()
    return {"width": rec.width, "height": rec.height, "sample_fps": (rec.analysis_params or {}).get("sample_fps"),
            "boxes": [{"t": o.media_t, "track_id": str(tid), "track_number": num, "class_name": cls,
                       "bbox": [o.x1, o.y1, o.x2, o.y2], "confidence": round(o.confidence, 3)}
                      for o, num, cls, tid in rows]}


# ---------------------------------------------------------------- events
def _event_dict(e: Event, rec) -> dict:
    ti = time_info(rec, e.media_start) if rec else None
    return {"id": str(e.id), "case_id": str(e.case_id), "recording_id": str(e.recording_id) if e.recording_id else None,
            "camera_id": str(e.camera_id) if e.camera_id else None, "event_type": e.event_type,
            "label": EVENT_LABELS.get(e.event_type, e.event_type), "media_start": e.media_start,
            "media_end": e.media_end, "occurred_at": e.occurred_at, "detection_method": e.detection_method,
            "certainty": e.certainty, "confidence_class": e.confidence_class, "track_ids": e.track_ids or [],
            "track_numbers": e.track_numbers or [], "measurements": e.measurements, "description": e.description,
            "review_status": e.review_status, "reviewed_by": str(e.reviewed_by) if e.reviewed_by else None,
            "reviewed_at": e.reviewed_at, "review_comment": e.review_comment, "clip_id": str(e.clip_id) if e.clip_id else None,
            "time": ti.to_dict() if ti else None, "source": tl.source_label(rec) if rec else {"live": True}}


@router.get("/cases/{case_id}/events")
def case_events(case_id: uuid.UUID, event_type: str | None = None, review_status: str | None = None,
                recording_id: uuid.UUID | None = None, auth: AuthContext = Depends(require_password_current),
                db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    recs = tl.recordings_for_case(db, case_id)
    q = select(Event).where(Event.case_id == case_id)
    if event_type:
        q = q.where(Event.event_type == event_type)
    if review_status:
        q = q.where(Event.review_status == review_status)
    if recording_id:
        q = q.where(Event.recording_id == recording_id)
    out = [_event_dict(e, recs.get(e.recording_id)) for e in db.execute(q).scalars()]
    out.sort(key=lambda e: ((e["time"] or {}).get("effective_time") or "~", e["media_start"] or 0))
    return out


@router.post("/events/{event_id}/review")
def review_event(event_id: uuid.UUID, body: EventReviewIn, auth: AuthContext = Depends(require_password_current),
                 db: Session = Depends(get_db)):
    e = load(db, auth, "event", event_id, "review")
    prev = e.review_status
    e.review_status, e.reviewed_by, e.reviewed_at, e.review_comment = body.decision, auth.user.id, utcnow(), body.comment
    db.add(EventReview(event_id=e.id, case_id=e.case_id, reviewer_id=auth.user.id, decision=body.decision,
                       comment=body.comment))
    audit.record(db, "event.review", actor=auth.user, case_id=e.case_id, object_type="event", object_id=e.id, ip=auth.ip,
                 details={"from": prev, "to": body.decision, "comment": body.comment})
    db.commit()
    return {"ok": True, "review_status": e.review_status}


@router.get("/events/{event_id}/reviews")
def event_reviews(event_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    load(db, auth, "event", event_id)
    return [{"decision": r.decision, "comment": r.comment, "at": r.at, "reviewer": r.reviewer.full_name}
            for r in db.execute(select(EventReview).where(EventReview.event_id == event_id).order_by(EventReview.at)).scalars()]


@router.post("/cases/{case_id}/events", status_code=201)
def manual_event(case_id: uuid.UUID, body: ManualEventIn, auth: AuthContext = Depends(require_password_current),
                 db: Session = Depends(get_db)):
    """An investigator-reported event (observed by a human in the footage)."""
    check_case_access(db, auth.user, case_id, "edit")
    rec = load(db, auth, "recording", body.recording_id)
    if rec.case_id != case_id:
        raise HTTPException(400, "Recording is not part of this case")
    e = Event(case_id=case_id, recording_id=rec.id, camera_id=rec.camera_id, event_type=body.event_type,
              media_start=body.media_start, media_end=body.media_end, detection_method="manual",
              certainty="investigator_reported", description=body.description, created_by=auth.user.id,
              review_status="confirmed", reviewed_by=auth.user.id, reviewed_at=utcnow())
    db.add(e)
    db.flush()
    audit.record(db, "event.manual", actor=auth.user, case_id=case_id, object_type="event", object_id=e.id, ip=auth.ip)
    db.commit()
    return _event_dict(e, rec)


# ---------------------------------------------------------------- timeline
@router.get("/cases/{case_id}/timeline")
def timeline(case_id: uuid.UUID, start: datetime | None = None, end: datetime | None = None,
             camera_id: uuid.UUID | None = None, event_type: str | None = None, track_id: uuid.UUID | None = None,
             evidence_id: uuid.UUID | None = None, include_tracks: bool = True, include_rejected: bool = False,
             kinds: str | None = None, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    items = tl.build(db, case_id, start=start, end=end, camera_id=camera_id, event_type=event_type, track_id=track_id,
                     evidence_id=evidence_id, include_tracks=include_tracks, include_rejected=include_rejected,
                     kinds=set(kinds.split(",")) if kinds else None)
    return {"items": items, "count": len(items),
            "notes": ["Wall-clock times come from each recording's reported start plus approved clock corrections.",
                      "Items with unknown times are listed last and excluded from time-window filters.",
                      "Camera clocks are not assumed to be synchronised."]}


@router.get("/cases/{case_id}/coverage")
def coverage(case_id: uuid.UUID, start: datetime | None = None, end: datetime | None = None,
             camera_id: uuid.UUID | None = None, auth: AuthContext = Depends(require_password_current),
             db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    return tl.coverage_gaps(db, case_id, start, end, camera_id)


# ---------------------------------------------------------------- person search
@router.post("/tracks/{track_id}/similar")
def similar(track_id: uuid.UUID, body: SimilarIn, auth: AuthContext = Depends(require_password_current),
            db: Session = Depends(get_db)):
    t = load(db, auth, "track", track_id, "edit")
    if t.class_name != "person":
        raise HTTPException(400, "Appearance search is only available for person tracks")
    results = reid_svc.find_similar(db, t, auth.user, body.limit, body.min_score, body.exclude_same_recording)
    audit.record(db, "person_search", actor=auth.user, case_id=t.case_id, object_type="track", object_id=t.id,
                 ip=auth.ip, details={"results": len(results)})
    db.commit()
    recs = tl.recordings_for_case(db, t.case_id)
    return {"query": {**_track_dict(t, recs.get(t.recording_id)), "source": tl.source_label(recs.get(t.recording_id))},
            "disclaimer": reid_svc.DISCLAIMER,
            "candidates": [{"candidate_id": str(c.id), "score": round(c.score, 4), "backend": c.backend,
                            "decision": c.decision, "comment": c.comment,
                            "track": {**_track_dict(ct, recs.get(ct.recording_id)),
                                      "source": tl.source_label(recs.get(ct.recording_id))}} for c, ct in results]}


@router.post("/reid-candidates/{candidate_id}/decision")
def reid_decision(candidate_id: uuid.UUID, body: ReidDecisionIn, auth: AuthContext = Depends(require_password_current),
                  db: Session = Depends(get_db)):
    c = load(db, auth, "candidate", candidate_id, "review")
    prev = c.decision
    c.decision, c.decided_by, c.decided_at, c.comment = body.decision, auth.user.id, utcnow(), body.comment
    audit.record(db, "person_match.decision", actor=auth.user, case_id=c.case_id, object_type="reid_candidate",
                 object_id=c.id, ip=auth.ip, details={"from": prev, "to": body.decision, "score": c.score})
    db.commit()
    return {"ok": True, "decision": c.decision}


@router.get("/cases/{case_id}/person-matches")
def person_matches(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    rows = db.execute(select(ReidCandidate).where(ReidCandidate.case_id == case_id, ReidCandidate.decision != "unreviewed")
                      .order_by(ReidCandidate.decided_at.desc())).scalars()
    return [{"candidate_id": str(c.id), "query_track_id": str(c.query_track_id),
             "candidate_track_id": str(c.candidate_track_id), "score": c.score, "decision": c.decision,
             "comment": c.comment, "decided_at": c.decided_at} for c in rows]


# ---------------------------------------------------------------- one investigation across every capability (docs/21)
@router.get("/recordings/{recording_id}/investigation")
def investigation_overview(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                           db: Session = Depends(get_db)):
    """Every detection capability for this recording: whether it checked the footage, what it found, and one
    timeline of all results. Read-only over stored results."""
    from app.services import investigation_overview as io
    return io.overview(db, load(db, auth, "recording", recording_id))


@router.post("/recordings/{recording_id}/investigation/run", status_code=202)
def investigation_run(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                      db: Session = Depends(get_db)):
    """Start every enabled, available capability that has not processed this footage yet. Completed results are
    never re-run here; each capability keeps its own run button for that."""
    from app.services import investigation_overview as io
    rec = load(db, auth, "recording", recording_id, "edit")
    if rec.evidence.processing_status == ProcessingStatus.invalid.value:
        raise HTTPException(409, "Evidence is not decodable video")
    out = io.start(db, rec, auth.user)
    audit.record(db, "investigation.start", actor=auth.user, case_id=rec.case_id, object_type="recording",
                 object_id=rec.id, ip=auth.ip, details=out)
    db.commit()
    return out
