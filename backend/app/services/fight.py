"""Fight-detection investigation layer (docs/19): turns stored X3D-M predictions into incidents an investigator can
review, and records investigator decisions as append-only labels.

X3D-M is the ONLY source of fight scores. Incidents are the original alert grouping of the latest completed X3D-M run
(windows >= 0.7, merged within 20 s; experimental_x3d.original_episodes). Nothing here changes the model, its
threshold or its predictions. Investigator labels are the only ground truth the system knows about.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.models import (AnalystRun, FightLabel, Recording, User, X3dPrediction, X3dRun)
from app.services import experimental_x3d as x3d

# Investigator decisions on a potential incident (the brief's four plus an explicit "under review" hold).
DECISIONS = {
    "under_review": "Under review",
    "confirmed_fight": "Confirmed fight",
    "not_a_fight": "Not a fight",
    "uncertain": "Uncertain",
    "insufficient_footage": "Insufficient footage",
}
MISSED_DECISIONS = {"fight_occurred": "Fight occurred (reported missed)", "withdrawn": "Report withdrawn"}
STATE = {None: "potential", "under_review": "under_review", "confirmed_fight": "confirmed", "not_a_fight": "rejected",
         "uncertain": "uncertain", "insufficient_footage": "uncertain"}

# Plain-language bands for DISPLAY ONLY. The detection threshold stays the original 0.7: only windows >= 0.7 form
# incidents. The 0.9 line only splits "strong" from "possible" wording; it never changes what is flagged.
STRONG = 0.9


def indication(score: float) -> dict:
    thr = x3d.CONFIG["review_threshold"]
    if score >= STRONG:
        level, text = "strong", "Strong fight indication"
    elif score >= thr:
        level, text = "possible", "Possible fight activity"
    else:
        level, text = "low", "Low fight indication"
    return {"level": level, "label": text, "score": round(score, 3)}


def latest_run(db: Session, recording_id: uuid.UUID, completed: bool = True) -> X3dRun | None:
    q = select(X3dRun).where(X3dRun.recording_id == recording_id)
    if completed:
        q = q.where(X3dRun.status == "completed")
    return db.execute(q.order_by(X3dRun.created_at.desc()).limit(1)).scalars().first()


def predictions(db: Session, run: X3dRun) -> list[X3dPrediction]:
    return db.execute(select(X3dPrediction).where(X3dPrediction.run_id == run.id)
                      .order_by(X3dPrediction.window_start)).scalars().all()


def labels(db: Session, recording_id: uuid.UUID) -> list[FightLabel]:
    return db.execute(select(FightLabel).where(FightLabel.recording_id == recording_id)
                      .order_by(FightLabel.created_at)).scalars().all()


def _same(a: float, b: float) -> bool:
    return abs(a - b) < 1e-3


def current(chain: list[FightLabel]) -> FightLabel | None:
    """The newest label of a chain is the current decision; older rows are kept as history."""
    return chain[-1] if chain else None


def label_out(lb: FightLabel, db: Session) -> dict:
    u = db.get(User, lb.created_by)
    return {"id": str(lb.id), "kind": lb.kind, "decision": lb.decision,
            "decision_label": (DECISIONS | MISSED_DECISIONS).get(lb.decision, lb.decision),
            "media_start": lb.media_start, "media_end": lb.media_end, "run_id": str(lb.run_id) if lb.run_id else None,
            "comment": lb.comment, "model_snapshot": lb.model_snapshot,
            "supersedes_id": str(lb.supersedes_id) if lb.supersedes_id else None,
            "by": u.full_name if u else None, "at": lb.created_at}


def incidents(db: Session, run: X3dRun, preds: list[X3dPrediction] | None = None,
              all_labels: list[FightLabel] | None = None) -> list[dict]:
    preds = preds if preds is not None else predictions(db, run)
    all_labels = all_labels if all_labels is not None else labels(db, run.recording_id)
    from app.services import fight_corroboration as fc
    # Roadmap Phase 2: the rule is the one frozen into this run when it was created, and once both the run and
    # detection/tracking have finished the measurements are frozen too. Changing the setting later affects new runs
    # only. A run without frozen measurements (tracking still running) is measured live and marked "frozen": false.
    cor = run.corroboration or {}
    rule_name = cor.get("rule") or "none"
    rule = fc.V1 if rule_name == "none" else fc.CANDIDATES.get(rule_name, fc.V1)
    frozen = cor.get("incidents") or {}
    people = None
    out = []
    for n, e in enumerate(x3d.episodes(preds), start=1):
        key = f"{run.id}:{e['start']:.3f}:{e['end']:.3f}"
        if key in frozen:
            fz = frozen[key]
            feats, passed, obs = fz["measures"], fz["passed"], fz["observations"]
        else:
            if people is None:                 # measured from stored person tracks (only when an incident exists)
                people = _people(db, run.recording_id)
            feats = fc.features(e["start"], e["end"], [(p.window_start, p.window_end, p.violent_score) for p in preds],
                                people, x3d.CONFIG["review_threshold"])
            passed, obs = fc.passes(feats, rule), fc.explain(feats)
        windows = [p for p in preds if p.window_start < e["end"] and p.window_end > e["start"]]
        chain = [lb for lb in all_labels if lb.kind == "incident_review" and lb.run_id == run.id
                 and _same(lb.media_start, e["start"]) and _same(lb.media_end, e["end"])]
        cur = current(chain)
        out.append({
            "key": key, "number": n, "run_id": str(run.id),
            "start": e["start"], "end": e["end"], "duration": round(e["end"] - e["start"], 2),
            "peak": round(e["peak"], 4), "peak_start": e["peak_start"], "positive_windows": e["windows"],
            "indication": indication(e["peak"]),
            "windows": [{"start": p.window_start, "end": p.window_end, "score": round(p.violent_score, 4),
                         "flagged": p.flagged} for p in windows],
            "state": STATE.get(cur.decision if cur else None, "potential"),
            # measured corroboration; with rule "none" every incident passes (original behaviour)
            "corroboration": {"rule": rule_name, "passed": passed, "measures": feats, "observations": obs,
                              "frozen": key in frozen, "rule_backfilled": bool(cor.get("backfilled"))},
            "review": label_out(cur, db) if cur else None,
            "history": [label_out(lb, db) for lb in chain],
        })
    return out


def _people(db: Session, recording_id: uuid.UUID):
    from sqlalchemy import text as _t
    from app.services import fight_corroboration as fc
    return fc.people_by_time(db.execute(_t(
        "SELECT o.media_t, o.x1, o.y1, o.x2, o.y2 FROM track_observations o JOIN tracks k ON k.id = o.track_id "
        "WHERE o.recording_id = :r AND k.class_name = 'person'"), {"r": recording_id}).all())


def freeze_corroboration(db: Session, run: X3dRun) -> bool:
    """Freeze this run's corroboration measurements, once the run is complete and detection/tracking has finished.
    Idempotent; returns True when it froze them now. The caller commits."""
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import flag_modified
    cor = dict(run.corroboration or {"rule": "none", "backfilled": True})
    if cor.get("incidents") is not None or run.status != "completed":
        return False
    rec = db.get(Recording, run.recording_id)
    if rec is None or rec.evidence.processing_status != "analysed":
        return False                            # no tracks yet: measuring now would freeze "no people in view"
    run.corroboration = {**cor, "incidents": {}}   # measure live against the frozen rule, then store
    live = incidents(db, run)
    cor["incidents"] = {i["key"]: {k: i["corroboration"][k] for k in ("passed", "measures", "observations")} for i in live}
    cor["frozen_at"] = datetime.now(timezone.utc).isoformat()
    run.corroboration = cor
    flag_modified(run, "corroboration")
    return True


def snapshot(preds: list[X3dPrediction], start: float, end: float, run: X3dRun | None) -> dict:
    """The original model output covering [start, end], frozen into a label at decision time."""
    ws = [p for p in preds if p.window_start < end and p.window_end > start]
    return {"run_id": str(run.id) if run else None, "weights_sha256": run.weights_sha256 if run else None,
            "config_hash": run.config_hash if run else None, "threshold": x3d.CONFIG["review_threshold"],
            "max_score": round(max((p.violent_score for p in ws), default=0.0), 4),
            "windows": [{"id": str(p.id), "start": p.window_start, "end": p.window_end,
                         "score": round(p.violent_score, 4), "flagged": p.flagged} for p in ws]}


def add_review(db: Session, rec: Recording, user: User, run_id: uuid.UUID, start: float, end: float,
               decision: str, comment: str | None, ip: str | None) -> FightLabel:
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
    run = db.get(X3dRun, run_id)
    if run is None or run.recording_id != rec.id or run.status != "completed":
        raise ValueError("unknown or incomplete X3D-M run for this recording")
    preds = predictions(db, run)
    if not any(_same(e["start"], start) and _same(e["end"], end) for e in x3d.episodes(preds)):
        raise ValueError("no X3D-M incident with these times in this run")
    prev = [lb for lb in labels(db, rec.id) if lb.kind == "incident_review" and lb.run_id == run.id
            and _same(lb.media_start, start) and _same(lb.media_end, end)]
    lb = FightLabel(case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id, run_id=run.id,
                    kind="incident_review", decision=decision, media_start=start, media_end=end,
                    model_snapshot=snapshot(preds, start, end, run), comment=(comment or "").strip() or None,
                    supersedes_id=prev[-1].id if prev else None, created_by=user.id)
    db.add(lb)
    db.flush()
    audit.record(db, "fight.review", actor=user, case_id=rec.case_id, object_type="fight_label", object_id=lb.id,
                 ip=ip, details={"decision": decision, "start": start, "end": end, "run_id": str(run.id),
                                 "supersedes": str(lb.supersedes_id) if lb.supersedes_id else None})
    return lb


def add_missed(db: Session, rec: Recording, user: User, start: float, end: float, comment: str | None,
               ip: str | None) -> FightLabel:
    dur = rec.duration_s or 0
    if not (0 <= start < end) or (dur and end > dur + 0.5):
        raise ValueError("the reported time range must lie inside the recording")
    run = latest_run(db, rec.id)
    preds = predictions(db, run) if run else []
    lb = FightLabel(case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id,
                    run_id=run.id if run else None, kind="missed_incident", decision="fight_occurred",
                    media_start=round(start, 2), media_end=round(end, 2), model_snapshot=snapshot(preds, start, end, run),
                    comment=(comment or "").strip() or None, created_by=user.id)
    db.add(lb)
    db.flush()
    audit.record(db, "fight.missed_reported", actor=user, case_id=rec.case_id, object_type="fight_label",
                 object_id=lb.id, ip=ip, details={"start": start, "end": end, "max_score": lb.model_snapshot["max_score"]})
    return lb


def withdraw_missed(db: Session, lb: FightLabel, user: User, comment: str | None, ip: str | None) -> FightLabel:
    if lb.kind != "missed_incident":
        raise ValueError("only missed-incident reports can be withdrawn")
    chain_newest = [x for x in labels(db, lb.recording_id) if x.supersedes_id == lb.id]
    if chain_newest or lb.decision == "withdrawn":
        raise ValueError("this report has already been superseded")
    new = FightLabel(case_id=lb.case_id, evidence_id=lb.evidence_id, recording_id=lb.recording_id, run_id=lb.run_id,
                     kind="missed_incident", decision="withdrawn", media_start=lb.media_start, media_end=lb.media_end,
                     model_snapshot=lb.model_snapshot, comment=(comment or "").strip() or None, supersedes_id=lb.id,
                     created_by=user.id)
    db.add(new)
    db.flush()
    audit.record(db, "fight.missed_withdrawn", actor=user, case_id=lb.case_id, object_type="fight_label",
                 object_id=new.id, ip=ip, details={"withdraws": str(lb.id)})
    return new


def missed_reports(db: Session, all_labels: list[FightLabel]) -> list[dict]:
    """Current (not withdrawn, not superseded) missed-incident reports."""
    superseded = {lb.supersedes_id for lb in all_labels if lb.supersedes_id}
    return [label_out(lb, db) for lb in all_labels
            if lb.kind == "missed_incident" and lb.decision == "fight_occurred" and lb.id not in superseded]


def overview(db: Session, rec: Recording) -> dict:
    """Everything the investigation workspace needs for one recording, from stored data only."""
    run = latest_run(db, rec.id)
    pending = latest_run(db, rec.id, completed=False)
    all_labels = labels(db, rec.id)
    preds = predictions(db, run) if run else []
    incs = incidents(db, run, preds, all_labels) if run else []
    counts = {s: sum(1 for i in incs if i["state"] == s) for s in ("potential", "under_review", "confirmed", "rejected", "uncertain")}
    ar = db.execute(select(AnalystRun).where(AnalystRun.recording_id == rec.id)
                    .order_by(AnalystRun.created_at.desc()).limit(1)).scalars().first()
    ev = rec.evidence
    return {
        "recording": {"id": str(rec.id), "evidence_id": str(ev.id), "evidence_number": ev.evidence_number,
                      "name": ev.original_filename, "description": ev.description, "camera": rec.camera_label,
                      "duration_s": rec.duration_s, "width": rec.width, "height": rec.height, "fps": rec.fps,
                      "processing_status": ev.processing_status, "playback_status": rec.playback_status,
                      "case_id": str(rec.case_id)},
        "detector": {"name": "X3D-M", "status": pending.status if pending and pending.status in ("queued", "running") else
                     (run.status if run else "not_run"),
                     "active_run_id": str(pending.id) if pending and pending.status in ("queued", "running") else None,
                     "last_failed": pending.message if pending and pending.status == "failed" and (not run or pending.created_at > run.created_at) else None,
                     "run_id": str(run.id) if run else None, "finished_at": run.finished_at if run else None,
                     "windows_scored": run.windows_scored if run else 0},
        "windows": [{"start": p.window_start, "end": p.window_end, "score": round(p.violent_score, 4)} for p in preds],
        "incidents": incs,
        "counts": {"identified": len(incs), "awaiting_review": counts["potential"] + counts["under_review"],
                   "confirmed": counts["confirmed"], "rejected": counts["rejected"], "uncertain": counts["uncertain"],
                   "under_review": counts["under_review"]},
        "missed_reports": missed_reports(db, all_labels),
        "analysis": {"run_id": str(ar.id), "status": ar.status, "finished_at": ar.finished_at,
                     "stale": bool(run and ar.x3d_run_id != run.id) or ar.labels_seen != len(all_labels)} if ar else None,
        "thresholds": {"incident": x3d.CONFIG["review_threshold"], "strong_wording": STRONG, "merge_s": x3d.CONFIG["merge_s"]},
        "explain": ("Scores come from the X3D-M fight detector. They show how strongly the detector reacted to a "
                    "4-second stretch of footage. They are not a probability that a fight happened, not proof, and "
                    "say nothing about anyone's guilt. Only an investigator's review confirms an incident."),
    }
