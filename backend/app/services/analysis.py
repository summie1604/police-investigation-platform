"""Persist ai_engine results for a recording atomically."""

from __future__ import annotations

import os
import stat

import numpy as np
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ai_engine.analyzer import AnalysisResult
from app import storage
from app.models import (AppearanceEmbedding, Event, ReidCandidate, Recording, ReviewStatus, Track, TrackObservation,
                        utcnow)

EVENT_LABELS = {
    "running": "Possible running (heuristic)",
    "fall": "Possible fall (heuristic)",
    "altercation": "Possible physical altercation (heuristic)",
    "loitering": "Prolonged presence (dwell rule)",
    "line_crossing": "Line crossing (rule)",
    "occupancy": "Occupancy threshold reached (rule)",
}


def assert_reanalysable(db: Session, rec: Recording) -> None:
    from app.models import EventReview

    reviewed = db.execute(select(Event.id).where(Event.recording_id == rec.id, Event.detection_method != "manual",
                                                 Event.review_status != ReviewStatus.pending.value).limit(1)).first()
    reviewed = reviewed or db.execute(select(EventReview.id).join(Event, Event.id == EventReview.event_id)
                                      .where(Event.recording_id == rec.id).limit(1)).first()
    track_ids = select(Track.id).where(Track.recording_id == rec.id)
    decided = db.execute(select(ReidCandidate.id).where(
        (ReidCandidate.query_track_id.in_(track_ids)) | (ReidCandidate.candidate_track_id.in_(track_ids)),
        ReidCandidate.decision != "unreviewed").limit(1)).first()
    if reviewed or decided:
        raise HTTPException(409, "This recording has reviewed events or person-match decisions. Re-analysis would "
                                 "discard investigator work, so it is blocked.")


def _delete_previous(db: Session, rec: Recording) -> list[str]:
    old_thumbs = [k for (k,) in db.execute(select(Track.thumbnail_key).where(Track.recording_id == rec.id)) if k]
    track_ids = select(Track.id).where(Track.recording_id == rec.id)
    db.execute(delete(ReidCandidate).where(ReidCandidate.query_track_id.in_(track_ids) |
                                           ReidCandidate.candidate_track_id.in_(track_ids)))
    db.execute(delete(Event).where(Event.recording_id == rec.id, Event.detection_method != "manual"))
    db.execute(delete(AppearanceEmbedding).where(AppearanceEmbedding.recording_id == rec.id))
    db.execute(delete(TrackObservation).where(TrackObservation.recording_id == rec.id))
    db.execute(delete(Track).where(Track.recording_id == rec.id))
    return old_thumbs


def persist(db: Session, rec: Recording, result: AnalysisResult, params: dict) -> tuple[dict, list[str]]:
    """Replace this recording's machine-generated results in ONE transaction (caller commits)."""
    old_thumbs = _delete_previous(db, rec)
    new_thumbs: list[str] = []
    by_number: dict[int, Track] = {}
    obs_rows = []
    try:
        for tr in result.tracks.values():
            confs = [o.confidence for o in tr.observations]
            track = Track(case_id=rec.case_id, recording_id=rec.id, track_number=tr.track_id,
                          class_name=tr.class_name, first_media_t=tr.first_t, last_media_t=tr.last_t,
                          observation_count=len(tr.observations), max_confidence=max(confs),
                          mean_confidence=float(np.mean(confs)), dominant_color=tr.dominant_color,
                          best_bbox=tr.best_bbox, best_media_t=tr.best_t)
            db.add(track)
            db.flush()
            by_number[tr.track_id] = track
            jpg = tr.thumbnail_jpeg()
            if jpg:
                key = storage.derived_key(rec.case_id, "thumbs", f"{track.id}.jpg")
                storage.store_bytes(jpg, key)
                new_thumbs.append(key)
                track.thumbnail_key = key
            for o in tr.observations:
                obs_rows.append({"track_id": track.id, "recording_id": rec.id, "media_t": o.t,
                                 "frame_number": o.frame_number, "x1": o.bbox[0], "y1": o.bbox[1],
                                 "x2": o.bbox[2], "y2": o.bbox[3], "confidence": o.confidence})
            for t, vec in tr.embeddings:
                db.add(AppearanceEmbedding(case_id=rec.case_id, recording_id=rec.id, track_id=track.id,
                                           backend=result.model_info["appearance"]["backend"], dim=int(vec.size),
                                           vector=np.asarray(vec, dtype=np.float32).tobytes(), media_t=t))
        if obs_rows:
            db.execute(TrackObservation.__table__.insert(), obs_rows)
        for ev in result.events:
            tracks = [by_number[t] for t in ev.track_ids if t in by_number]
            heuristic = ev.detection_method == "heuristic"
            db.add(Event(case_id=rec.case_id, recording_id=rec.id, camera_id=rec.camera_id, event_type=ev.event_type,
                         media_start=ev.start_t, media_end=ev.end_t,
                         detection_method="heuristic" if heuristic else "rule",
                         certainty="suspected" if heuristic else "rule_based",
                         confidence=None, confidence_class=ev.confidence_class,
                         track_ids=[str(t.id) for t in tracks], track_numbers=ev.track_ids,
                         measurements=ev.measurements, description=ev.description))
        rec.model_info, rec.analysis_params = result.model_info, params
        rec.analysis_stats, rec.analysed_at = result.stats, utcnow()
        rec.start_locked = True
        db.flush()
    except Exception:
        for k in new_thumbs:
            _unlink(k)
        raise
    summary = {"tracks": len(by_number), "observations": len(obs_rows), "events": len(result.events), **result.stats}
    return summary, old_thumbs  # caller deletes old derived thumbnails only after commit succeeds


def cleanup_derived(keys: list[str]) -> None:
    for k in keys:
        _unlink(k)


def _unlink(key: str) -> None:
    try:
        p = storage.path_for(key)
        os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
        p.unlink(missing_ok=True)
    except Exception:
        pass
