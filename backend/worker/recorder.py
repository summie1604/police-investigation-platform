"""Camera recorder: `python -m worker.recorder` (roadmap Phase 3).

Takes ONLY "record_camera" jobs and runs up to PIP_RECORDER_SLOTS of them at the same time, one thread per camera
(each recording is an ffmpeg stream copy, so the threads mostly wait on ffmpeg). Before Phase 3, recordings ran on
the standard worker one job at a time, so a recording request could wait behind an hour of evidence analysis, and a
running recording blocked all analysis.

On SIGTERM it stops claiming, asks every running recording to stop, and waits for each to finalise and save its
footage as evidence (custody stop reason "worker_shutdown"), up to PIP_RECORDER_SHUTDOWN_GRACE_S.
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time

from app.config import get_settings
from app.db import session_factory
from app.models import Job
from app.services import jobs as jobs_svc
from worker import handlers
from worker.runner import execute

log = logging.getLogger("recorder")
JOB_TYPES = ["record_camera"]


def _run(job_id) -> None:
    db = session_factory()()
    try:
        execute(db, db.get(Job, job_id))
    except Exception:  # noqa: BLE001 - execute() records failures; this only guards the thread
        log.exception("recording thread for job %s crashed", job_id)
    finally:
        db.close()


def fill_slots(worker_id: str, active: dict, slots: int) -> int:
    """Claim recordings until every slot is busy; each runs in its own thread. Returns how many were started."""
    for jid in [j for j, t in active.items() if not t.is_alive()]:
        active.pop(jid)
    started = 0
    while len(active) < slots:
        db = session_factory()()
        try:
            jobs_svc.maybe_requeue_expired(db)
            job = jobs_svc.claim_next(db, worker_id, JOB_TYPES)
            if job is None:
                break
            jid = job.id
        finally:
            db.close()
        t = threading.Thread(target=_run, args=(jid,), name=f"record-{jid}", daemon=True)
        active[jid] = t
        t.start()
        started += 1
        log.info("recording job %s started (%d of %d slots busy)", jid, len(active), slots)
    return started


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    s = get_settings()
    worker_id = f"{socket.gethostname()}:{os.getpid()}:recorder"
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    active: dict = {}
    log.info("recorder %s started (%d slots)", worker_id, s.recorder_slots)
    while not stop.is_set():
        fill_slots(worker_id, active, s.recorder_slots)
        stop.wait(s.worker_poll_seconds)
    handlers.SHUTDOWN.set()                     # running recordings stop, finalise and save what they captured
    deadline = time.monotonic() + s.recorder_shutdown_grace_s
    for t in list(active.values()):
        t.join(max(0.0, deadline - time.monotonic()))
    log.info("recorder stopped; %d recording(s) still finalising at exit",
             sum(t.is_alive() for t in active.values()))


if __name__ == "__main__":
    main()
