"""Case management: cases, members, notes, history."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import (AuditEntry, Case, CaseCamera, CaseMember, CaseNote, CaseRole, EvidenceItem, Event, GlobalRole,
                        User, utcnow)
from app.schemas import CaseCreate, CaseOut, CaseUpdate, MemberIn, MemberOut, NoteIn, NoteOut
from app.security.deps import AuthContext, can, check_case_access, require_password_current, require_role

router = APIRouter(prefix="/api/cases", tags=["cases"])

# Allowed status transitions (anything → archived needs lead; reopening a closed case needs lead).
TRANSITIONS = {
    "open": {"under_investigation", "pending_review", "closed"},
    "under_investigation": {"open", "pending_review", "closed"},
    "pending_review": {"under_investigation", "closed"},
    "closed": {"under_investigation", "archived"},
    "archived": {"closed"},
}


def _case_out(db: Session, case: Case, member: CaseMember | None) -> CaseOut:
    out = CaseOut.model_validate(case)
    out.my_role = member.case_role if member else None
    out.evidence_count = db.execute(select(func.count()).select_from(EvidenceItem)
                                    .where(EvidenceItem.case_id == case.id)).scalar()
    out.pending_reviews = db.execute(select(func.count()).select_from(Event).where(
        Event.case_id == case.id, Event.review_status == "pending")).scalar()
    return out


@router.get("", response_model=list[CaseOut])
def list_cases(status: str | None = None, q: str | None = None, auth: AuthContext = Depends(require_password_current),
               db: Session = Depends(get_db)):
    stmt = select(Case, CaseMember).join(CaseMember, CaseMember.case_id == Case.id).where(CaseMember.user_id == auth.user.id)
    if status:
        stmt = stmt.where(Case.status == status)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(Case.title).like(like) | func.lower(Case.case_number).like(like))
    rows = db.execute(stmt.order_by(Case.updated_at.desc())).all()
    return [_case_out(db, c, m) for c, m in rows]


@router.post("", response_model=CaseOut, status_code=201)
def create_case(body: CaseCreate, auth: AuthContext = Depends(require_role(GlobalRole.investigator, GlobalRole.supervisor)),
                db: Session = Depends(get_db)):
    if db.execute(select(Case).where(Case.case_number == body.case_number)).scalar_one_or_none():
        raise HTTPException(409, "Case number already exists")
    case = Case(**body.model_dump(), created_by=auth.user.id)
    db.add(case)
    db.flush()
    member = CaseMember(case_id=case.id, user_id=auth.user.id, case_role=CaseRole.lead.value, added_by=auth.user.id)
    db.add(member)
    audit.record(db, "case.create", actor=auth.user, case_id=case.id, object_type="case", object_id=case.id,
                 ip=auth.ip, details={"case_number": case.case_number, "title": case.title})
    db.commit()
    return _case_out(db, case, member)


@router.get("/{case_id}", response_model=CaseOut)
def get_case(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    member = check_case_access(db, auth.user, case_id)
    member.last_accessed_at = utcnow()
    audit.record(db, "case.view", actor=auth.user, case_id=case_id, ip=auth.ip)
    db.commit()
    return _case_out(db, db.get(Case, case_id), member)


@router.patch("/{case_id}", response_model=CaseOut)
def update_case(case_id: uuid.UUID, body: CaseUpdate, auth: AuthContext = Depends(require_password_current),
                db: Session = Depends(get_db)):
    member = check_case_access(db, auth.user, case_id, "view")
    case = db.get(Case, case_id)
    changes = body.model_dump(exclude_unset=True)
    new_status = changes.pop("status", None)
    if changes and not can(member, "edit"):
        raise HTTPException(403, "Case role cannot edit case details")
    if changes and case.status == "archived":
        raise HTTPException(409, "Case is archived and read-only")
    if new_status and new_status != case.status:
        if new_status not in TRANSITIONS[case.status]:
            raise HTTPException(409, f"Cannot move case from {case.status} to {new_status}")
        lead_only = new_status in ("archived",) or case.status in ("closed", "archived")
        reviewer_ok = new_status in ("closed", "under_investigation") and case.status == "pending_review"
        if lead_only and not can(member, "manage"):
            raise HTTPException(403, "Only the case lead can archive or reopen")
        if not (can(member, "edit") or (reviewer_ok and can(member, "review"))):
            raise HTTPException(403, "Case role cannot change status")
    before = {k: str(getattr(case, k)) for k in changes}
    for k, v in changes.items():
        setattr(case, k, v)
    if new_status:
        before["status"], case.status = case.status, new_status
        changes["status"] = new_status
    audit.record(db, "case.update", actor=auth.user, case_id=case_id, object_type="case", object_id=case_id, ip=auth.ip,
                 details={"before": before, "after": {k: str(v) for k, v in changes.items()}})
    db.commit()
    return _case_out(db, case, member)


@router.get("/{case_id}/members", response_model=list[MemberOut])
def members(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    return db.execute(select(CaseMember).where(CaseMember.case_id == case_id)).scalars().all()


@router.post("/{case_id}/members", response_model=MemberOut, status_code=201)
def add_member(case_id: uuid.UUID, body: MemberIn, auth: AuthContext = Depends(require_password_current),
               db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id, "manage")
    user = db.get(User, body.user_id)
    if not user or not user.is_active:
        raise HTTPException(404, "User not found")
    if user.role == "admin" and body.case_role != "viewer":
        raise HTTPException(400, "Administrator accounts may only be added to cases as viewers")
    existing = db.execute(select(CaseMember).where(CaseMember.case_id == case_id,
                                                   CaseMember.user_id == body.user_id)).scalar_one_or_none()
    if existing:
        existing.case_role = body.case_role
        m = existing
    else:
        m = CaseMember(case_id=case_id, user_id=user.id, case_role=body.case_role, added_by=auth.user.id)
        db.add(m)
    audit.record(db, "case.member.add", actor=auth.user, case_id=case_id, object_type="user", object_id=user.id,
                 ip=auth.ip, details={"username": user.username, "case_role": body.case_role})
    db.commit()
    db.refresh(m)
    return m


@router.delete("/{case_id}/members/{user_id}")
def remove_member(case_id: uuid.UUID, user_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                  db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id, "manage")
    m = db.execute(select(CaseMember).where(CaseMember.case_id == case_id, CaseMember.user_id == user_id)).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Not found")
    leads = db.execute(select(func.count()).select_from(CaseMember).where(CaseMember.case_id == case_id,
                                                                         CaseMember.case_role == "lead")).scalar()
    if m.case_role == "lead" and leads <= 1:
        raise HTTPException(400, "A case must keep at least one lead")
    db.delete(m)
    audit.record(db, "case.member.remove", actor=auth.user, case_id=case_id, object_type="user", object_id=user_id,
                 ip=auth.ip)
    db.commit()
    return {"ok": True}


@router.get("/{case_id}/notes", response_model=list[NoteOut])
def notes(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    return db.execute(select(CaseNote).where(CaseNote.case_id == case_id).order_by(CaseNote.created_at.desc())).scalars().all()


@router.post("/{case_id}/notes", response_model=NoteOut, status_code=201)
def add_note(case_id: uuid.UUID, body: NoteIn, auth: AuthContext = Depends(require_password_current),
             db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id, "review")
    for ref_id, model in ((body.related_evidence_id, EvidenceItem), (body.supersedes_id, CaseNote)):
        if ref_id and (not (o := db.get(model, ref_id)) or o.case_id != case_id):
            raise HTTPException(400, "Referenced item is not part of this case")
    note = CaseNote(case_id=case_id, author_id=auth.user.id, **body.model_dump())
    db.add(note)
    db.flush()
    audit.record(db, "case.note.add", actor=auth.user, case_id=case_id, object_type="note", object_id=note.id, ip=auth.ip)
    db.commit()
    db.refresh(note)
    return note


@router.get("/{case_id}/history")
def history(case_id: uuid.UUID, limit: int = 500, auth: AuthContext = Depends(require_password_current),
            db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    rows = db.execute(select(AuditEntry).where(AuditEntry.case_id == case_id).order_by(AuditEntry.id.desc())
                      .limit(min(limit, 5000))).scalars()
    return [{"id": r.id, "at": r.at, "actor": r.actor_username, "action": r.action, "object_type": r.object_type,
             "object_id": r.object_id, "outcome": r.outcome, "details": r.details} for r in rows]


@router.get("/{case_id}/cameras")
def case_cameras(case_id: uuid.UUID, auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    check_case_access(db, auth.user, case_id)
    rows = db.execute(select(CaseCamera).where(CaseCamera.case_id == case_id)).scalars()
    return [{"camera_id": str(r.camera_id), "name": r.camera.name, "location": r.camera.location,
             "status": r.camera.status, "linked_at": r.linked_at} for r in rows]


@router.post("/{case_id}/cameras/{camera_id}")
def link_camera(case_id: uuid.UUID, camera_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                db: Session = Depends(get_db)):
    from app.models import Camera
    check_case_access(db, auth.user, case_id, "edit")
    if not db.get(Camera, camera_id):
        raise HTTPException(404, "Camera not found")
    if not db.execute(select(CaseCamera).where(CaseCamera.case_id == case_id, CaseCamera.camera_id == camera_id)).first():
        db.add(CaseCamera(case_id=case_id, camera_id=camera_id, linked_by=auth.user.id))
        audit.record(db, "case.camera.link", actor=auth.user, case_id=case_id, object_type="camera",
                     object_id=camera_id, ip=auth.ip)
        db.commit()
    return {"ok": True}
