"""Case assistant and investigation reports."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, storage
from app.assistant import service as assistant
from app.db import get_db
from app.models import AssistantMessage, Case, EvidenceItem, Report, ReportVersion, User
from app.reports import builder
from app.routers.common import load, range_response
from app.schemas import AskIn, ReportCreate, ReportVersionIn
from app.security.deps import AuthContext, check_case_access, require_password_current
from app.services import evidence as ev_svc

router = APIRouter(prefix="/api", tags=["assistant", "reports"])


def _msg(m: AssistantMessage) -> dict:
    return {"id": str(m.id), "question": m.question, "mode": m.mode, "provider": m.provider,
            "created_at": m.created_at, **m.payload}


@router.post("/cases/{case_id}/assistant/ask")
def ask(case_id: uuid.UUID, body: AskIn, auth: AuthContext = Depends(require_password_current),
        db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id, "review")
    if body.focus_track_id:
        load(db, auth, "track", body.focus_track_id)  # must belong to a case the user can see
        from app.models import Track
        if db.get(Track, body.focus_track_id).case_id != case_id:
            raise HTTPException(400, "Selected track is not part of this case")
    return _msg(assistant.ask(db, db.get(Case, case_id), auth.user, body.question, body.focus_track_id, auth.ip))


@router.get("/cases/{case_id}/assistant/messages")
def messages(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    rows = db.execute(select(AssistantMessage).where(AssistantMessage.case_id == case_id)
                      .order_by(AssistantMessage.created_at)).scalars()
    return [_msg(m) for m in rows]


@router.get("/assistant/status")
def assistant_status(auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    from app.assistant import llm
    p = llm.choose_provider(db)
    return {"provider": p, "external": p == "external",
            "warning": "External LLM is enabled: minimised case text is sent outside this server." if p == "external" else None}


# ---------------------------------------------------------------- reports
def _version_meta(v: ReportVersion, db: Session) -> dict:
    u = db.get(User, v.generated_by)
    return {"id": str(v.id), "version": v.version, "generated_at": v.generated_at, "generated_by": u.full_name,
            "pdf_sha256": v.pdf_sha256, "has_pdf": bool(v.pdf_key)}


@router.get("/cases/{case_id}/reports")
def list_reports(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    return [{"id": str(r.id), "title": r.title, "created_at": r.created_at,
             "versions": [_version_meta(v, db) for v in r.versions]}
            for r in db.execute(select(Report).where(Report.case_id == case_id).order_by(Report.created_at)).scalars()]


@router.post("/cases/{case_id}/reports", status_code=201)
def create_report(case_id: uuid.UUID, body: ReportCreate, auth: AuthContext = Depends(require_password_current),
                  db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id, "edit")
    r = Report(case_id=case_id, title=body.title, created_by=auth.user.id)
    db.add(r)
    db.flush()
    audit.record(db, "report.create", actor=auth.user, case_id=case_id, object_type="report", object_id=r.id, ip=auth.ip)
    db.commit()
    return {"id": str(r.id), "title": r.title, "versions": []}


@router.post("/reports/{report_id}/versions", status_code=201)
def new_version(report_id: uuid.UUID, body: ReportVersionIn, auth: AuthContext = Depends(require_password_current),
                db: Session = Depends(get_db)):
    """Snapshot the case into a new immutable report version and render its PDF."""
    report = load(db, auth, "report", report_id, "edit")
    case = db.get(Case, report.case_id)
    content = builder.build_content(db, case, auth.user, investigator_summary=body.investigator_summary,
                                    investigator_conclusions=body.investigator_conclusions,
                                    include_ai=body.include_ai_observations, include_rejected=body.include_rejected_events)
    version = builder.next_version(db, report)
    pdf = builder.render_pdf(content, version, report.title)
    v = ReportVersion(report_id=report.id, case_id=case.id, version=version, content=content,
                      investigator_summary=body.investigator_summary, investigator_conclusions=body.investigator_conclusions,
                      include_ai_observations=body.include_ai_observations, generated_by=auth.user.id)
    db.add(v)
    db.flush()
    key = storage.derived_key(case.id, "reports", f"{v.id}.pdf")
    v.pdf_sha256, _ = storage.store_bytes(pdf, key)
    v.pdf_key = key
    audit.record(db, "report.version", actor=auth.user, case_id=case.id, object_type="report_version", object_id=v.id,
                 ip=auth.ip, details={"report_id": str(report.id), "version": version, "pdf_sha256": v.pdf_sha256})
    db.commit()
    return {**_version_meta(v, db), "content": content}


@router.get("/report-versions/{version_id}")
def get_version(version_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    v = load(db, auth, "report_version", version_id)
    return {**_version_meta(v, db), "content": v.content}


@router.get("/report-versions/{version_id}/pdf")
def export_pdf(version_id: uuid.UUID, request: Request, auth: AuthContext = Depends(require_password_current),
               db: Session = Depends(get_db)):
    v = load(db, auth, "report_version", version_id)
    if storage.sha256_of(v.pdf_key) != v.pdf_sha256:
        raise HTTPException(500, "Stored report PDF failed its integrity check")
    audit.record(db, "report.export", actor=auth.user, case_id=v.case_id, object_type="report_version", object_id=v.id,
                 ip=auth.ip, details={"version": v.version, "pdf_sha256": v.pdf_sha256})
    for e in v.content.get("evidence_inventory", []):
        ev = db.get(EvidenceItem, uuid.UUID(e["evidence_id"]))
        if ev:
            ev_svc.custody(db, ev, "exported_in_report", auth.user, None,
                           {"report_version_id": str(v.id), "version": v.version})
    db.commit()
    return range_response(request, v.pdf_key, "application/pdf", f"report_v{v.version}.pdf", attachment=True)
