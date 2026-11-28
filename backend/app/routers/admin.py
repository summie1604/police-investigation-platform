"""Dashboard, audit log access, system settings."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import (AuditEntry, Camera, Case, CaseMember, EvidenceItem, Event, GlobalRole, Job, SystemSetting)
from app.schemas import SettingIn
from app.security.deps import AuthContext, require_password_current, require_role

router = APIRouter(prefix="/api", tags=["admin"])

ALLOWED_SETTINGS = {
    "llm": {"provider": {"none", "ollama", "auto", "external"}},
    "retention": None,
}


@router.get("/dashboard")
def dashboard(auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    my_cases = select(CaseMember.case_id).where(CaseMember.user_id == auth.user.id)
    active = db.execute(select(Case).where(Case.id.in_(my_cases), Case.status.in_(
        ["open", "under_investigation", "pending_review"])).order_by(Case.updated_at.desc()).limit(20)).scalars().all()
    recent = db.execute(select(Case, CaseMember.last_accessed_at).join(CaseMember, CaseMember.case_id == Case.id)
                        .where(CaseMember.user_id == auth.user.id, CaseMember.last_accessed_at.is_not(None))
                        .order_by(CaseMember.last_accessed_at.desc()).limit(8)).all()
    processing = db.execute(select(EvidenceItem).where(EvidenceItem.case_id.in_(my_cases), EvidenceItem.processing_status.in_(
        ["queued", "processing", "failed"])).order_by(EvidenceItem.uploaded_at.desc()).limit(20)).scalars().all()
    jobs = db.execute(select(Job).where(Job.case_id.in_(my_cases), Job.status.in_(["queued", "running"]))).scalars().all()
    pending = db.execute(select(Event.case_id, func.count()).where(Event.case_id.in_(my_cases),
                                                                   Event.review_status == "pending")
                         .group_by(Event.case_id)).all()
    cams = db.execute(select(Camera)).scalars().all()
    by_id = {c.id: c for c in active}
    return {
        "active_cases": [{"id": str(c.id), "case_number": c.case_number, "title": c.title, "status": c.status,
                          "updated_at": c.updated_at} for c in active],
        "recent_cases": [{"id": str(c.id), "case_number": c.case_number, "title": c.title, "last_accessed_at": t}
                         for c, t in recent],
        "processing": [{"id": str(e.id), "case_id": str(e.case_id), "evidence_number": e.evidence_number,
                        "filename": e.original_filename, "status": e.processing_status, "message": e.status_message}
                       for e in processing],
        "jobs": [{"id": str(j.id), "case_id": str(j.case_id), "type": j.job_type, "status": j.status,
                  "progress": j.progress, "message": j.message} for j in jobs],
        "pending_reviews": [{"case_id": str(cid), "case_number": by_id[cid].case_number if cid in by_id else None,
                             "count": n} for cid, n in pending],
        "cameras": {"total": len(cams), "online": sum(c.status == "online" for c in cams),
                    "offline": sum(c.status in ("offline", "error") for c in cams),
                    "recording": sum(c.recording_active for c in cams), "analysing": sum(c.analysis_active for c in cams)},
    }


@router.get("/audit")
def audit_log(limit: int = 200, action: str | None = None, auth: AuthContext = Depends(require_role(GlobalRole.admin)),
              db: Session = Depends(get_db)):
    q = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(min(limit, 5000))
    if action:
        q = q.where(AuditEntry.action == action)
    return [{"id": r.id, "at": r.at, "actor": r.actor_username, "action": r.action, "case_id": r.case_id,
             "object_type": r.object_type, "object_id": r.object_id, "ip": r.ip_address, "outcome": r.outcome,
             "details": r.details, "entry_hash": r.entry_hash} for r in db.execute(q).scalars()]


@router.post("/audit/verify")
def audit_verify(auth: AuthContext = Depends(require_role(GlobalRole.admin, GlobalRole.supervisor)),
                 db: Session = Depends(get_db)):
    return audit.verify_chain(db)


@router.get("/settings")
def get_settings_(auth: AuthContext = Depends(require_role(GlobalRole.admin)), db: Session = Depends(get_db)):
    from app.assistant.llm import llm_settings, ollama_available
    from app.config import get_settings
    s = get_settings()
    return {"llm": llm_settings(db), "ollama_reachable": ollama_available(), "ollama_model": s.ollama_model,
            "external_configured": bool(s.external_llm_url and s.external_llm_api_key),
            "display_timezone": s.display_timezone, "yolo_model": s.yolo_model, "sample_fps": s.sample_fps,
            "appearance_backend": s.appearance_backend}


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingIn, auth: AuthContext = Depends(require_role(GlobalRole.admin)),
                db: Session = Depends(get_db)):
    if key not in ALLOWED_SETTINGS:
        raise HTTPException(404, "Unknown setting")
    if key == "llm":
        p = body.value.get("provider")
        if p not in ALLOWED_SETTINGS["llm"]["provider"]:
            raise HTTPException(422, "provider must be none, ollama, auto or external")
        if p == "external" and not body.value.get("external_enabled"):
            raise HTTPException(422, "Selecting the external provider requires external_enabled=true "
                                     "(acknowledging that minimised case text will leave this server)")
        body.value = {k: body.value[k] for k in ("provider", "external_enabled", "external_include_notes")
                      if k in body.value}
    row = db.get(SystemSetting, key)
    before = row.value if row else None
    if row:
        row.value, row.updated_by = body.value, auth.user.id
    else:
        db.add(SystemSetting(key=key, value=body.value, updated_by=auth.user.id))
    audit.record(db, "settings.update", actor=auth.user, object_type="setting", object_id=key, ip=auth.ip,
                 details={"before": before, "after": body.value})
    db.commit()
    return {"ok": True, "value": body.value}
