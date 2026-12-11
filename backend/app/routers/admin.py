"""Dashboard, audit log access, system settings."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit, model_licences
from app.db import get_db
from app.models import (AuditEntry, Camera, Case, CaseMember, EvidenceItem, Event, GlobalRole, Job, SystemSetting)
from app.schemas import SettingIn
from app.security.deps import AuthContext, require_password_current, require_role

router = APIRouter(prefix="/api", tags=["admin"])

ALLOWED_SETTINGS = {
    "llm": {"provider": {"none", "ollama", "auto", "external"}},
    "retention": None,
    "experimental_x3d": None,      # fight detection (X3D-M); validated by app.services.experimental_x3d.validate_setting
    "detection_analyst": None,     # AI Detection Analyst; validated by app.services.analyst.validate_setting
    "experimental_weapon": None,   # experimental detectors (docs/20); validated by app.services.detectors
    "experimental_theft": None,
    "auto_investigate": None,
    "verification": None,          # second-stage visual verification (docs/23); validated by app.services.verification      # start the full investigation when video is uploaded (docs/21); {"enabled": bool}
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
    from app.config import get_settings
    return {**audit.verify_chain(db), "anchors": audit.verify_anchors(db, get_settings().audit_anchor_path)}


@router.get("/settings")
def get_settings_(auth: AuthContext = Depends(require_role(GlobalRole.admin)), db: Session = Depends(get_db)):
    from app.assistant.llm import llm_settings, ollama_available
    from app.config import get_settings
    s = get_settings()
    return {"llm": llm_settings(db), "ollama_reachable": ollama_available(), "ollama_model": s.ollama_model,
            "external_configured": bool(s.external_llm_url and s.external_llm_api_key),
            "display_timezone": s.display_timezone, "yolo_model": s.yolo_model, "sample_fps": s.sample_fps,
            "appearance_backend": s.appearance_backend,
            "model_licences": model_licences.status(),
            "experimental_x3d": {**_x3d_setting(db), "availability": _x3d_availability()},
            "detection_analyst": {**_analyst_setting(db), "availability": _analyst_availability(db)},
            "experimental_detectors": _detectors_info(db),
            "auto_investigate": _auto_investigate(db),
            "verification": _verification(db)}


def _verification(db: Session) -> dict:
    from app.services import verification
    return {**verification.setting(db), "availability": verification.availability(db)}


def _auto_investigate(db: Session) -> dict:
    from app.services import investigation_overview as io
    return io.auto_setting(db)


def _detectors_info(db: Session) -> dict:
    from app.services import detectors
    return {m.SETTING_KEY: detectors.info(db, det) for det, m in detectors.REGISTRY.items()}


def _x3d_setting(db: Session) -> dict:
    from app.services import experimental_x3d
    return experimental_x3d.setting(db)


def _x3d_availability() -> dict:
    from app.services import experimental_x3d
    return experimental_x3d.availability()


def _analyst_setting(db: Session) -> dict:
    from app.services import analyst
    return analyst.setting(db)


def _analyst_availability(db: Session) -> dict:
    from app.services import analyst
    return analyst.availability(db)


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
    if key == "detection_analyst":
        from app.services import analyst
        try:
            body.value = analyst.validate_setting(body.value)
        except ValueError as e:
            raise HTTPException(422, str(e))
    from app.services import detectors
    if (dm := detectors.by_setting_key(key)) is not None:
        try:
            body.value = detectors.validate_setting(dm.DETECTOR, body.value)
        except ValueError as e:
            raise HTTPException(422, str(e))
    if key == "verification":
        from app.services import verification
        try:
            # partial updates merge into the stored value, so two quick edits never overwrite each other
            old = (db.get(SystemSetting, key).value if db.get(SystemSetting, key) else {}) or {}
            old_cats = {c: x for c, x in (old.get("categories") or {}).items() if c in verification.CATEGORIES}
            new = {**old, **body.value, "categories": old_cats}
            if isinstance(body.value.get("categories"), dict):
                new["categories"] = {**old_cats, **body.value["categories"]}
            body.value = verification.validate_setting(new)
        except ValueError as e:
            raise HTTPException(422, str(e))
    if key == "auto_investigate":
        if set(body.value) - {"enabled"} or not isinstance(body.value.get("enabled"), bool):
            raise HTTPException(422, "auto_investigate takes {\"enabled\": true|false}")
    if key == "experimental_x3d":
        from app.services import experimental_x3d
        try:
            body.value = experimental_x3d.validate_setting(body.value)
        except ValueError as e:
            raise HTTPException(422, str(e))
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
