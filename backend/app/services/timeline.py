"""Unified case timeline built from recordings, tracks, events, notes, evidence and case actions.

Every item carries media time AND wall-clock time (reported + effective) plus whether a clock
correction was applied. Items whose wall-clock time is unknown are kept (flagged) rather than
being given an invented time.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (AuditEntry, Camera, CaseNote, EvidenceItem, Event, ReidCandidate, Recording, Track)
from app.services.analysis import EVENT_LABELS
from app.services.timeutil import aware, time_info


def recordings_for_case(db: Session, case_id: uuid.UUID) -> dict[uuid.UUID, Recording]:
    rows = db.execute(select(Recording).where(Recording.case_id == case_id)
                      .options(selectinload(Recording.corrections), selectinload(Recording.evidence),
                               selectinload(Recording.camera))).scalars()
    return {r.id: r for r in rows}


def source_label(rec: Recording | None, cameras: dict | None = None) -> dict:
    if rec is None:
        return {}
    cam_name = rec.camera.name if rec.camera else None
    return {"recording_id": str(rec.id), "evidence_id": str(rec.evidence_id),
            "evidence_number": rec.evidence.evidence_number, "filename": rec.evidence.original_filename,
            "camera_id": str(rec.camera_id) if rec.camera_id else None,
            "camera": cam_name or rec.camera_label or "unattributed camera"}


def build(db: Session, case_id: uuid.UUID, *, start: datetime | None = None, end: datetime | None = None,
          camera_id: uuid.UUID | None = None, event_type: str | None = None, track_id: uuid.UUID | None = None,
          evidence_id: uuid.UUID | None = None, include_tracks: bool = True, include_rejected: bool = False,
          kinds: set[str] | None = None) -> list[dict]:
    recs = recordings_for_case(db, case_id)
    items: list[dict] = []

    def keep_rec(rec: Recording | None) -> bool:
        if rec is None:
            return camera_id is None and evidence_id is None
        if camera_id and rec.camera_id != camera_id:
            return False
        if evidence_id and rec.evidence_id != evidence_id:
            return False
        return True

    def add(kind: str, rec: Recording | None, media_start: float | None, media_end: float | None, **extra) -> None:
        if kinds and kind not in kinds:
            return
        ti = time_info(rec, media_start)
        te = time_info(rec, media_end) if media_end is not None else None
        item = {"kind": kind, **ti.to_dict(), "media_end": media_end,
                "effective_end": te.effective.isoformat() if te and te.effective else None,
                "source": source_label(rec), **extra}
        items.append(item)

    # recordings (coverage spans)
    for rec in recs.values():
        if keep_rec(rec) and not event_type and not track_id:
            add("recording", rec, 0.0, rec.duration_s or 0.0, title=f"Recording {rec.evidence.evidence_number}",
                start_source=rec.start_source)

    # events
    q = select(Event).where(Event.case_id == case_id)
    if event_type:
        q = q.where(Event.event_type == event_type)
    if not include_rejected:
        q = q.where(Event.review_status != "rejected")
    for e in db.execute(q).scalars():
        rec = recs.get(e.recording_id) if e.recording_id else None
        if e.recording_id and not keep_rec(rec):
            continue
        if not e.recording_id and (evidence_id or (camera_id and e.camera_id != camera_id)):
            continue
        if track_id and str(track_id) not in (e.track_ids or []):
            continue
        extra = dict(event_id=str(e.id), event_type=e.event_type, title=EVENT_LABELS.get(e.event_type, e.event_type),
                     description=e.description, certainty=e.certainty, detection_method=e.detection_method,
                     confidence_class=e.confidence_class, review_status=e.review_status,
                     track_ids=e.track_ids or [], track_numbers=e.track_numbers or [], measurements=e.measurements)
        if rec is None:  # live analysis event: server-clock time, no footage
            if kinds and "event" not in kinds:
                continue
            items.append({"kind": "event", "media_t": None, "reported_time": aware(e.occurred_at).isoformat()
                          if e.occurred_at else None, "effective_time": aware(e.occurred_at).isoformat()
                          if e.occurred_at else None, "clock_offset_s": 0.0, "clock_corrected": False,
                          "time_known": e.occurred_at is not None, "media_end": None, "effective_end": None,
                          "source": {"camera_id": str(e.camera_id) if e.camera_id else None,
                                     "camera": db.get(Camera, e.camera_id).name if e.camera_id else None,
                                     "live": True}, **extra})
        else:
            add("event", rec, e.media_start, e.media_end, **extra)

    # tracks (appearances)
    if include_tracks and not event_type:
        tq = select(Track).where(Track.case_id == case_id)
        if track_id:
            tq = tq.where(Track.id == track_id)
        for t in db.execute(tq).scalars():
            rec = recs.get(t.recording_id)
            if not keep_rec(rec):
                continue
            add("appearance", rec, t.first_media_t, t.last_media_t, track_id=str(t.id), track_number=t.track_number,
                class_name=t.class_name, title=f"{t.class_name} track #{t.track_number}",
                dominant_color=t.dominant_color, max_confidence=round(t.max_confidence, 3))

    # confirmed person-match decisions
    if not event_type and not camera_id and not evidence_id:
        for c in db.execute(select(ReidCandidate).where(ReidCandidate.case_id == case_id,
                                                        ReidCandidate.decision == "likely_same")).scalars():
            cand = db.get(Track, c.candidate_track_id)
            rec = recs.get(cand.recording_id) if cand else None
            if track_id and track_id not in (c.query_track_id, c.candidate_track_id):
                continue
            add("person_match", rec, cand.first_media_t if cand else None, cand.last_media_t if cand else None,
                title="Investigator-confirmed similar appearance", score=round(c.score, 3),
                query_track_id=str(c.query_track_id), candidate_track_id=str(c.candidate_track_id),
                comment=c.comment)

        # notes and evidence additions (wall-clock = when they were made, not incident time)
        if not track_id:
            for n in db.execute(select(CaseNote).where(CaseNote.case_id == case_id)).scalars():
                rec = next((r for r in recs.values() if r.evidence_id == n.related_evidence_id), None)
                if rec is not None and n.related_media_t is not None:
                    add("note", rec, n.related_media_t, None, title="Investigator note", note_id=str(n.id),
                        body=n.body, author=n.author.full_name)
                elif not kinds or "note" in kinds:
                    items.append(_action_item("note", n.created_at, title="Investigator note", note_id=str(n.id),
                                              body=n.body, author=n.author.full_name))
            if not kinds or "evidence_added" in kinds:
                for ev in db.execute(select(EvidenceItem).where(EvidenceItem.case_id == case_id)).scalars():
                    items.append(_action_item("evidence_added", ev.uploaded_at, title=f"Evidence {ev.evidence_number} added",
                                              evidence_id=str(ev.id), filename=ev.original_filename, sha256=ev.sha256))
            if not kinds or "case_action" in kinds:
                for a in db.execute(select(AuditEntry).where(AuditEntry.case_id == case_id,
                                                             AuditEntry.action.in_(["case.create", "case.update",
                                                                                    "case.member.add", "report.version",
                                                                                    "recording.timestamp_correction"]))):
                    a = a[0]
                    items.append(_action_item("case_action", a.at, title=a.action, actor=a.actor_username,
                                              details=a.details))

    def in_window(it: dict) -> bool:
        if start is None and end is None:
            return True
        t = it.get("effective_time")
        if t is None:
            return False  # cannot place an unknown time inside a window
        dt = datetime.fromisoformat(t)
        endt = datetime.fromisoformat(it["effective_end"]) if it.get("effective_end") else dt
        return (start is None or endt >= aware(start)) and (end is None or dt <= aware(end))

    items = [i for i in items if in_window(i)]
    items.sort(key=lambda i: (i.get("effective_time") is None, i.get("effective_time") or "",
                              i.get("media_t") if i.get("media_t") is not None else 0))
    return items


def _action_item(kind: str, at: datetime, **extra) -> dict:
    iso = aware(at).isoformat()
    return {"kind": kind, "media_t": None, "reported_time": iso, "effective_time": iso, "clock_offset_s": 0.0,
            "clock_corrected": False, "time_known": True, "media_end": None, "effective_end": None,
            "source": {}, "is_case_activity": True, **extra}


def coverage_gaps(db: Session, case_id: uuid.UUID, start: datetime | None, end: datetime | None,
                  camera_id: uuid.UUID | None = None) -> dict:
    """Periods in [start, end] with no recorded footage (per camera and overall)."""
    recs = [r for r in recordings_for_case(db, case_id).values() if r.duration_s and r.reported_start
            and (camera_id is None or r.camera_id == camera_id)]
    unknown = [source_label(r) for r in recordings_for_case(db, case_id).values() if not r.reported_start]
    spans = []
    for r in recs:
        a, b = time_info(r, 0.0).effective, time_info(r, r.duration_s).effective
        spans.append((a, b, source_label(r)))
    if not spans:
        return {"covered": [], "gaps": [], "unknown_time_recordings": unknown}
    lo = aware(start) if start else min(s[0] for s in spans)
    hi = aware(end) if end else max(s[1] for s in spans)
    merged: list[list] = []
    for a, b, _ in sorted(spans, key=lambda s: s[0]):
        a, b = max(a, lo), min(b, hi)
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    gaps, cursor = [], lo
    for a, b in merged:
        if a > cursor:
            gaps.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < hi:
        gaps.append((cursor, hi))
    return {"window": [lo.isoformat(), hi.isoformat()],
            "covered": [{"start": a.isoformat(), "end": b.isoformat()} for a, b in merged],
            "gaps": [{"start": a.isoformat(), "end": b.isoformat(), "seconds": (b - a).total_seconds()} for a, b in gaps],
            "recordings": [{"start": a.isoformat(), "end": b.isoformat(), **src} for a, b, src in spans],
            "unknown_time_recordings": unknown}
