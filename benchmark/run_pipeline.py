"""End-to-end benchmark runner (docs/24). Feeds each clip through the platform's OWN upload path on the ISOLATED
benchmark database, exactly as the upload route does (ingest_upload, then investigation_overview.start), and lets the
six benchmark workers run every enabled capability. Clips are processed ONE AT A TIME so time and resource use can be
attributed to a clip and to a stage.

Nothing here changes a model, threshold or setting. It refuses to run against any database other than pip_bench.

Per clip it records: ingest time, every job's queue/start/finish time, and CPU% / RSS sampled at 2 Hz for each worker
(including the X3D subprocess) and for the Ollama runner. Model outputs are read from the database afterwards by
score.py.

PYTHONPATH=backend backend/.venv/bin/python benchmark/run_pipeline.py --manifest benchmark/annotations.csv
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))

import psutil  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.db import session_scope  # noqa: E402
from app.models import Case, CaseMember, User  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402
from app.services import evidence as ev_svc  # noqa: E402
from app.services import investigation_overview as io  # noqa: E402

CASE_NUMBER = "BENCH/2026-12"
USERNAME = "bench.runner"


def _guard():
    url = os.environ.get("PIP_DATABASE_URL", "")
    dbs = {"/pip_bench": ".benchdata", "/pip_devset": ".devsetdata", "/pip_cpubench": ".cpubenchdata"}
    if not url.endswith(tuple(dbs)):
        sys.exit("refusing: PIP_DATABASE_URL must point at an isolated benchmark database (" + ", ".join(dbs) + ")")
    if next(v for k, v in dbs.items() if url.endswith(k)) not in os.environ.get("PIP_EVIDENCE_ROOT", ""):
        sys.exit("refusing: PIP_EVIDENCE_ROOT does not match the benchmark database")


def setup(db, case_number: str = CASE_NUMBER) -> tuple[User, Case]:
    user = db.execute(select(User).where(User.username == USERNAME)).scalar_one_or_none()
    if not user:
        pw = os.urandom(18).hex() + "Aa1!"
        user = User(username=USERNAME, full_name="Benchmark runner", role="investigator", password_hash=hash_password(pw),
                    must_change_password=False)
        db.add(user)
        db.flush()
        cred = Path(os.environ["PIP_EVIDENCE_ROOT"]).parent / "BENCH_CREDENTIALS.md"
        cred.write_text(f"# Benchmark database only (pip_bench), local\n\n| {USERNAME} | {pw} | investigator |\n")
        cred.chmod(0o600)
    case = db.execute(select(Case).where(Case.case_number == case_number)).scalar_one_or_none()
    if not case:
        case = Case(case_number=case_number, title="Benchmark: UCF-Crime test clips (research use only)",
                    description="Isolated benchmark database. Not real case evidence.", created_by=user.id)
        db.add(case)
        db.flush()
        db.add(CaseMember(case_id=case.id, user_id=user.id, case_role="lead", added_by=user.id))
    db.commit()
    return user, case


async def _chunks(path: Path):
    with open(path, "rb") as f:
        while b := f.read(1 << 22):
            yield b


class Monitor(threading.Thread):
    """Samples CPU% and RSS of each benchmark worker (+ children, e.g. the X3D subprocess) and the Ollama runners."""

    def __init__(self, pids: dict[str, int], out: Path):
        super().__init__(daemon=True)
        self.pids, self.out, self.stop_flag = pids, out, threading.Event()
        self.procs: dict[str, dict[int, psutil.Process]] = {k: {} for k in [*pids, "ollama"]}

    def _tree(self, name: str) -> list[psutil.Process]:
        roots = []
        if name == "ollama":
            roots = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").startswith("ollama")]
        else:
            try:
                roots = [psutil.Process(self.pids[name])]
            except psutil.NoSuchProcess:
                return []
        found = []
        for r in roots:
            try:
                found += [r, *r.children(recursive=True)]
            except psutil.NoSuchProcess:
                pass
        cache = self.procs[name]
        live = {}
        for p in found:
            live[p.pid] = cache.get(p.pid) or p
            if p.pid not in cache:
                try:
                    p.cpu_percent(None)                     # prime
                except psutil.NoSuchProcess:
                    pass
        self.procs[name] = live
        return list(live.values())

    def run(self):
        with open(self.out, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "process", "cpu_percent", "rss_mb"])
            while not self.stop_flag.is_set():
                t = time.time()
                for name in self.procs:
                    cpu = rss = 0.0
                    for p in self._tree(name):
                        try:
                            cpu += p.cpu_percent(None)
                            rss += p.memory_info().rss / 1e6
                        except psutil.NoSuchProcess:
                            pass
                    w.writerow([round(t, 2), name, round(cpu, 1), round(rss, 1)])
                f.flush()
                self.stop_flag.wait(0.5)

    def stop(self):
        self.stop_flag.set()
        self.join(5)


def wait_idle(db_factory, timeout_s: float) -> str:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        with db_factory() as db:
            n = db.execute(text("SELECT count(*) FROM jobs WHERE status IN ('queued','running')")).scalar()
        if n == 0:
            return "idle"
        time.sleep(2)
    return "timeout"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--videos", default=os.path.expanduser("~/Downloads/police-model-research/data/ucf"))
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--timeout", type=float, default=3 * 3600)
    ap.add_argument("--out", default=str(HERE / "results" / "runs"), help="run-record folder (keep the locked baseline untouched)")
    ap.add_argument("--case", default=CASE_NUMBER)
    a = ap.parse_args()
    _guard()
    pfx = next((p for k, p in (("/pip_devset", "devset_"), ("/pip_cpubench", "cpubench_"))
                if os.environ["PIP_DATABASE_URL"].endswith(k)), "")
    pids = dict(line.split() for line in open(HERE / "logs" / f"{pfx}worker_pids.txt") if line.strip())
    pids = {k: int(v) for k, v in pids.items()}
    for k, p in pids.items():
        if not psutil.pid_exists(p):
            sys.exit(f"benchmark worker {k} (pid {p}) is not running")
    rows = list(csv.DictReader(open(a.manifest)))
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    with session_scope() as db:
        user, case = setup(db, a.case)
        uid, cid = user.id, case.id
    for row in rows:
        vid = row["video_id"]
        if a.only and vid not in a.only:
            continue
        res_path = out_dir / f"{vid}.json"
        if res_path.exists():
            continue
        path = Path(a.videos) / vid
        mon = Monitor(pids, out_dir / f"{vid}.resources.csv")
        mon.start()
        t_upload = time.time()
        with session_scope() as db:
            user, case = db.get(User, uid), db.get(Case, cid)
            ev = asyncio.run(ev_svc.ingest_upload(db, case, user, vid, _chunks(path), description=None,
                                                   source_description="UCF-Crime test set (research use only)",
                                                   camera_id=None, camera_label=None, ip=None))
            db.refresh(ev)
            t_ingested = time.time()
            started = None
            if io.auto_setting(db)["enabled"] and ev.recording is not None and ev.processing_status == "ready":
                started = io.start(db, ev.recording, user)
                db.commit()
            rec_id, ev_id, status = (str(ev.recording.id) if ev.recording else None), str(ev.id), ev.processing_status
        state = wait_idle(session_scope, a.timeout)
        t_done = time.time()
        mon.stop()
        with session_scope() as db:
            jobs = [dict(r._mapping) for r in db.execute(text(
                "SELECT id::text, job_type, status, attempts, message, created_at, started_at, finished_at FROM jobs "
                "WHERE created_at >= to_timestamp(:t) ORDER BY created_at"), {"t": t_upload - 1})]
        for j in jobs:
            for k in ("created_at", "started_at", "finished_at"):
                j[k] = j[k].timestamp() if j[k] else None
        json.dump({"video_id": vid, "evidence_id": ev_id, "recording_id": rec_id, "processing_status": status,
                   "started": started, "wait": state, "t_upload": t_upload, "ingest_s": round(t_ingested - t_upload, 3),
                   "wall_s": round(t_done - t_upload, 3), "jobs": jobs,
                   "finished_at": datetime.now(timezone.utc).isoformat()}, open(res_path, "w"), indent=1, default=str)
        print(f"{vid}: {state} in {t_done - t_upload:.0f} s, {len(jobs)} jobs", flush=True)


if __name__ == "__main__":
    main()
