"""Pydantic request/response schemas. Input validation lives here."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CaseStatusT = Literal["open", "under_investigation", "pending_review", "closed", "archived"]
CaseRoleT = Literal["lead", "investigator", "reviewer", "viewer"]
GlobalRoleT = Literal["admin", "investigator", "supervisor"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- auth / users
class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class UserOut(ORM):
    id: uuid.UUID
    username: str
    full_name: str
    badge_number: str | None
    rank_title: str | None
    unit: str | None
    role: str
    is_active: bool
    must_change_password: bool
    created_at: datetime
    last_login_at: datetime | None


class UserBrief(ORM):
    id: uuid.UUID
    username: str
    full_name: str
    badge_number: str | None


class UserCreate(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,64}$")
    full_name: str = Field(min_length=1, max_length=200)
    role: GlobalRoleT = "investigator"
    badge_number: str | None = Field(default=None, max_length=64)
    rank_title: str | None = Field(default=None, max_length=100)
    unit: str | None = Field(default=None, max_length=200)
    initial_password: str = Field(max_length=256)


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    role: GlobalRoleT | None = None
    badge_number: str | None = Field(default=None, max_length=64)
    rank_title: str | None = Field(default=None, max_length=100)
    unit: str | None = Field(default=None, max_length=200)
    is_active: bool | None = None
    reset_password: str | None = Field(default=None, max_length=256)


# ---------------------------------------------------------------- cases
class CaseCreate(BaseModel):
    case_number: str = Field(pattern=r"^[A-Za-z0-9/_.-]{1,64}$")
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=20000)
    incident_location: str | None = Field(default=None, max_length=500)
    incident_start: datetime | None = None
    incident_end: datetime | None = None
    incident_time_approximate: bool = True

    @field_validator("incident_end")
    @classmethod
    def _end_after_start(cls, v, info):
        start = info.data.get("incident_start")
        if v and start and v < start:
            raise ValueError("incident_end must be after incident_start")
        return v


class CaseUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=20000)
    incident_location: str | None = Field(default=None, max_length=500)
    incident_start: datetime | None = None
    incident_end: datetime | None = None
    incident_time_approximate: bool | None = None
    status: CaseStatusT | None = None


class CaseOut(ORM):
    id: uuid.UUID
    case_number: str
    title: str
    description: str
    incident_location: str | None
    incident_start: datetime | None
    incident_end: datetime | None
    incident_time_approximate: bool
    status: str
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    my_role: str | None = None
    evidence_count: int | None = None
    pending_reviews: int | None = None


class MemberIn(BaseModel):
    user_id: uuid.UUID
    case_role: CaseRoleT


class MemberOut(ORM):
    user: UserBrief
    case_role: str
    added_at: datetime


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    related_evidence_id: uuid.UUID | None = None
    related_media_t: float | None = Field(default=None, ge=0)
    supersedes_id: uuid.UUID | None = None


class NoteOut(ORM):
    id: uuid.UUID
    body: str
    author: UserBrief
    related_evidence_id: uuid.UUID | None
    related_media_t: float | None
    supersedes_id: uuid.UUID | None
    created_at: datetime


# ---------------------------------------------------------------- evidence
class RecordingOut(ORM):
    id: uuid.UUID
    camera_id: uuid.UUID | None
    camera_label: str | None
    duration_s: float | None
    fps: float | None
    frame_count: int | None
    width: int | None
    height: int | None
    codec: str | None
    metadata_start: datetime | None
    reported_start: datetime | None
    start_source: str
    start_locked: bool
    analysed_at: datetime | None
    model_info: dict | None
    analysis_params: dict | None
    analysis_stats: dict | None = None
    playback_status: str = "none"
    active_offset_seconds: float = 0.0
    corrected_start: datetime | None = None


class EvidenceOut(ORM):
    id: uuid.UUID
    case_id: uuid.UUID
    evidence_number: str
    kind: str
    original_filename: str
    mime_type: str | None
    size_bytes: int
    sha256: str
    description: str | None
    source_camera_id: uuid.UUID | None
    source_description: str | None
    uploaded_by: uuid.UUID
    uploaded_at: datetime
    acquisition: str
    processing_status: str
    status_message: str | None
    last_verified_at: datetime | None
    last_verified_ok: bool | None
    recording: RecordingOut | None = None


class EvidenceMetadataIn(BaseModel):
    description: str | None = Field(default=None, max_length=5000)
    source_description: str | None = Field(default=None, max_length=500)
    camera_id: uuid.UUID | None = None
    camera_label: str | None = Field(default=None, max_length=200)
    reported_start: datetime | None = None


class TransferIn(BaseModel):
    to_user_id: uuid.UUID | None = None
    to_external: str | None = Field(default=None, max_length=300)  # e.g. "Forensic Lab, ref 2026/114"
    purpose: str = Field(min_length=1, max_length=2000)


class CorrectionIn(BaseModel):
    offset_seconds: float = Field(ge=-86400 * 366, le=86400 * 366)
    reason: str = Field(min_length=5, max_length=2000)
    basis: str | None = Field(default=None, max_length=2000)


class CustodyOut(ORM):
    id: uuid.UUID
    action: str
    actor: UserBrief | None
    at: datetime
    sha256_observed: str | None
    details: dict | None


class ClipIn(BaseModel):
    media_start: float = Field(ge=0)
    media_end: float = Field(gt=0)
    reason: str | None = Field(default=None, max_length=2000)


class ClipOut(ORM):
    id: uuid.UUID
    source_evidence_id: uuid.UUID
    source_sha256: str
    media_start: float
    media_end: float
    sha256: str | None
    size_bytes: int | None
    status: str
    reason: str | None
    created_by: uuid.UUID
    created_at: datetime


class AnalyseIn(BaseModel):
    sample_fps: float = Field(default=5.0, ge=0.5, le=30)
    events: list[Literal["running", "fall", "altercation", "loitering", "line_crossing", "occupancy"]] = \
        ["running", "fall", "altercation", "loitering"]
    loitering_seconds: float = Field(default=60, ge=5, le=3600)
    lines: list[dict] = Field(default_factory=list, max_length=10)
    occupancy_max: int | None = Field(default=None, ge=1, le=1000)


class JobOut(ORM):
    id: uuid.UUID
    case_id: uuid.UUID | None
    job_type: str
    status: str
    progress: float
    message: str | None
    result: dict | None
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    payload: dict


# ---------------------------------------------------------------- events
class EventReviewIn(BaseModel):
    decision: Literal["confirmed", "rejected", "flagged", "pending"]
    comment: str | None = Field(default=None, max_length=5000)


class ManualEventIn(BaseModel):
    recording_id: uuid.UUID
    event_type: str = Field(pattern=r"^[a-z_]{2,40}$")
    media_start: float = Field(ge=0)
    media_end: float | None = Field(default=None, ge=0)
    description: str = Field(min_length=1, max_length=5000)


class ReidDecisionIn(BaseModel):
    decision: Literal["likely_same", "not_same", "uncertain", "unreviewed"]
    comment: str | None = Field(default=None, max_length=2000)


class SimilarIn(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    min_score: float = Field(default=0.0, ge=-1, le=1)
    exclude_same_recording: bool = True


# ---------------------------------------------------------------- cameras
class CameraIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=5000)
    rtsp_url: str | None = Field(default=None, max_length=1000)
    clock_note: str | None = Field(default=None, max_length=2000)

    @field_validator("rtsp_url")
    @classmethod
    def _rtsp(cls, v):
        if v and not v.lower().startswith(("rtsp://", "rtsps://")):
            raise ValueError("camera URL must be rtsp:// or rtsps://")
        return v


class CameraUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=5000)
    rtsp_url: str | None = Field(default=None, max_length=1000)
    clock_note: str | None = Field(default=None, max_length=2000)


class CameraOut(ORM):
    id: uuid.UUID
    name: str
    location: str | None
    description: str | None
    stream_path: str
    status: str
    last_checked_at: datetime | None
    last_error: str | None
    stream_info: dict | None
    analysis_active: bool
    recording_active: bool
    clock_note: str | None
    has_stream_url: bool = False
    rtsp_url_redacted: str | None = None


class CameraRecordIn(BaseModel):
    case_id: uuid.UUID
    duration_s: int = Field(default=300, ge=5, le=4 * 3600)
    authorisation: str = Field(min_length=3, max_length=500)  # e.g. warrant/authority reference


class CameraAnalyseIn(BaseModel):
    case_id: uuid.UUID
    duration_s: int = Field(default=300, ge=5, le=4 * 3600)


# ---------------------------------------------------------------- assistant / reports
class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    focus_track_id: uuid.UUID | None = None


class ReportCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)


class ReportVersionIn(BaseModel):
    investigator_summary: str | None = Field(default=None, max_length=50000)
    investigator_conclusions: str | None = Field(default=None, max_length=50000)
    include_ai_observations: bool = True
    include_rejected_events: bool = False


class SettingIn(BaseModel):
    value: dict
