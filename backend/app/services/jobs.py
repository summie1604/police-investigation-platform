"""PostgreSQL-backed durable job queue (ADR-002).

claim_next() uses SELECT … FOR UPDATE SKIP LOCKED so several workers can run safely. A claimed job
holds a lease; if the worker dies, the lease expires and the job is re-queued (up to max_attempts).
"""

from __future__ import annotations

import time
import uuid
from datetime import timedelta

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Job, JobStatus, utcnow


ACTIVE = (JobStatus.queued.value, JobStatus.running.value)


class DuplicateJob(Exception):
    """The same work is already queued or running (enforced by a unique index, so concurrent requests cannot both
    create it). `existing_id` is that job's id when it could be read."""

    def __init__(self, existing: Job | None):
        super().__init__("already queued or running")
        self.existing_id = existing.id if existing is not None else None


def dedupe_key(job_type: str, *parts) -> str:
    return ":".join([job_type, *(str(p) for p in parts)])


def enqueue(db: Session, job_type: str, payload: dict, *, case_id: uuid.UUID | None, created_by: uuid.UUID | None,
            max_attempts: int = 2, dedupe: str | None = None) -> Job:
    """Queue a job. With `dedupe`, at most one queued-or-running job may hold that key (roadmap Phase 3): a second
    request raises DuplicateJob instead of creating a duplicate, even when both arrive at the same moment."""
    job = Job(job_type=job_type, payload=payload, case_id=case_id, created_by=created_by, max_attempts=max_attempts,
              dedupe_key=dedupe)
    if dedupe is None:
        db.add(job)
        db.flush()
        return job
    sp = db.begin_nested()
    try:
        db.add(job)
        db.flush()
        sp.commit()
    except IntegrityError:
        sp.rollback()
        raise DuplicateJob(active_by_key(db, dedupe)) from None
    return job


def active_by_key(db: Session, key: str) -> Job | None:
    return db.execute(select(Job).where(Job.dedupe_key == key, Job.status.in_(ACTIVE))).scalars().first()


def active_job_for(db: Session, job_type: str, key: str, value: str) -> Job | None:
    """The queued-or-running job of this type for this object (indexed lookup by dedupe key)."""
    return active_by_key(db, dedupe_key(job_type, value))


_last_requeue = 0.0


def maybe_requeue_expired(db: Session, every_s: float = 30.0) -> int:
    """At most every `every_s` per process, and only one process at a time (PostgreSQL try-lock), return jobs whose
    worker died to the queue. Before Phase 3 every worker scanned on every poll."""
    global _last_requeue
    if time.monotonic() - _last_requeue < every_s:
        return 0
    _last_requeue = time.monotonic()
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        if not db.execute(text("SELECT pg_try_advisory_xact_lock(7340003)")).scalar():
            db.rollback()
            return 0
    return requeue_expired(db)


def requeue_expired(db: Session) -> int:
    """Return jobs whose worker died (lease expired) to the queue, or fail them if out of attempts."""
    now = utcnow()
    expired = db.execute(select(Job).where(Job.status == JobStatus.running.value, Job.lease_expires_at < now)
                         .with_for_update(skip_locked=True)).scalars().all()
    for job in expired:
        if job.attempts >= job.max_attempts:
            job.status, job.finished_at = JobStatus.failed.value, now
            job.message = f"worker lease expired after {job.attempts} attempt(s)"
        else:
            job.status, job.worker_id, job.message = JobStatus.queued.value, None, "re-queued after lease expiry"
    db.commit()
    return len(expired)


# Experimental job types run ONLY on a worker that lists them explicitly in PIP_WORKER_JOB_TYPES, so they can
# never occupy or slow the standard worker that handles evidence analysis and live recording.
# Job types the standard worker never claims: each runs on its own worker so long model work never blocks ingest.
# "movinet_analyse" stays listed so any leftover queued MoViNet job (detector removed, docs/19) is never picked up.
# The experimental detectors (docs/20) each have their own job type and worker, too.
# "vehicle_interaction_analyse" stays listed so a leftover job of the removed vehicle break-in detector is never
# claimed by the standard worker (migration 0008 cancels any that were queued).
# Roadmap Phase 3: live camera work also has its own workers. Recording ("record_camera") runs on the recorder
# (worker/recorder.py, several cameras at once) and live analysis ("analyse_camera") on its own worker, so a camera
# recording is never queued behind an hour of evidence analysis, and never blocks it.
EXPERIMENTAL_JOB_TYPES = ("movinet_analyse", "x3d_analyse", "detection_analysis", "vehicle_interaction_analyse",
                          "weapon_analyse", "theft_analyse", "verify_detection", "record_camera", "analyse_camera")
LIVE_JOB_TYPES = ("record_camera", "analyse_camera")


def claim_next(db: Session, worker_id: str, job_types: list[str] | None = None) -> Job | None:
    q = select(Job).where(Job.status == JobStatus.queued.value)
    if job_types:
        if "verify_detection" in job_types:
            # Visual verification is CPU/GPU-heavy: never more running at once than the configured limit, however
            # many verification workers are started (docs/23). The lock makes count-then-claim one step, so two
            # workers can no longer both see room under the limit (roadmap Phase 3).
            if db.bind is not None and db.bind.dialect.name == "postgresql":
                db.execute(text("SELECT pg_advisory_xact_lock(7340004)"))
            from app.services import verification
            running = db.execute(select(func.count()).select_from(Job).where(
                Job.job_type == "verify_detection", Job.status == JobStatus.running.value)).scalar()
            if running >= verification.setting(db)["max_concurrent"]:
                job_types = [t for t in job_types if t != "verify_detection"]
                if not job_types:
                    db.rollback()
                    return None
        q = q.where(Job.job_type.in_(job_types))
    else:
        q = q.where(Job.job_type.not_in(EXPERIMENTAL_JOB_TYPES))
    job = db.execute(q.order_by(Job.created_at).limit(1).with_for_update(skip_locked=True)).scalar_one_or_none()
    if job is None:
        db.rollback()
        return None
    now = utcnow()
    job.status, job.started_at, job.worker_id = JobStatus.running.value, now, worker_id
    job.attempts += 1
    job.lease_expires_at = now + timedelta(seconds=get_settings().job_lease_seconds)
    db.commit()
    return job


def heartbeat(db: Session, job_id: uuid.UUID, progress: float, message: str | None = None) -> bool:
    """Extend the lease and report progress. Returns False if cancellation was requested."""
    now = utcnow()
    db.execute(update(Job).where(Job.id == job_id).values(
        progress=progress, message=message,
        lease_expires_at=now + timedelta(seconds=get_settings().job_lease_seconds)))
    db.commit()
    return not bool(db.execute(select(Job.cancel_requested).where(Job.id == job_id)).scalar())


def finish(db: Session, job: Job, status: JobStatus, message: str | None = None, result: dict | None = None) -> None:
    from app.version import CODE_VERSION
    job.status, job.finished_at, job.message = status.value, utcnow(), message
    job.progress = 1.0 if status == JobStatus.succeeded else job.progress
    job.result = {**(result or {}), "code_version": CODE_VERSION}     # roadmap Phase 2: which code produced it
    job.lease_expires_at = None


def pending_count(db: Session) -> int:
    return len(db.execute(select(Job.id).where(or_(Job.status == "queued", Job.status == "running"))).all())
