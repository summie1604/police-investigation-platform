"""Build the case's citable records. Everything the assistant can say must trace to one of these.

A record = one structured fact from THIS case only (event, appearance, recording, evidence item,
note, confirmed match). Each gets a short citation id ([E3], [A12], [R1], [V2], [N4], [M1]).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import CaseNote, EvidenceItem, Event, ReidCandidate, Track
from app.services.analysis import EVENT_LABELS
from app.services.timeline import recordings_for_case, source_label
from app.services.timeutil import aware, time_info


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().display_timezone)


def local(dt: datetime | None) -> str:
    return aware(dt).astimezone(tz()).strftime("%Y-%m-%d %H:%M:%S") if dt else "time unknown"


@dataclass
class Record:
    cid: str
    kind: str  # event | detection | appearance | recording | evidence | note | match
    text: str
    start: datetime | None = None
    end: datetime | None = None
    media_t: float | None = None
    camera: str | None = None
    camera_id: str | None = None
    recording_id: str | None = None
    evidence_number: str | None = None
    event_type: str | None = None
    review_status: str | None = None
    certainty: str | None = None
    track_ids: list[str] = field(default_factory=list)
    ref: dict = field(default_factory=dict)
    clock_corrected: bool = False

    def citation(self) -> dict:
        return {"id": self.cid, "kind": self.kind, "camera": self.camera, "evidence_number": self.evidence_number,
                "recording_id": self.recording_id, "media_t": self.media_t,
                "time": local(self.start) if self.start else None, "clock_corrected": self.clock_corrected,
                "summary": self.text[:300], **self.ref}


def build_records(db: Session, case_id: uuid.UUID) -> list[Record]:
    recs = recordings_for_case(db, case_id)
    out: list[Record] = []
    n = {"E": 0, "D": 0, "A": 0, "R": 0, "V": 0, "N": 0, "M": 0}

    def nid(p: str) -> str:
        n[p] += 1
        return f"{p}{n[p]}"

    for rec in recs.values():
        src = source_label(rec)
        a, b = time_info(rec, 0.0), time_info(rec, rec.duration_s or 0.0)
        when = (f"from {local(a.effective)} to {local(b.effective)}" if a.time_known
                else "with UNKNOWN wall-clock start time")
        corr = f" (clock corrected by {a.offset_s:+.0f}s)" if a.corrected else ""
        out.append(Record(nid("R"), "recording", f"Recording {src['evidence_number']} ({src['filename']}) from "
                          f"{src['camera']} {when}{corr}, duration {rec.duration_s or 0:.0f}s, "
                          f"{'analysed' if rec.analysed_at else 'not analysed'}.",
                          a.effective, b.effective, 0.0, src["camera"], src["camera_id"], str(rec.id),
                          src["evidence_number"], ref={"evidence_id": src["evidence_id"]}, clock_corrected=a.corrected))

    for e in db.execute(select(Event).where(Event.case_id == case_id)).scalars():
        if e.event_type == "altercation":   # never a fight source: X3D-M is the only fight detector (docs/19, docs/21)
            continue
        rec = recs.get(e.recording_id) if e.recording_id else None
        src = source_label(rec) if rec else {"camera": None, "camera_id": str(e.camera_id) if e.camera_id else None}
        if rec:
            ti, te = time_info(rec, e.media_start), time_info(rec, e.media_end)
            start, end, corrected = ti.effective, te.effective, ti.corrected
        else:
            start = end = aware(e.occurred_at)
            corrected = False
        label = EVENT_LABELS.get(e.event_type, e.event_type)
        nature = {"suspected": "SUSPECTED (heuristic, unverified)", "rule_based": "rule-based (deterministic given tracking; unreviewed)",
                  "investigator_reported": "investigator-reported"}.get(e.certainty, e.certainty)
        out.append(Record(nid("E"), "event",
                          f"{label} — {nature}; review status: {e.review_status}. {e.description or ''} "
                          f"Camera: {src.get('camera') or 'unknown'}; time {local(start)}"
                          f"{f' (media {e.media_start:.1f}s)' if e.media_start is not None else ''}.",
                          start, end, e.media_start, src.get("camera"), src.get("camera_id"),
                          str(rec.id) if rec else None, src.get("evidence_number"), e.event_type, e.review_status,
                          e.certainty, e.track_ids or [], {"event_id": str(e.id), "evidence_id": src.get("evidence_id")},
                          corrected))

    out += prediction_records(db, recs, nid)

    for t in db.execute(select(Track).where(Track.case_id == case_id)).scalars():
        rec = recs.get(t.recording_id)
        src = source_label(rec)
        ti, te = time_info(rec, t.first_media_t), time_info(rec, t.last_media_t)
        out.append(Record(nid("A"), "appearance",
                          f"{t.class_name.capitalize()} (track #{t.track_number}, within {src['evidence_number']} only) "
                          f"visible on {src['camera']} from {local(ti.effective)} to {local(te.effective)} "
                          f"(media {t.first_media_t:.1f}–{t.last_media_t:.1f}s); dominant colour "
                          f"{t.dominant_color or 'unknown'}; detector confidence up to {t.max_confidence:.2f}.",
                          ti.effective, te.effective, t.first_media_t, src["camera"], src["camera_id"], str(rec.id),
                          src["evidence_number"], track_ids=[str(t.id)],
                          ref={"track_id": str(t.id), "class_name": t.class_name, "evidence_id": src["evidence_id"]},
                          clock_corrected=ti.corrected))

    for c in db.execute(select(ReidCandidate).where(ReidCandidate.case_id == case_id,
                                                    ReidCandidate.decision.in_(["likely_same", "not_same"]))).scalars():
        verdict = "judged LIKELY THE SAME person" if c.decision == "likely_same" else "judged NOT the same person"
        out.append(Record(nid("M"), "match", f"Investigator {verdict} for two appearances (similarity score "
                          f"{c.score:.2f}, appearance model only). {c.comment or ''}",
                          track_ids=[str(c.query_track_id), str(c.candidate_track_id)],
                          ref={"candidate_id": str(c.id), "decision": c.decision}))

    for ev in db.execute(select(EvidenceItem).where(EvidenceItem.case_id == case_id)).scalars():
        out.append(Record(nid("V"), "evidence", f"Evidence {ev.evidence_number}: {ev.original_filename} ({ev.kind}, "
                          f"{ev.size_bytes} bytes, SHA-256 {ev.sha256[:16]}…), uploaded {local(ev.uploaded_at)}; "
                          f"status {ev.processing_status}. {ev.description or ''}",
                          evidence_number=ev.evidence_number, ref={"evidence_id": str(ev.id)}))

    for note in db.execute(select(CaseNote).where(CaseNote.case_id == case_id)).scalars():
        out.append(Record(nid("N"), "note", f"Investigator note by {note.author.full_name} at {local(note.created_at)}: "
                          f"{note.body}", ref={"note_id": str(note.id)}))
    return out


DETECTION_TYPES = {"fight": "fight", "weapon": "firearm", "theft": "item_handling"}
_STATE = {"potential": "NOT yet reviewed", "under_review": "under investigator review", "confirmed": "investigator-confirmed",
          "rejected": "REJECTED by an investigator", "uncertain": "marked uncertain by an investigator",
          "insufficient_footage": "marked insufficient footage by an investigator"}


def prediction_records(db: Session, recs: dict, nid) -> list[Record]:
    """Model predictions (docs/21): X3D-M fight incidents and the results of experimental detectors that are switched
    on. Each record says it is a model prediction and gives its review state; nothing here is verified evidence."""
    from app.services import detectors as dets
    from app.services import fight as fight_svc
    from app.services import verification
    on = [d for d in dets.REGISTRY if dets.setting(db, d)["enabled"]]
    out = []
    for rec in recs.values():
        src = source_label(rec)
        checks = verification.for_recording(db, rec.id)
        items = []
        run = fight_svc.latest_run(db, rec.id)
        if run:
            for i in fight_svc.incidents(db, run):
                items.append(("fight", "Fight detection (X3D-M)", i["indication"]["label"], i["start"], i["end"],
                              f"peak X3D-M score {i['peak']:.2f} (not a probability)", i["state"], [], i["key"]))
        for d in on:
            if dets.latest_run(db, d, rec.id) is None:
                continue
            m = dets.get(d)
            for x in dets.overview(db, d, rec)["detections"]:
                nums = [t.get("track_number") for t in (x["track_ids"] or []) if isinstance(t, dict)]
                score = (f"highest detector score {x['score']:.2f} (not a probability)" if d == "weapon"
                         else f"{x['score']:g} of the rule's signs met")
                items.append((d, m.TITLE, x["title"], x["start"], x["end"], score, x["state"], nums, x["id"]))
        for det, title, what, a, b, score, state, nums, key in items:
            ti, te = time_info(rec, a), time_info(rec, b)
            chk = checks.get(key)
            vtxt = (f" Independent visual check by a second model ({chk['model']}): {chk['state_label']}"
                    f" — not confirmation." if chk else "")
            out.append(Record(nid("D"), "detection",
                              f"MODEL PREDICTION by {title} — {what}; {score}; {_STATE.get(state, state)}.{vtxt} "
                              f"Camera: {src['camera'] or 'unknown'}; time {local(ti.effective)} (media {a:.1f}–{b:.1f}s)"
                              f"{'; tracks #' + ', #'.join(map(str, nums)) + ' (within this recording only)' if nums else ''}.",
                              ti.effective, te.effective, a, src["camera"], src["camera_id"], str(rec.id),
                              src["evidence_number"], DETECTION_TYPES[det], state, "model_prediction",
                              ref={"detector": det, "result_id": key, "evidence_id": src["evidence_id"]},
                              clock_corrected=ti.corrected))
    return out
