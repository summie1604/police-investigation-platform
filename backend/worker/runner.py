"""Worker process: `python -m worker.runner`. Run one per GPU (or a few on CPU-only servers)."""

from __future__ import annotations

import logging
import os
import signal
import socket
import time
import traceback

from app.config import get_settings
from app.db import session_factory
from app.models import JobStatus
from app.services import jobs as jobs_svc
from worker.handlers import HANDLERS, JobCancelled

log = logging.getLogger("worker")
_stop = False


def run_one(worker_id: str, job_types: list[str] | None = None) -> bool:
    """Claim and run a single job. Returns True if a job was processed."""
    db = session_factory()()
    try:
        jobs_svc.maybe_requeue_expired(db)
        job = jobs_svc.claim_next(db, worker_id, job_types)
        if job is None:
            return False
        execute(db, job)
        return True
    finally:
        db.close()


def execute(db, job) -> None:
    """Run one claimed job in this session and record the outcome (success, cancellation, retry or failure)."""
    handler = HANDLERS.get(job.job_type)
    log.info("job %s %s started", job.id, job.job_type)
    try:
        if handler is None:
            raise RuntimeError(f"no handler for job type {job.job_type}")
        result = handler(db, job)
        job = db.merge(job)
        jobs_svc.finish(db, job, JobStatus.succeeded, "completed", result)
    except JobCancelled:
        db.rollback()
        job = db.merge(job)
        jobs_svc.finish(db, job, JobStatus.cancelled, "cancelled by user")
    except Exception as exc:  # noqa: BLE001 - every failure must be recorded, never swallowed
        db.rollback()
        job = db.merge(job)
        retry = job.attempts < job.max_attempts and not isinstance(exc, (ValueError, FileNotFoundError))
        if retry:
            job.status, job.message = JobStatus.queued.value, f"attempt {job.attempts} failed: {exc}"[:2000]
        else:
            jobs_svc.finish(db, job, JobStatus.failed, f"{type(exc).__name__}: {exc}"[:2000])
        log.error("job %s failed: %s", job.id, traceback.format_exc())
    db.commit()


_last_anchor = 0.0


def maybe_anchor(job_types: list[str] | None) -> None:
    """Standard worker only: append the audit chain head to the anchor file every few minutes (roadmap Phase 2).
    A PostgreSQL try-lock makes sure only one worker writes at a time."""
    global _last_anchor
    s = get_settings()
    if job_types or not s.audit_anchor_path or time.time() - _last_anchor < s.audit_anchor_minutes * 60:
        return
    _last_anchor = time.time()
    from sqlalchemy import text

    from app import audit
    db = session_factory()()
    try:
        if db.bind.dialect.name != "postgresql" or db.execute(text("SELECT pg_try_advisory_lock(7340002)")).scalar():
            try:
                if rec := audit.anchor(db, s.audit_anchor_path):
                    log.info("audit chain anchored at entry %s", rec["entry_id"])
            finally:
                if db.bind.dialect.name == "postgresql":
                    db.execute(text("SELECT pg_advisory_unlock(7340002)"))
    except Exception:  # noqa: BLE001 - anchoring must never stop job processing; it is retried next period
        log.exception("audit anchoring failed")
    finally:
        db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    types = [t for t in os.environ.get("PIP_WORKER_JOB_TYPES", "").split(",") if t] or None

    def stop(*_):
        global _stop
        _stop = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("worker %s started (job types: %s)", worker_id, types or "all")
    while not _stop:
        maybe_anchor(types)
        if not run_one(worker_id, types):
            time.sleep(get_settings().worker_poll_seconds)


if __name__ == "__main__":
    main()
