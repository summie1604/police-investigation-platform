"""PostgreSQL-backed durable job queue (ADR-002).

claim_next() uses SELECT … FOR UPDATE SKIP LOCKED so several workers can run safely. A claimed job
holds a lease; if the worker dies, the lease expires and the job is re-queued (up to max_attempts).
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Job, JobStatus, utcnow


def enqueue(db: Session, job_type: str, payload: dict, *, case_id: uuid.UUID | None, created_by: uuid.UUID | None,
            max_attempts: int = 2) -> Job:
    job = Job(job_type=job_type, payload=payload, case_id=case_id, created_by=created_by, max_attempts=max_attempts)
    db.add(job)
    db.flush()
    return job


def active_job_for(db: Session, job_type: str, key: str, value: str) -> Job | None:
    for job in db.execute(select(Job).where(Job.job_type == job_type,
                                            Job.status.in_([JobStatus.queued.value, JobStatus.running.value]))).scalars():
        if str(job.payload.get(key)) == value:
            return job
    return None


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
EXPERIMENTAL_JOB_TYPES = ("movinet_analyse", "x3d_analyse", "detection_analysis", "vehicle_interaction_analyse",
                          "weapon_analyse", "theft_analyse", "verify_detection")


def claim_next(db: Session, worker_id: str, job_types: list[str] | None = None) -> Job | None:
    q = select(Job).where(Job.status == JobStatus.queued.value)
    if job_types:
        if "verify_detection" in job_types:
            # Visual verification is CPU/GPU-heavy: never more running at once than the configured limit, however
            # many verification workers are started (docs/23).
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
    job.status, job.finished_at, job.message = status.value, utcnow(), message
    job.progress = 1.0 if status == JobStatus.succeeded else job.progress
    job.result = result
    job.lease_expires_at = None


def pending_count(db: Session) -> int:
    return len(db.execute(select(Job.id).where(or_(Job.status == "queued", Job.status == "running"))).all())
