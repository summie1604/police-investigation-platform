"""Experimental detectors API (docs/20). Every route names its detector; reads and writes are filtered on it, and a
detection can only be reviewed through its own detector's route. Case access control as everywhere."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import DetectorDetection, Recording
from app.routers.common import load
from app.security.deps import AuthContext, check_case_access, require_password_current
from app.services import detectors

router = APIRouter(prefix="/api", tags=["experimental-detectors"])


class DetectionReviewIn(BaseModel):
    decision: str
    comment: str | None = Field(None, max_length=4000)


def _module(detector: str):
    try:
        return detectors.get(detector)
    except KeyError:
        raise HTTPException(404, "Unknown detector")


@router.get("/experimental-detectors")
def list_detectors(auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """Which experimental detectors exist and whether each is switched on (the UI shows nothing when all are off)."""
    out = []
    for det, m in detectors.REGISTRY.items():
        out.append({"detector": det, "title": m.TITLE, "summary": m.SUMMARY, **detectors.setting(db, det)})
    return {"detectors": out, "any_enabled": any(d["enabled"] for d in out)}


@router.get("/recordings/{recording_id}/experimental-detectors/{detector}")
def overview(recording_id: uuid.UUID, detector: str, auth: AuthContext = Depends(require_password_current),
             db: Session = Depends(get_db)):
    _module(detector)
    rec: Recording = load(db, auth, "recording", recording_id, "view")
    return detectors.overview(db, detector, rec)


@router.post("/recordings/{recording_id}/experimental-detectors/{detector}/run", status_code=202)
def run(recording_id: uuid.UUID, detector: str, auth: AuthContext = Depends(require_password_current),
        db: Session = Depends(get_db)):
    m = _module(detector)
    rec: Recording = load(db, auth, "recording", recording_id, "edit")
    if not detectors.setting(db, detector)["enabled"]:
        raise HTTPException(403, f"{m.TITLE} is switched off by the administrator")
    av = m.availability()
    if not av["available"]:
        raise HTTPException(409, "Not available on this server: " + "; ".join(av["problems"]))
    if detectors.active_run(db, detector, rec.id):
        raise HTTPException(409, "Already running for this recording")
    if rec.evidence.processing_status != "analysed":
        raise HTTPException(409, "Analyse the recording first: this detector uses the people tracked by the analysis")
    r = detectors.create_run(db, detector, rec, auth.user)
    db.commit()
    return detectors.run_out(r)


@router.post("/experimental-detectors/{detector}/detections/{detection_id}/reviews", status_code=201)
def review(detector: str, detection_id: uuid.UUID, body: DetectionReviewIn,
           auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    _module(detector)
    d = db.get(DetectorDetection, detection_id)
    if d is None or d.detector != detector:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, d.case_id, "review")
    try:
        r = detectors.add_review(db, detector, d.id, auth.user, body.decision, body.comment, auth.ip)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except LookupError:
        raise HTTPException(404, "Not found")
    db.commit()
    return detectors.review_out(r, db)
