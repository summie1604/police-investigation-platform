"""Second-stage visual verification API (docs/23). Case access control as everywhere; frames are rendered on request
from the stored original (never stored as new evidence)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, storage
from app.db import get_db
from app.models import Verification
from app.routers.common import load
from app.security.deps import AuthContext, check_case_access, require_password_current
from app.services import verification

router = APIRouter(prefix="/api", tags=["verification"])


class VerifyIn(BaseModel):
    category: str | None = Field(None, pattern="^firearm$")
    target_key: str | None = Field(None, max_length=200)
    force: bool = False          # re-verify detections that already have a finished verification


@router.get("/recordings/{recording_id}/verifications")
def list_verifications(recording_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
                       db: Session = Depends(get_db)):
    rec = load(db, auth, "recording", recording_id)
    st = verification.setting(db)
    return {"setting": {"enabled": st["enabled"], "categories": st["categories"], "model": st["model"]},
            "latest": verification.for_recording(db, rec.id)}


@router.get("/verifications/{verification_id}/history")
def history(verification_id: uuid.UUID, auth: AuthContext = Depends(require_password_current),
            db: Session = Depends(get_db)):
    v = db.get(Verification, verification_id)
    if v is None:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, v.case_id, "view")
    rows = db.execute(select(Verification).where(Verification.target_key == v.target_key)
                      .order_by(Verification.created_at)).scalars().all()
    return [verification.out(r) for r in rows]


@router.post("/recordings/{recording_id}/verifications", status_code=202)
def queue_verifications(recording_id: uuid.UUID, body: VerifyIn, auth: AuthContext = Depends(require_password_current),
                        db: Session = Depends(get_db)):
    rec = load(db, auth, "recording", recording_id, "review")
    if not verification.setting(db)["enabled"]:
        raise HTTPException(403, "Visual verification is switched off by the administrator")
    made = verification.queue(db, rec, auth.user.id, category=body.category, target_key=body.target_key,
                              force=body.force)
    audit.record(db, "verification.requested", actor=auth.user, case_id=rec.case_id, object_type="recording",
                 object_id=rec.id, ip=auth.ip, details={"queued": len(made), "category": body.category,
                                                        "target": body.target_key, "force": body.force})
    db.commit()
    return {"queued": [str(v.id) for v in made]}


@router.get("/verifications/{verification_id}/frames/{n}")
def frame(verification_id: uuid.UUID, n: int, auth: AuthContext = Depends(require_password_current),
          db: Session = Depends(get_db)):
    """Frame n exactly as the vision model was shown it (outlines on a copy, crop, resize; nothing enhanced)."""
    v = db.get(Verification, verification_id)
    if v is None:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, v.case_id, "view")
    f = next((x for x in (v.frames or []) if x["n"] == n), None)
    if f is None:
        raise HTTPException(404, "No such frame")
    rec = load(db, auth, "recording", v.recording_id)
    img = verification.render(str(storage.path_for(rec.evidence.storage_key)), f)
    return Response(verification.jpeg(img), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
