"""Shared helpers: load an object, resolve its case, enforce case access (404 when not a member)."""

from __future__ import annotations

import re
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app import storage
from app.models import Case, DerivedClip, EvidenceItem, Event, Job, ReidCandidate, Recording, Report, ReportVersion, Track
from app.schemas import EvidenceOut, RecordingOut
from app.security.deps import AuthContext, check_case_access
from app.services.timeutil import active_offset, aware

_MODELS = {"evidence": EvidenceItem, "recording": Recording, "track": Track, "event": Event, "clip": DerivedClip,
           "job": Job, "report": Report, "report_version": ReportVersion, "candidate": ReidCandidate, "case": Case}


def load(db: Session, auth: AuthContext, kind: str, obj_id: uuid.UUID, capability: str = "view"):
    obj = db.get(_MODELS[kind], obj_id)
    case_id = obj.id if kind == "case" and obj else getattr(obj, "case_id", None) if obj else None
    if obj is None:
        raise HTTPException(404, "Not found")
    check_case_access(db, auth.user, case_id, capability)
    return obj


def recording_out(rec: Recording) -> RecordingOut:
    out = RecordingOut.model_validate(rec)
    offset, _ = active_offset(rec)
    out.active_offset_seconds = offset
    if rec.reported_start:
        from datetime import timedelta
        out.corrected_start = aware(rec.reported_start) + timedelta(seconds=offset)
    return out


def evidence_out(ev: EvidenceItem) -> EvidenceOut:
    out = EvidenceOut.model_validate(ev, from_attributes=True)
    out.recording = recording_out(ev.recording) if ev.recording else None
    return out


_RANGE = re.compile(r"bytes=(\d*)-(\d*)")


def range_response(request: Request, key: str, media_type: str, filename: str | None = None,
                   attachment: bool = False) -> StreamingResponse:
    size = storage.size_of(key)
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if filename:
        safe = re.sub(r'[^A-Za-z0-9._-]', "_", filename)
        headers["Content-Disposition"] = f'{"attachment" if attachment else "inline"}; filename="{safe}"'
    rng = request.headers.get("range")
    if rng and (m := _RANGE.fullmatch(rng.strip())):
        a, b = m.groups()
        if a == "" and b:
            start, end = max(0, size - int(b)), size - 1
        else:
            start = int(a or 0)
            end = min(int(b), size - 1) if b else size - 1
        if start >= size or start > end:
            raise HTTPException(416, "Range not satisfiable", headers={"Content-Range": f"bytes */{size}"})
        headers.update({"Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(end - start + 1)})
        return StreamingResponse(storage.iter_range(key, start, end), status_code=206, media_type=media_type,
                                 headers=headers)
    headers["Content-Length"] = str(size)
    return StreamingResponse(storage.iter_range(key), media_type=media_type, headers=headers)
