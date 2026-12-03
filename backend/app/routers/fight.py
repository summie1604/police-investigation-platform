"""Fight-detection investigation API (docs/19): recording overview, investigator labels, AI Detection Analyst,
AI Detection Analysis dashboard, Detection Analysis Reports, still frames. Case access control as everywhere."""

from __future__ import annotations

import csv
import io
import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, storage
from app.db import get_db
from app.models import (AnalystFinding, CaseMember, DetectionReport, EvidenceItem, FightLabel, Recording, User,
                        X3dRun)
from app.routers.common import load, range_response
from app.security.deps import AuthContext, check_case_access, require_password_current
from app.services import analyst, detection_report, fight
from app.services import experimental_x3d as x3d

router = APIRouter(prefix="/api", tags=["fight-detection"])


class ReviewIn(BaseModel):
    run_id: uuid.UUID
    start: float
    end: float
    decision: str
    comment: str | None = Field(None, max_length=4000)


class MissedIn(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    comment: str | None = Field(None, max_length=4000)


class CommentIn(BaseModel):
    comment: str | None = Field(None, max_length=4000)


class FindingReviewIn(BaseModel):
    decision: str
    comment: str | None = Field(None, max_length=4000)


def _rec(db: Session, auth: AuthContext, rid: uuid.UUID, cap: str = "view") -> Recording:
    return load(db, auth, "recording", rid, cap)


# ---------------------------------------------------------------- recording workspace
@router.get("/recordings/{recording_id}/fight-detection")
def overview(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    rec = _rec(db, auth, recording_id)
    st, av = x3d.setting(db), x3d.availability()
    return {**fight.overview(db, rec),
            "settings": {"detector_enabled": st["enabled"], "detector_available": av["available"],
                         "detector_problems": av["problems"], "analyst_enabled": analyst.setting(db)["enabled"],
                         "vision_enabled": analyst.setting(db)["vision_enabled"]},
            "technical": {"model_name": x3d.MODEL_NAME, "model_version": x3d.MODEL_VERSION,
                          "weights_sha256": av.get("weights_sha256"), "runtime": av.get("runtime"), "config": x3d.CONFIG}}


@router.post("/recordings/{recording_id}/fight-detection/run", status_code=202)
def run_detector(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    rec = _rec(db, auth, recording_id, "edit")
    if not x3d.setting(db)["enabled"]:
        raise HTTPException(403, "Fight detection is switched off by the administrator")
    av = x3d.availability()
    if not av["available"]:
        raise HTTPException(409, "Fight detection is not available on this server: " + "; ".join(av["problems"]))
    if x3d.active_run(db, rec.id):
        raise HTTPException(409, "Fight detection is already running for this recording")
    if rec.evidence.processing_status == "invalid":
        raise HTTPException(409, "Evidence is not decodable video")
    run = x3d.create_run(db, rec, auth.user)
    audit.record(db, "experimental.x3d.requested", actor=auth.user, case_id=rec.case_id, object_type="x3d_run",
                 object_id=run.id, ip=auth.ip, details={"recording_id": str(rec.id), "config_hash": run.config_hash})
    db.commit()
    return {"run_id": str(run.id), "status": run.status}


@router.post("/recordings/{recording_id}/fight-detection/reviews", status_code=201)
def review(recording_id: uuid.UUID, body: ReviewIn, auth: AuthContext = Depends(require_password_current),
           db: Session = Depends(get_db)):
    rec = _rec(db, auth, recording_id, "review")
    try:
        lb = fight.add_review(db, rec, auth.user, body.run_id, body.start, body.end, body.decision, body.comment, auth.ip)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if body.decision == "not_a_fight":
        analyst.maybe_queue(db, rec, auth.user.id)
    db.commit()
    return fight.label_out(lb, db)


@router.post("/recordings/{recording_id}/fight-detection/missed", status_code=201)
def report_missed(recording_id: uuid.UUID, body: MissedIn, auth: AuthContext = Depends(require_password_current),
                  db: Session = Depends(get_db)):
    rec = _rec(db, auth, recording_id, "review")
    try:
        lb = fight.add_missed(db, rec, auth.user, body.start, body.end, body.comment, auth.ip)
    except ValueError as e:
        raise HTTPException(422, str(e))
    analyst.maybe_queue(db, rec, auth.user.id)
    db.commit()
    return fight.label_out(lb, db)


@router.post("/fight-labels/{label_id}/withdraw", status_code=201)
def withdraw(label_id: uuid.UUID, body: CommentIn, auth: AuthContext = Depends(require_password_current),
             db: Session = Depends(get_db)):
    lb = db.get(FightLabel, label_id)
    if lb is None:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, lb.case_id, "review")
    try:
        new = fight.withdraw_missed(db, lb, auth.user, body.comment, auth.ip)
    except ValueError as e:
        raise HTTPException(409, str(e))
    db.commit()
    return fight.label_out(new, db)


@router.get("/recordings/{recording_id}/frame")
def frame(recording_id: uuid.UUID, t: float = Query(ge=0), w: int = Query(480, ge=96, le=1280),
          auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """A still JPEG at media time t, read from the original (read-only) and cached as a derived file."""
    rec = _rec(db, auth, recording_id)
    t = round(min(t, max(0.0, (rec.duration_s or t) - 0.05)), 1)
    key = storage.derived_key(rec.case_id, "frames", f"{rec.id}_{int(t * 10)}_{w}.jpg")
    if not storage.exists(key):
        import cv2
        cap = cv2.VideoCapture(str(storage.path_for(rec.evidence.storage_key)))
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, f = cap.read()
        cap.release()
        if not ok:
            raise HTTPException(404, "No frame at this time")
        f = cv2.resize(f, (w, int(w * f.shape[0] / f.shape[1])), interpolation=cv2.INTER_AREA)
        storage.store_bytes(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 82])[1].tobytes(), key)
    data = storage.path_for(key).read_bytes()
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


# ---------------------------------------------------------------- AI Detection Analyst
@router.get("/recordings/{recording_id}/detection-analysis")
def analysis(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    rec = _rec(db, auth, recording_id)
    st = analyst.setting(db)
    return {**analyst.latest(db, rec.id), "settings": {k: st[k] for k in ("enabled", "vision_enabled", "vision_model")},
            "thresholds": analyst.THRESHOLDS,
            "explain": ("The AI Detection Analyst does not detect fights. It measures the footage and explains where the "
                        "fight detector may be struggling. 'Measured' statements come from the footage; investigator "
                        "decisions are the only confirmation.")}


@router.post("/recordings/{recording_id}/detection-analysis", status_code=202)
def run_analysis(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    rec = _rec(db, auth, recording_id, "edit")
    if not analyst.setting(db)["enabled"]:
        raise HTTPException(403, "The AI Detection Analyst is switched off by the administrator")
    if analyst.active_run(db, rec.id):
        raise HTTPException(409, "An analysis is already queued or running")
    try:
        run = analyst.create_run(db, rec, auth.user.id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    audit.record(db, "analyst.requested", actor=auth.user, case_id=rec.case_id, object_type="analyst_run",
                 object_id=run.id, ip=auth.ip)
    db.commit()
    return analyst.run_out(run)


@router.post("/analyst-findings/{finding_id}/review", status_code=201)
def review_finding(finding_id: uuid.UUID, body: FindingReviewIn, auth: AuthContext = Depends(require_password_current),
                   db: Session = Depends(get_db)):
    f = db.get(AnalystFinding, finding_id)
    if f is None:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, f.case_id, "review")
    try:
        analyst.review_finding(db, f, auth.user, body.decision, body.comment, auth.ip)
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.commit()
    return analyst.finding_out(f, analyst.reviews_for(db, [f.id]).get(f.id, []), db)


# ---------------------------------------------------------------- AI Detection Analysis dashboard
def _my_cases(db: Session, user: User) -> list[uuid.UUID]:
    return [r for (r,) in db.execute(select(CaseMember.case_id).where(CaseMember.user_id == user.id))]


@router.get("/detection-analysis/overview")
def dashboard(auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """Across every case the user is a member of. Counts only; no accuracy metric without labelled test data."""
    cases = _my_cases(db, auth.user)
    if not cases:
        return {"totals": {}, "weaknesses": [], "false_alarms": [], "missed": [], "recordings": [], "metrics": None}
    runs = db.execute(select(X3dRun).where(X3dRun.case_id.in_(cases), X3dRun.status == "completed")
                      .order_by(X3dRun.created_at.desc())).scalars().all()
    latest: dict = {}
    for r in runs:
        latest.setdefault(r.recording_id, r)
    recs, totals = [], {"recordings_analysed": len(latest), "windows": 0, "high_windows": 0, "incidents": 0,
                        "confirmed": 0, "rejected": 0, "uncertain": 0, "unreviewed": 0, "missed_reported": 0}
    false_alarms, missed = [], []
    for rid, run in latest.items():
        rec = db.get(Recording, rid)
        preds = fight.predictions(db, run)
        labels = fight.labels(db, rid)
        incs = fight.incidents(db, run, preds, labels)
        mr = fight.missed_reports(db, labels)
        totals["windows"] += len(preds)
        totals["high_windows"] += sum(1 for p in preds if p.flagged)
        totals["incidents"] += len(incs)
        totals["confirmed"] += sum(1 for i in incs if i["state"] == "confirmed")
        totals["rejected"] += sum(1 for i in incs if i["state"] == "rejected")
        totals["uncertain"] += sum(1 for i in incs if i["state"] == "uncertain")
        totals["unreviewed"] += sum(1 for i in incs if i["state"] in ("potential", "under_review"))
        totals["missed_reported"] += len(mr)
        ev = rec.evidence
        base = {"recording_id": str(rid), "evidence_id": str(ev.id), "case_id": str(rec.case_id),
                "evidence_number": ev.evidence_number, "name": ev.original_filename}
        recs.append({**base, "duration_s": rec.duration_s, "incidents": len(incs), "missed": len(mr),
                     "reviewed": sum(1 for i in incs if i["review"]), "analysed_at": run.finished_at})
        an = analyst.latest(db, rid)
        for i in incs:
            if i["state"] == "rejected":
                expl = [f for f in an["findings"] if f["subject"] == "incident" and f["subject_label_id"] == i["review"]["id"]]
                false_alarms.append({**base, "incident": i, "findings": expl})
        for m in mr:
            expl = [f for f in an["findings"] if f["subject"] == "missed_report" and f["subject_label_id"] == m["id"]]
            missed.append({**base, "report": m, "findings": expl})
    return {"totals": totals, "weaknesses": analyst.weaknesses(db, cases), "false_alarms": false_alarms,
            "missed": missed, "recordings": recs,
            "metrics": None,
            "metrics_note": ("Accuracy, precision, recall and F1 are not shown: they need an independently labelled "
                             "test set. Investigator decisions here form a development dataset, not a test set.")}


@router.get("/detection-analysis/dataset")
def dataset(fmt: str = Query("json", pattern="^(json|csv)$"), auth: AuthContext = Depends(require_password_current),
            db: Session = Depends(get_db)):
    """The structured evaluation dataset built from investigator labels (current decision per item, with the
    original model snapshot). For future evaluation; nothing here retrains or changes the model."""
    cases = _my_cases(db, auth.user)
    rows = db.execute(select(FightLabel).where(FightLabel.case_id.in_(cases)).order_by(FightLabel.created_at)).scalars().all() if cases else []
    superseded = {r.supersedes_id for r in rows if r.supersedes_id}
    out = []
    for r in rows:
        if r.id in superseded or r.decision in ("withdrawn", "under_review"):
            continue
        ev = db.get(EvidenceItem, r.evidence_id)
        out.append({"label_id": str(r.id), "case_id": str(r.case_id), "evidence_number": ev.evidence_number,
                    "evidence_sha256": ev.sha256, "recording_id": str(r.recording_id), "kind": r.kind,
                    "label": {"confirmed_fight": "fight", "fight_occurred": "fight", "not_a_fight": "no_fight"}.get(r.decision, r.decision),
                    "decision": r.decision, "media_start": r.media_start, "media_end": r.media_end,
                    "model_max_score": r.model_snapshot.get("max_score"), "model_run_id": r.model_snapshot.get("run_id"),
                    "weights_sha256": r.model_snapshot.get("weights_sha256"), "comment": r.comment,
                    "labelled_at": r.created_at.isoformat()})
    audit.record(db, "fight.dataset_export", actor=auth.user, ip=auth.ip, details={"rows": len(out), "format": fmt})
    db.commit()
    if fmt == "csv":
        buf = io.StringIO()
        if out:
            w = csv.DictWriter(buf, fieldnames=list(out[0]))
            w.writeheader()
            w.writerows(out)
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=fight_evaluation_dataset.csv"})
    return {"note": "Development dataset from investigator decisions. Not an independent test set.", "rows": out}


# ---------------------------------------------------------------- reports
def _report_meta(r: DetectionReport, db: Session) -> dict:
    u = db.get(User, r.generated_by)
    return {"id": str(r.id), "created_at": r.created_at, "generated_by": u.full_name if u else None,
            "content_sha256": r.content_sha256, "pdf_sha256": r.pdf_sha256, "title": r.content.get("title")}


@router.post("/recordings/{recording_id}/detection-reports", status_code=201)
def make_report(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    rec = _rec(db, auth, recording_id, "edit")
    content = detection_report.build(db, rec, auth.user)
    pdf = detection_report.render_pdf(content)
    rid = uuid.uuid4()
    key = storage.derived_key(rec.case_id, "detection_reports", f"{rid}.pdf")
    sha, _ = storage.store_bytes(pdf, key)
    r = DetectionReport(id=rid, case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id,
                        content=json.loads(json.dumps(content, default=str)), content_sha256=detection_report.digest(content),
                        pdf_key=key, pdf_sha256=sha, generated_by=auth.user.id)
    db.add(r)
    audit.record(db, "detection_report.generate", actor=auth.user, case_id=rec.case_id, object_type="detection_report",
                 object_id=rid, ip=auth.ip, details={"pdf_sha256": sha})
    db.commit()
    return {**_report_meta(r, db), "content": r.content}


@router.get("/recordings/{recording_id}/detection-reports")
def list_reports(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    rec = _rec(db, auth, recording_id)
    rows = db.execute(select(DetectionReport).where(DetectionReport.recording_id == rec.id)
                      .order_by(DetectionReport.created_at.desc())).scalars().all()
    return [_report_meta(r, db) for r in rows]


def _get_report(db, auth, report_id) -> DetectionReport:
    r = db.get(DetectionReport, report_id)
    if r is None:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, r.case_id)
    return r


@router.get("/detection-reports/{report_id}")
def get_report(report_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    r = _get_report(db, auth, report_id)
    return {**_report_meta(r, db), "content": r.content}


@router.get("/detection-reports/{report_id}/pdf")
def report_pdf(report_id: uuid.UUID, request: Request, auth: AuthContext = Depends(require_password_current),
               db: Session = Depends(get_db)):
    r = _get_report(db, auth, report_id)
    if storage.sha256_of(r.pdf_key) != r.pdf_sha256:
        raise HTTPException(500, "Stored report PDF failed its integrity check")
    audit.record(db, "detection_report.export", actor=auth.user, case_id=r.case_id, object_type="detection_report",
                 object_id=r.id, ip=auth.ip, details={"format": "pdf"})
    db.commit()
    return range_response(request, r.pdf_key, "application/pdf", f"detection_report_{str(r.id)[:8]}.pdf", attachment=True)


@router.get("/detection-reports/{report_id}/json")
def report_json(report_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    r = _get_report(db, auth, report_id)
    audit.record(db, "detection_report.export", actor=auth.user, case_id=r.case_id, object_type="detection_report",
                 object_id=r.id, ip=auth.ip, details={"format": "json"})
    db.commit()
    return Response(json.dumps({**_report_meta(r, db), "content": r.content}, default=str, indent=2),
                    media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename=detection_report_{str(r.id)[:8]}.json"})
