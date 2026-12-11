"""Evidence intake, custody logging and integrity verification."""

from __future__ import annotations

import mimetypes
import os
import stat
import unicodedata
import uuid
from collections.abc import AsyncIterator
from pathlib import PurePath

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_engine import video as vid
from app import audit, storage
from app.config import get_settings
from app.models import (Camera, Case, CustodyEvent, EvidenceItem, EvidenceKind, ProcessingStatus, Recording, User,
                        utcnow)
from app.services import jobs

BROWSER_SAFE_CODECS = {"h264"}
BROWSER_SAFE_EXT = {".mp4", ".m4v", ".mov"}


def safe_display_name(name: str) -> str:
    """Normalise a client-supplied filename for display/metadata only (never used as a path)."""
    name = unicodedata.normalize("NFC", PurePath(name.replace("\\", "/")).name)
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*\x00')
    return name.strip()[:255] or "unnamed"


def classify(filename: str) -> str:
    s = get_settings()
    ext = os.path.splitext(filename.lower())[1]
    if ext in s.allowed_video_ext:
        return EvidenceKind.video.value
    if ext in s.allowed_image_ext:
        return EvidenceKind.image.value
    if ext in s.allowed_document_ext:
        return EvidenceKind.document.value
    raise HTTPException(415, f"file type '{ext or '(none)'}' is not permitted")


def custody(db: Session, ev: EvidenceItem, action: str, actor: User | None, sha: str | None = None,
            details: dict | None = None) -> CustodyEvent:
    ce = CustodyEvent(evidence_id=ev.id, case_id=ev.case_id, action=action, actor_id=actor.id if actor else None,
                      sha256_observed=sha, details=details)
    db.add(ce)
    return ce


def _remove_orphan(key: str) -> None:
    try:
        p = storage.path_for(key)
        os.chmod(p, stat.S_IWUSR | stat.S_IRUSR)
        p.unlink(missing_ok=True)
    except Exception:
        pass


async def ingest_upload(db: Session, case: Case, user: User, filename: str, chunks: AsyncIterator[bytes], *,
                        description: str | None, source_description: str | None, camera_id: uuid.UUID | None,
                        camera_label: str | None, ip: str | None) -> EvidenceItem:
    display = safe_display_name(filename)
    kind = classify(display)
    evidence_id = uuid.uuid4()
    key = storage.original_key(case.id, evidence_id)
    try:
        sha, size = await storage.store_stream(chunks, key, get_settings().max_upload_bytes)
    except storage.UploadTooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    if size == 0:
        _remove_orphan(key)
        raise HTTPException(400, "empty upload")
    if camera_id is not None:
        cam = db.get(Camera, camera_id)
        if cam is None:
            _remove_orphan(key)
            raise HTTPException(400, "unknown camera")
        camera_label = camera_label or cam.name

    try:
        locked = db.execute(select(Case).where(Case.id == case.id).with_for_update().execution_options(populate_existing=True)).scalar_one()
        locked.evidence_counter += 1
        ev = EvidenceItem(
            id=evidence_id, case_id=case.id, evidence_number=f"EV-{locked.evidence_counter:04d}", kind=kind,
            original_filename=display, mime_type=mimetypes.guess_type(display)[0], size_bytes=size, sha256=sha,
            storage_key=key, description=description, source_camera_id=camera_id,
            source_description=source_description, uploaded_by=user.id, current_custodian_id=user.id,
        )
        db.add(ev)
        db.flush()
        custody(db, ev, "uploaded", user, sha, {"original_filename": display, "size_bytes": size, "ip": ip})
        audit.record(db, "evidence.upload", actor=user, case_id=case.id, object_type="evidence", object_id=ev.id,
                     ip=ip, details={"sha256": sha, "size": size, "filename": display})
        db.commit()
    except Exception:
        db.rollback()
        _remove_orphan(key)  # never accepted into evidence; no DB record references it
        raise

    validate_and_describe(db, ev, user, camera_id=camera_id, camera_label=camera_label)
    return ev


def validate_and_describe(db: Session, ev: EvidenceItem, user: User | None, *, camera_id=None,
                          camera_label: str | None = None) -> None:
    """Probe the stored original (read-only) and record what it is. Never alters the file."""
    path = storage.path_for(ev.storage_key)
    if ev.kind == EvidenceKind.video.value:
        p = vid.probe(path, get_settings().ffmpeg_binary)
        rec = Recording(evidence_id=ev.id, case_id=ev.case_id, camera_id=camera_id, camera_label=camera_label,
                        duration_s=p.duration_s, fps=p.fps, frame_count=p.frame_count, width=p.width,
                        height=p.height, codec=p.codec)
        meta_start = vid.parse_creation_time(p.creation_time)
        rec.metadata_start = meta_start
        if meta_start:
            rec.reported_start, rec.start_source = meta_start, "metadata"
        if p.decodable:
            ev.processing_status = ProcessingStatus.ready.value
            ext = os.path.splitext(ev.original_filename.lower())[1]
            if p.codec in BROWSER_SAFE_CODECS and ext in BROWSER_SAFE_EXT:
                rec.playback_status = "original"
            else:
                rec.playback_status = "pending"
        else:
            ev.processing_status = ProcessingStatus.invalid.value
            ev.status_message = (f"Stored as original evidence, but not decodable ({p.error}). "
                                 "Proprietary DVR formats may need the vendor's export tool.")
        db.add(rec)
        db.flush()
        custody(db, ev, "probed", user, None, {"probe": p.to_dict()})
        if rec.playback_status == "pending":
            jobs.enqueue(db, "make_playback", {"recording_id": str(rec.id)}, case_id=ev.case_id,
                         created_by=user.id if user else None, dedupe=jobs.dedupe_key("make_playback", rec.id))
    elif ev.kind == EvidenceKind.image.value:
        import cv2

        img = cv2.imread(str(path))
        if img is None:
            ev.processing_status, ev.status_message = ProcessingStatus.invalid.value, "image could not be decoded"
        else:
            ev.processing_status = ProcessingStatus.ready.value
            ev.status_message = f"{img.shape[1]}x{img.shape[0]} image"
    db.commit()


def verify_integrity(db: Session, ev: EvidenceItem, user: User | None, ip: str | None = None) -> dict:
    try:
        observed = storage.sha256_of(ev.storage_key)
        ok = observed == ev.sha256
        err = None
    except FileNotFoundError:
        observed, ok, err = None, False, "stored file missing"
    ev.last_verified_at, ev.last_verified_ok = utcnow(), ok
    custody(db, ev, "hash_verified" if ok else "hash_mismatch", user, observed,
            {"expected": ev.sha256, "error": err})
    audit.record(db, "evidence.verify", actor=user, case_id=ev.case_id, object_type="evidence", object_id=ev.id,
                 ip=ip, outcome="success" if ok else "failure", details={"observed": observed, "expected": ev.sha256})
    db.commit()
    return {"evidence_id": str(ev.id), "ok": ok, "expected_sha256": ev.sha256, "observed_sha256": observed,
            "error": err, "verified_at": ev.last_verified_at.isoformat()}
