"""ORM models. See docs/01-architecture.md §3 for the ER diagram.

Conventions
- UUID primary keys (portable `Uuid` type), timezone-aware UTC timestamps.
- Every case-owned row carries `case_id` so queries can be filtered by case first.
- Original evidence metadata and timestamps are never overwritten; corrections are separate rows.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _ts(**kw) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, **kw)


# ---------------------------------------------------------------- enums (stored as strings)
class GlobalRole(str, enum.Enum):
    admin = "admin"
    investigator = "investigator"
    supervisor = "supervisor"


class CaseRole(str, enum.Enum):
    lead = "lead"
    investigator = "investigator"
    reviewer = "reviewer"
    viewer = "viewer"


class CaseStatus(str, enum.Enum):
    open = "open"
    under_investigation = "under_investigation"
    pending_review = "pending_review"
    closed = "closed"
    archived = "archived"


class EvidenceKind(str, enum.Enum):
    video = "video"
    image = "image"
    document = "document"
    other = "other"


class ProcessingStatus(str, enum.Enum):
    stored = "stored"          # hashed and stored, nothing else
    ready = "ready"            # video probed, ready for analysis
    queued = "queued"
    processing = "processing"
    analysed = "analysed"
    failed = "failed"
    invalid = "invalid"        # stored, but not decodable as claimed type


class ReviewStatus(str, enum.Enum):
    pending = "pending"
    confirmed = "confirmed"
    rejected = "rejected"
    flagged = "flagged"


class JobStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


# ---------------------------------------------------------------- users & sessions
class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    badge_number: Mapped[str | None] = mapped_column(String(64))
    rank_title: Mapped[str | None] = mapped_column(String(100))
    unit: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default=GlobalRole.investigator.value)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    __tablename__ = "sessions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _ts()
    last_seen_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = relationship()


# ---------------------------------------------------------------- cases
class Case(Base):
    __tablename__ = "cases"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_number: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    incident_location: Mapped[str | None] = mapped_column(String(500))
    incident_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    incident_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    incident_time_approximate: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(32), default=CaseStatus.open.value, index=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(onupdate=utcnow)
    evidence_counter: Mapped[int] = mapped_column(Integer, default=0)
    members: Mapped[list[CaseMember]] = relationship(back_populates="case", cascade="all, delete-orphan")


class CaseMember(Base):
    __tablename__ = "case_members"
    __table_args__ = (UniqueConstraint("case_id", "user_id"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    case_role: Mapped[str] = mapped_column(String(20))
    added_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    added_at: Mapped[datetime] = _ts()
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    case: Mapped[Case] = relationship(back_populates="members")
    user: Mapped[User] = relationship(foreign_keys=[user_id])


class CaseNote(Base):
    """Notes are append-only. An edit creates a new note that supersedes the old one."""
    __tablename__ = "case_notes"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    related_evidence_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("evidence_items.id"))
    related_media_t: Mapped[float | None] = mapped_column(Float)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("case_notes.id"))
    created_at: Mapped[datetime] = _ts()
    author: Mapped[User] = relationship()


# ---------------------------------------------------------------- cameras
class Camera(Base):
    __tablename__ = "cameras"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    rtsp_url_encrypted: Mapped[str | None] = mapped_column(Text)  # Fernet, may contain credentials
    stream_path: Mapped[str] = mapped_column(String(64), unique=True)  # MediaMTX path name
    status: Mapped[str] = mapped_column(String(20), default="unknown")  # unknown|online|offline|error
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    stream_info: Mapped[dict | None] = mapped_column(JSONType)
    analysis_active: Mapped[bool] = mapped_column(Boolean, default=False)
    recording_active: Mapped[bool] = mapped_column(Boolean, default=False)
    clock_note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class CaseCamera(Base):
    __tablename__ = "case_cameras"
    __table_args__ = (UniqueConstraint("case_id", "camera_id"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id"), index=True)
    linked_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    linked_at: Mapped[datetime] = _ts()
    camera: Mapped[Camera] = relationship()


# ---------------------------------------------------------------- evidence
class EvidenceItem(Base):
    __tablename__ = "evidence_items"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    evidence_number: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))
    original_filename: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_key: Mapped[str] = mapped_column(String(300), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    source_camera_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cameras.id"))
    source_description: Mapped[str | None] = mapped_column(String(500))  # e.g. "Shop CCTV DVR, handed over by owner"
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = _ts()
    acquisition: Mapped[str] = mapped_column(String(32), default="upload")  # upload | live_recording
    processing_status: Mapped[str] = mapped_column(String(20), default=ProcessingStatus.stored.value)
    status_message: Mapped[str | None] = mapped_column(Text)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_ok: Mapped[bool | None] = mapped_column(Boolean)
    retention_hold: Mapped[bool] = mapped_column(Boolean, default=True)
    current_custodian_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    __table_args__ = (UniqueConstraint("case_id", "evidence_number"),)
    uploader: Mapped[User] = relationship(foreign_keys=[uploaded_by])
    recording: Mapped[Recording | None] = relationship(back_populates="evidence", uselist=False)


class CustodyEvent(Base):
    __tablename__ = "custody_events"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    evidence_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evidence_items.id"), index=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    action: Mapped[str] = mapped_column(String(40))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    at: Mapped[datetime] = _ts()
    sha256_observed: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict | None] = mapped_column(JSONType)
    actor: Mapped[User | None] = relationship()


class Recording(Base):
    """Video-specific metadata for an evidence item. Original timestamps are immutable."""
    __tablename__ = "recordings"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    evidence_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evidence_items.id"), unique=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    camera_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cameras.id"))
    camera_label: Mapped[str | None] = mapped_column(String(200))
    duration_s: Mapped[float | None] = mapped_column(Float)
    fps: Mapped[float | None] = mapped_column(Float)
    frame_count: Mapped[int | None] = mapped_column(Integer)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    codec: Mapped[str | None] = mapped_column(String(50))
    metadata_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # from container, never edited
    reported_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # camera clock as recorded
    start_source: Mapped[str] = mapped_column(String(20), default="unknown")  # metadata|investigator|unknown
    start_set_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    start_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    start_locked: Mapped[bool] = mapped_column(Boolean, default=False)  # locked once set; later changes = corrections
    analysis_params: Mapped[dict | None] = mapped_column(JSONType)
    model_info: Mapped[dict | None] = mapped_column(JSONType)
    analysis_stats: Mapped[dict | None] = mapped_column(JSONType)
    analysed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Derived, browser-playable H.264 proxy (the original is never re-encoded in place).
    playback_key: Mapped[str | None] = mapped_column(String(300))
    playback_status: Mapped[str] = mapped_column(String(16), default="none")  # none|pending|ready|failed|original
    evidence: Mapped[EvidenceItem] = relationship(back_populates="recording")
    camera: Mapped[Camera | None] = relationship()
    corrections: Mapped[list[TimestampCorrection]] = relationship(
        back_populates="recording", order_by="TimestampCorrection.created_at"
    )


class TimestampCorrection(Base):
    """An investigator-approved clock offset. effective_time = reported_time + offset_seconds."""
    __tablename__ = "timestamp_corrections"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    recording_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recordings.id"), index=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    offset_seconds: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(Text)
    basis: Mapped[str | None] = mapped_column(Text)  # e.g. "on-screen clock vs. NTP at 14:02 on 2026-11-20"
    status: Mapped[str] = mapped_column(String(16), default="approved")  # approved|revoked
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recording: Mapped[Recording] = relationship(back_populates="corrections")


class DerivedClip(Base):
    __tablename__ = "derived_clips"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    source_evidence_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evidence_items.id"), index=True)
    source_sha256: Mapped[str] = mapped_column(String(64))
    media_start: Mapped[float] = mapped_column(Float)
    media_end: Mapped[float] = mapped_column(Float)
    storage_key: Mapped[str | None] = mapped_column(String(300))
    sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|ready|failed
    reason: Mapped[str | None] = mapped_column(Text)
    tool_info: Mapped[dict | None] = mapped_column(JSONType)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


# ---------------------------------------------------------------- analysis results
class Track(Base):
    """A ByteTrack track inside ONE recording. Not an identity; not valid across recordings."""
    __tablename__ = "tracks"
    __table_args__ = (UniqueConstraint("recording_id", "track_number"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    recording_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recordings.id"), index=True)
    track_number: Mapped[int] = mapped_column(Integer)
    class_name: Mapped[str] = mapped_column(String(50), index=True)
    first_media_t: Mapped[float] = mapped_column(Float)
    last_media_t: Mapped[float] = mapped_column(Float)
    observation_count: Mapped[int] = mapped_column(Integer)
    max_confidence: Mapped[float] = mapped_column(Float)
    mean_confidence: Mapped[float] = mapped_column(Float)
    dominant_color: Mapped[str | None] = mapped_column(String(20))
    thumbnail_key: Mapped[str | None] = mapped_column(String(300))
    best_bbox: Mapped[list | None] = mapped_column(JSONType)
    best_media_t: Mapped[float | None] = mapped_column(Float)


class TrackObservation(Base):
    __tablename__ = "track_observations"
    __table_args__ = (Index("ix_obs_recording_t", "recording_id", "media_t"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    track_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tracks.id", ondelete="CASCADE"), index=True)
    recording_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recordings.id"))
    media_t: Mapped[float] = mapped_column(Float)
    frame_number: Mapped[int] = mapped_column(Integer)
    x1: Mapped[float] = mapped_column(Float)
    y1: Mapped[float] = mapped_column(Float)
    x2: Mapped[float] = mapped_column(Float)
    y2: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)


class AppearanceEmbedding(Base):
    __tablename__ = "appearance_embeddings"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    recording_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recordings.id"), index=True)
    track_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tracks.id", ondelete="CASCADE"), index=True)
    backend: Mapped[str] = mapped_column(String(40))
    dim: Mapped[int] = mapped_column(Integer)
    vector: Mapped[bytes] = mapped_column(LargeBinary)
    media_t: Mapped[float] = mapped_column(Float)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (Index("ix_events_case_type", "case_id", "event_type"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    recording_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("recordings.id"), index=True)
    camera_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cameras.id"))
    event_type: Mapped[str] = mapped_column(String(40))
    media_start: Mapped[float | None] = mapped_column(Float)
    media_end: Mapped[float | None] = mapped_column(Float)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # live analysis (server clock)
    detection_method: Mapped[str] = mapped_column(String(16))  # heuristic | rule | manual
    certainty: Mapped[str] = mapped_column(String(24))  # suspected | rule_based | investigator_reported
    confidence: Mapped[float | None] = mapped_column(Float)
    confidence_class: Mapped[str | None] = mapped_column(String(10))
    track_ids: Mapped[list | None] = mapped_column(JSONType)
    track_numbers: Mapped[list | None] = mapped_column(JSONType)
    measurements: Mapped[dict | None] = mapped_column(JSONType)
    description: Mapped[str | None] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(16), default=ReviewStatus.pending.value, index=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_comment: Mapped[str | None] = mapped_column(Text)
    clip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("derived_clips.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class EventReview(Base):
    __tablename__ = "event_reviews"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"))
    reviewer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(16))
    comment: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = _ts()
    reviewer: Mapped[User] = relationship()


class ReidCandidate(Base):
    __tablename__ = "reid_candidates"
    __table_args__ = (UniqueConstraint("query_track_id", "candidate_track_id"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    query_track_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tracks.id", ondelete="CASCADE"), index=True)
    candidate_track_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tracks.id", ondelete="CASCADE"))
    score: Mapped[float] = mapped_column(Float)
    backend: Mapped[str] = mapped_column(String(40))
    searched_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    searched_at: Mapped[datetime] = _ts()
    decision: Mapped[str] = mapped_column(String(20), default="unreviewed")  # unreviewed|likely_same|not_same|uncertain
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------- jobs
class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_created", "status", "created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cases.id"), index=True)
    job_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.queued.value)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSONType)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_id: Mapped[str | None] = mapped_column(String(100))


# ---------------------------------------------------------------- reports & assistant
class Report(Base):
    __tablename__ = "reports"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    versions: Mapped[list[ReportVersion]] = relationship(back_populates="report", order_by="ReportVersion.version")


class ReportVersion(Base):
    __tablename__ = "report_versions"
    __table_args__ = (UniqueConstraint("report_id", "version"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("reports.id"), index=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict] = mapped_column(JSONType)
    investigator_summary: Mapped[str | None] = mapped_column(Text)
    investigator_conclusions: Mapped[str | None] = mapped_column(Text)
    include_ai_observations: Mapped[bool] = mapped_column(Boolean, default=True)
    generated_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    generated_at: Mapped[datetime] = _ts()
    pdf_key: Mapped[str | None] = mapped_column(String(300))
    pdf_sha256: Mapped[str | None] = mapped_column(String(64))
    report: Mapped[Report] = relationship(back_populates="versions")


class AssistantMessage(Base):
    __tablename__ = "assistant_messages"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(30))
    provider: Mapped[str | None] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSONType)  # findings, citations, grounding, gaps
    created_at: Mapped[datetime] = _ts()


# ---------------------------------------------------------------- audit & settings
class AuditEntry(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _ts(index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    actor_username: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(60), index=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    object_type: Mapped[str | None] = mapped_column(String(40))
    object_id: Mapped[str | None] = mapped_column(String(64))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16), default="success")
    details: Mapped[dict | None] = mapped_column(JSONType)
    prev_hash: Mapped[str] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64), unique=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONType)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _ts(onupdate=utcnow)
