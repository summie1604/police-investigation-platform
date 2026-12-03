"""Deterministic question understanding and evidence-grounded answering.

Design carried over from NewVis.AI-main/rag_retrieval.py: SCOPE (camera/time) → RELEVANCE (closed
vocabulary of what this system can actually detect) → SUPPORT (records returned as evidence). A
claim about something the system cannot detect (weapon, theft, identity, intent…) is answered as
UNVERIFIABLE instead of being matched by embedding similarity.

Findings are classified as supporting / contradicting / insufficient / unverifiable. Every finding
cites record ids; the deterministic composer never writes a fact that is not in a record.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from sqlalchemy.orm import Session

from app.assistant.records import Record, build_records, local, tz
from app.models import Case, Track
from app.services import timeline as tl
from app.services.timeutil import aware

EVENT_VOCAB = {
    "running": ["running", "ran ", "run ", "sprint", "fled", "flee", "chase"],
    "fall": ["fall", "fell", "fallen", "collapse", "slip"],
    "altercation": ["fight", "altercation", "assault", "scuffle", "brawl", "attack", "violence", "hit", "punch", "push"],
    "loitering": ["loiter", "dwell", "lingering", "hanging around", "waited", "waiting"],
    "line_crossing": ["cross", "entered through", "exited through", "line"],
    "occupancy": ["crowd", "occupancy", "how many people"],
}
# Claims this system has no way to observe → always UNVERIFIABLE (never "no evidence found").
UNDETECTABLE = {
    "weapon": ["weapon", "gun", "pistol", "firearm", "knife", "blade", "stab", "shoot", "shot "],
    "theft": ["theft", "steal", "stole", "stolen", "rob", "snatch", "shoplift", "burglar"],
    "identity": ["who is", "identify", "name of", "identity", "face", "recognise", "recognize"],
    "intent or guilt": ["intent", "guilty", "criminal", "perpetrator", "culprit", "suspect committed", "motive"],
    "drugs": ["drug", "narcotic", "deal"],
    "audio/speech": ["said", "shout", "scream", "argue", "threaten", "conversation"],
    "licence plates": ["licence plate", "license plate", "number plate", "registration"],
}

# Model-prediction types (docs/21). Firearm words become answerable only while the firearm detector is switched on;
# knives stay undetectable. Theft stays undetectable: item handling is shown as an observation, never as theft.
DETECTION_VOCAB = {
    "firearm": ["gun", "pistol", "firearm", "rifle", "shoot", "shot ", "armed"],
    "item_handling": ["shoplift", "steal", "stole", "theft", "handling", "took something", "pocket"],
}
DETECTOR_FOR = {"firearm": "weapon", "item_handling": "theft"}
KNIFE = ("knife", "blade", "stab")

_TIME_RE = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?"
_BETWEEN = re.compile(rf"between\s+{_TIME_RE}\s+(?:and|to|-)\s+{_TIME_RE}", re.I)
_AFTER = re.compile(rf"(?:after|since|from)\s+{_TIME_RE}", re.I)
_BEFORE = re.compile(rf"(?:before|until|till|by)\s+{_TIME_RE}", re.I)
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")


@dataclass
class Parsed:
    question: str
    intent: str
    window: tuple[datetime | None, datetime | None] | None = None
    window_assumption: str | None = None
    event_types: list[str] = field(default_factory=list)
    undetectable: list[str] = field(default_factory=list)
    camera_ids: list[str] = field(default_factory=list)
    place_words: list[str] = field(default_factory=list)
    before_incident: bool = False
    detection_types: list[str] = field(default_factory=list)


@dataclass
class Finding:
    category: str  # supporting | contradicting | insufficient | unverifiable | observation
    text: str
    citations: list[str]


@dataclass
class Answer:
    intent: str
    summary: str
    findings: list[Finding]
    records: list[Record]
    parsed: Parsed
    gaps: dict | None = None

    def cited_records(self) -> list[Record]:
        ids = {c for f in self.findings for c in f.citations}
        return [r for r in self.records if r.cid in ids]


def _to_time(h: str, m: str | None, ap: str | None) -> time | None:
    hour, minute = int(h), int(m or 0)
    ap = (ap or "").replace(".", "").lower()
    if ap == "pm" and hour < 12:
        hour += 12
    if ap == "am" and hour == 12:
        hour = 0
    return time(hour, minute) if 0 <= hour < 24 and 0 <= minute < 60 else None


def _base_date(case: Case, records: list[Record], q: str) -> tuple[datetime.date, str]:
    if m := _DATE.search(q):
        return datetime.fromisoformat(m.group(1)).date(), f"date {m.group(1)} taken from the question"
    if case.incident_start:
        d = aware(case.incident_start).astimezone(tz()).date()
        return d, f"date assumed to be the recorded incident date {d}"
    dates = sorted({aware(r.start).astimezone(tz()).date() for r in records if r.kind == "recording" and r.start})
    if dates:
        return dates[0], (f"date assumed to be {dates[0]} (earliest footage)" +
                          (f"; footage spans {len(dates)} dates" if len(dates) > 1 else ""))
    return datetime.now(tz()).date(), "no dated footage — date could not be determined"


def parse(question: str, case: Case, records: list[Record], cameras: dict[str, str]) -> Parsed:
    q = question.lower()
    p = Parsed(question, "general")
    for et, words in EVENT_VOCAB.items():
        if any(w in f" {q} " for w in words):
            p.event_types.append(et)
    for label, words in UNDETECTABLE.items():
        if any(w in f" {q} " for w in words):
            p.undetectable.append(label)
    for cid, name in cameras.items():
        if name and name.lower() in q:
            p.camera_ids.append(cid)
    for w in ("entrance", "exit", "door", "gate", "lobby", "car park", "parking", "street", "corridor", "shop",
              "counter", "stairs", "lift", "elevator", "atm"):
        if w in q:
            p.place_words.append(w)
    p.before_incident = "before the incident" in q or "prior to the incident" in q

    day, assumption = _base_date(case, records, q)
    zone = tz()
    if m := _BETWEEN.search(question):
        t1, t2 = _to_time(*m.groups()[:3]), _to_time(*m.groups()[3:])
        if t1 and t2:
            a, b = datetime.combine(day, t1, zone), datetime.combine(day, t2, zone)
            if b <= a:
                b += timedelta(days=1)
            p.window, p.window_assumption = (a, b), assumption
    elif m := _AFTER.search(question):
        if t := _to_time(*m.groups()):
            p.window, p.window_assumption = (datetime.combine(day, t, zone), None), assumption
    elif m := _BEFORE.search(question):
        if t := _to_time(*m.groups()):
            p.window, p.window_assumption = (None, datetime.combine(day, t, zone)), assumption
    if p.before_incident and case.incident_start:
        p.window = (aware(case.incident_start) - timedelta(hours=1), aware(case.incident_start))
        p.window_assumption = "'before the incident' interpreted as the hour before the recorded incident start"

    if "last seen" in q or "last appear" in q or "where was" in q:
        p.intent = "last_seen"
    elif "similar" in q and ("camera" in q or "appearance" in q):
        p.intent = "similar_appearances"
    elif "contradict" in q or "inconsisten" in q or "conflict" in q:
        p.intent = "contradictions"
    elif "insufficient" in q or "gap" in q or "missing footage" in q or "no footage" in q or "coverage" in q:
        p.intent = "gaps"
    elif "chronolog" in q or "summary" in q or "summar" in q or "sequence of events" in q or "timeline" in q:
        p.intent = "chronology"
    elif p.undetectable and not p.event_types:
        p.intent = "unverifiable_claim"
    elif p.event_types or "event" in q or "happen" in q or "activity" in q or "recorded" in q:
        p.intent = "events"
    return p


def _in_window(r: Record, w) -> bool:
    if w is None:
        return True
    a, b = w
    if r.start is None:
        return False
    end = r.end or r.start
    return (a is None or end >= a) and (b is None or r.start <= b)


def _rec_matches_place(r: Record, place_words: list[str], cam_locations: dict[str, str]) -> bool:
    if not place_words:
        return True
    text = f"{r.camera or ''} {cam_locations.get(r.camera_id or '', '')}".lower()
    return any(w in text for w in place_words)


def answer(db: Session, case: Case, question: str, focus_track_id: uuid.UUID | None = None,
           camera_meta: dict[str, tuple[str, str]] | None = None) -> Answer:
    records = build_records(db, case.id)
    camera_meta = camera_meta or {}
    cameras = {cid: name for cid, (name, _) in camera_meta.items()}
    locations = {cid: loc or "" for cid, (_, loc) in camera_meta.items()}
    p = parse(question, case, records, cameras)
    _detections_in_question(db, p)
    findings: list[Finding] = []
    w = p.window
    scoped = [r for r in records if _in_window(r, w) and (not p.camera_ids or r.camera_id in p.camera_ids)
              and (r.kind not in ("event", "appearance", "recording") or _rec_matches_place(r, p.place_words, locations))]
    footage = [r for r in scoped if r.kind == "recording"]

    if p.undetectable:
        findings.append(Finding("unverifiable",
                                f"This system cannot detect or determine: {', '.join(p.undetectable)}. "
                                "Object detection identifies COCO object classes and tracks movement; rules flag "
                                "possible running, falls, prolonged presence, line crossings and occupancy; X3D-M "
                                "scores possible fights; experimental detectors run only when an administrator "
                                "switches them on. Any such claim must be verified by viewing the footage.", []))

    if p.intent == "last_seen":
        _last_seen(db, focus_track_id, records, findings)
    elif p.intent == "similar_appearances":
        _similar(db, focus_track_id, records, findings)
    elif p.intent == "contradictions":
        _contradictions(db, case, records, findings)
    elif p.intent == "gaps":
        gaps = tl.coverage_gaps(db, case.id, *(w or (aware(case.incident_start) - timedelta(hours=1)
                                                     if case.incident_start else None,
                                                     aware(case.incident_end) if case.incident_end else None)))
        _gap_findings(gaps, findings)
        return Answer(p.intent, _summary(p, findings), findings, records, p, gaps)
    elif p.intent == "chronology":
        _chronology(scoped, findings)
    elif p.intent == "unverifiable_claim":
        n_ev = sum(1 for r in scoped if r.kind == "event")
        findings.append(Finding("observation", f"{n_ev} machine-flagged event(s) exist in this scope, but none of the "
                                "supported event types can establish the claim asked about. Review the footage directly.", []))
    elif p.intent in ("events", "general"):
        _events(p, scoped, footage, records, findings, db, case)
    if p.intent in ("events", "general", "chronology", "unverifiable_claim"):
        _predictions(p, scoped, footage, findings)

    if p.window_assumption:
        findings.append(Finding("observation", f"Time interpretation: {p.window_assumption} "
                                f"(times shown in {tz().key}).", []))
    return Answer(p.intent, _summary(p, findings), findings, records, p)


def _detections_in_question(db: Session, p: Parsed) -> None:
    """Which model-prediction types the question is about, given the detectors that are switched on."""
    from app.services import detectors as dets
    q = f" {p.question.lower()} "
    if "altercation" in p.event_types:
        p.detection_types.append("fight")
    for t, words in DETECTION_VOCAB.items():
        if any(w in q for w in words) and dets.setting(db, DETECTOR_FOR[t])["enabled"]:
            p.detection_types.append(t)
    if "firearm" in p.detection_types and "weapon" in p.undetectable and not any(k in q for k in KNIFE):
        p.undetectable.remove("weapon")
    if p.intent == "unverifiable_claim" and p.detection_types and not p.undetectable:
        p.intent = "events"


def _predictions(p: Parsed, scoped: list[Record], footage: list[Record], findings: list[Finding]) -> None:
    """Fight incidents and experimental-detector results: always labelled as model predictions."""
    asked = p.detection_types
    if p.event_types and not asked:
        return                                         # the question is about rule events only
    preds = [r for r in scoped if r.kind == "detection" and (not asked or r.event_type in asked)]
    for r in sorted(preds, key=lambda r: (r.start is None, r.start or datetime.min.replace(tzinfo=tz()))):
        cat = "contradicting" if r.review_status == "rejected" else "observation"
        findings.append(Finding(cat, r.text, [r.cid]))
    for t in asked:
        if not any(r.event_type == t for r in preds):
            if footage:
                findings.append(Finding("insufficient", f"No {t.replace('_', ' ')} result in this scope. A detector "
                                        "that found nothing does not show that nothing happened: review the footage.",
                                        [f.cid for f in footage]))
    if "item_handling" in asked:
        findings.append(Finding("unverifiable", "No detector in this platform recognises theft. Item-handling results "
                                "only point at people handling things at one spot.", []))


def _events(p: Parsed, scoped: list[Record], footage: list[Record], all_records: list[Record], findings: list[Finding],
            db: Session, case: Case) -> None:
    types = [t for t in p.event_types if t != "altercation"]
    if (p.event_types and not types) or (p.detection_types and not types):
        return                    # fights are answered from X3D-M predictions (_predictions), never the heuristic
    evs = [r for r in scoped if r.kind == "event" and (not types or r.event_type in types)]
    live = [e for e in evs if e.review_status != "rejected"]
    rejected = [e for e in evs if e.review_status == "rejected"]
    for e in sorted(live, key=lambda r: (r.start is None, r.start or datetime.min.replace(tzinfo=tz()))):
        cat = "supporting" if e.review_status == "confirmed" or e.certainty != "suspected" else "supporting"
        status = {"confirmed": "investigator-confirmed", "pending": "NOT yet reviewed", "flagged": "flagged for review"}
        findings.append(Finding(cat, f"{e.text} ({status.get(e.review_status, e.review_status)})", [e.cid]))
    for e in rejected:
        findings.append(Finding("contradicting", f"An investigator REJECTED this machine-flagged event: {e.text}", [e.cid]))
    if types and not live:
        if footage:
            analysed = [f for f in footage if "not analysed" not in f.text]
            if analysed:
                findings.append(Finding("contradicting" if not rejected else "insufficient",
                                        f"No {', '.join(types)} events were flagged in {len(analysed)} analysed "
                                        "recording(s) covering this scope. Heuristic detectors miss events, so absence "
                                        "of a flag is NOT proof the event did not happen — review the footage.",
                                        [f.cid for f in analysed]))
            if len(analysed) < len(footage):
                findings.append(Finding("insufficient", "Some recordings in scope have not been analysed yet.",
                                        [f.cid for f in footage if f not in analysed]))
        else:
            findings.append(Finding("insufficient", "There is no footage with a known time covering this scope.", []))
    if not types and not evs:
        appearances = [r for r in scoped if r.kind == "appearance"]
        if appearances:
            people = [a for a in appearances if a.ref.get("class_name") == "person"]
            findings.append(Finding("observation", f"No flagged events in scope, but {len(appearances)} tracked "
                                    f"appearances were detected ({len(people)} person tracks).",
                                    [a.cid for a in appearances[:25]]))
        elif not footage:
            findings.append(Finding("insufficient", "No footage with a known time covers this scope.", []))
    unknown = [r for r in all_records if r.kind == "recording" and r.start is None]
    if unknown and p.window:
        findings.append(Finding("insufficient", f"{len(unknown)} recording(s) have no known start time and could not "
                                "be placed in the requested time window. Set their start time to include them.",
                                [r.cid for r in unknown]))


def _last_seen(db: Session, focus: uuid.UUID | None, records: list[Record], findings: list[Finding]) -> None:
    if focus is None:
        findings.append(Finding("insufficient", "Select a person (track) first — tracking IDs are only valid within one "
                                "recording, so 'the person' must be chosen explicitly.", []))
        return
    linked = {str(focus)}
    from sqlalchemy import select

    from app.models import ReidCandidate
    for c in db.execute(select(ReidCandidate).where(ReidCandidate.decision == "likely_same",
                                                    (ReidCandidate.query_track_id == focus) |
                                                    (ReidCandidate.candidate_track_id == focus))).scalars():
        linked |= {str(c.query_track_id), str(c.candidate_track_id)}
    apps = [r for r in records if r.kind == "appearance" and r.track_ids and r.track_ids[0] in linked]
    timed = sorted([a for a in apps if a.end], key=lambda a: a.end)
    if not apps:
        findings.append(Finding("insufficient", "No appearance records exist for the selected track.", []))
        return
    if timed:
        last = timed[-1]
        findings.append(Finding("supporting", f"Latest appearance among the selected track and investigator-confirmed "
                                f"matches: {last.text}", [last.cid]))
    if len(linked) == 1:
        findings.append(Finding("observation", "Only the selected track is considered; no other appearances have been "
                                "confirmed as likely the same person. Use Person Search to review candidates.", []))
    untimed = [a for a in apps if not a.end]
    if untimed:
        findings.append(Finding("insufficient", "Some linked appearances are in recordings without a known start time.",
                                [a.cid for a in untimed]))


def _similar(db: Session, focus: uuid.UUID | None, records: list[Record], findings: list[Finding]) -> None:
    from sqlalchemy import select

    from app.models import ReidCandidate
    if focus is None:
        findings.append(Finding("insufficient", "Select a person (track) first, then run Person Search.", []))
        return
    cands = db.execute(select(ReidCandidate).where(ReidCandidate.query_track_id == focus)
                       .order_by(ReidCandidate.score.desc())).scalars().all()
    if not cands:
        findings.append(Finding("insufficient", "No similarity search has been run for this track yet.", []))
        return
    by_track = {r.track_ids[0]: r for r in records if r.kind == "appearance" and r.track_ids}
    cams: dict[str, list] = {}
    for c in cands[:20]:
        rec = by_track.get(str(c.candidate_track_id))
        if rec:
            cams.setdefault(rec.camera or "unknown", []).append((c, rec))
    for cam, items in cams.items():
        best = items[0]
        decided = [i for i in items if i[0].decision != "unreviewed"]
        findings.append(Finding("observation", f"{cam}: {len(items)} candidate appearance(s), best similarity "
                                f"{best[0].score:.2f} ({len(decided)} reviewed). Candidates are appearance-similarity "
                                "rankings, not identifications.", [i[1].cid for i in items[:5]]))


def _contradictions(db: Session, case: Case, records: list[Record], findings: list[Finding]) -> None:
    from sqlalchemy import select

    from app.models import ReidCandidate, Recording
    found = False
    by_track = {r.track_ids[0]: r for r in records if r.kind == "appearance" and r.track_ids}
    for c in db.execute(select(ReidCandidate).where(ReidCandidate.case_id == case.id,
                                                    ReidCandidate.decision == "likely_same")).scalars():
        a, b = by_track.get(str(c.query_track_id)), by_track.get(str(c.candidate_track_id))
        if a and b and a.start and b.start and a.camera_id != b.camera_id and a.start <= (b.end or b.start) \
                and b.start <= (a.end or a.start):
            found = True
            findings.append(Finding("contradicting", "Two appearances judged 'likely the same person' overlap in time on "
                                    "different cameras. Either a camera clock is wrong or the match is wrong.",
                                    [a.cid, b.cid]))
    for rec in db.execute(select(Recording).where(Recording.case_id == case.id)).scalars():
        if rec.metadata_start and rec.reported_start and abs((aware(rec.metadata_start) -
                                                              aware(rec.reported_start)).total_seconds()) > 60:
            r = next((x for x in records if x.recording_id == str(rec.id) and x.kind == "recording"), None)
            found = True
            findings.append(Finding("contradicting", f"Recording start time entered by an investigator differs from the "
                                    f"file's embedded metadata ({local(rec.metadata_start)}).", [r.cid] if r else []))
    evs = [r for r in records if r.kind == "event"]
    for i, a in enumerate(evs):
        for b in evs[i + 1:]:
            if a.event_type == b.event_type and a.start and b.start and abs((a.start - b.start).total_seconds()) < 30 \
                    and {a.review_status, b.review_status} == {"confirmed", "rejected"}:
                found = True
                findings.append(Finding("contradicting", "Events of the same type within 30 s were reviewed differently "
                                        "(one confirmed, one rejected).", [a.cid, b.cid]))
    unknown = [r for r in records if r.kind == "recording" and r.start is None]
    if unknown:
        findings.append(Finding("insufficient", "Recordings without a known start time cannot be cross-checked.",
                                [r.cid for r in unknown]))
    if not found:
        findings.append(Finding("observation", "No contradictions were found by the automatic checks (overlapping "
                                "confirmed matches across cameras, metadata vs entered start time, conflicting reviews). "
                                "These checks are limited; they do not compare what the footage shows.", []))


def _gap_findings(g: dict, findings: list[Finding]) -> None:
    if not g.get("covered"):
        findings.append(Finding("insufficient", "No footage with a known time covers the requested period.", []))
    for gap in g.get("gaps", []):
        findings.append(Finding("insufficient", f"No footage from {local(datetime.fromisoformat(gap['start']))} to "
                                f"{local(datetime.fromisoformat(gap['end']))} ({gap['seconds'] / 60:.1f} min).", []))
    if g.get("unknown_time_recordings"):
        findings.append(Finding("insufficient", f"{len(g['unknown_time_recordings'])} recording(s) have unknown start "
                                "times and are excluded from coverage.", []))


def _chronology(scoped: list[Record], findings: list[Finding]) -> None:
    timed = sorted([r for r in scoped if r.start and r.kind in ("recording", "event", "match")
                    and r.review_status != "rejected"], key=lambda r: r.start)
    for r in timed[:60]:
        findings.append(Finding("supporting" if r.kind == "event" else "observation", r.text, [r.cid]))
    people = [r for r in scoped if r.kind == "appearance" and r.ref.get("class_name") == "person"]
    if people:
        findings.append(Finding("observation", f"{len(people)} person appearance tracks are in scope (not individually "
                                "listed; tracks are per-recording and are not identities).", [p.cid for p in people[:15]]))
    if not timed:
        untimed = [r for r in scoped if r.kind in ("event", "detection")]
        findings.append(Finding("insufficient", "No record has a known wall-clock time, so no chronology can be built"
                                + (". Results are listed with their position in each recording; set each recording's "
                                   "start time to place them in time." if untimed else "."), []))


def _summary(p: Parsed, findings: list[Finding]) -> str:
    counts = {c: sum(1 for f in findings if f.category == c) for c in
              ("supporting", "contradicting", "insufficient", "unverifiable")}
    parts = [f"{v} {k}" for k, v in counts.items() if v]
    return f"Intent: {p.intent.replace('_', ' ')}. Findings: {', '.join(parts) or 'none'}."
