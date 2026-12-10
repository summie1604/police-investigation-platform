"""End-to-end deployment smoke test (roadmap Phase 1). Run by deploy/smoke_test.sh inside the API container of an
ISOLATED, EMPTY Compose project; never against a deployment holding evidence (it refuses if any evidence exists).

It feeds one clip through the platform's own upload path (ingest_upload, then investigation_overview.start), switches
fight detection on through the normal settings validation (which applies the production licence gate), waits for
every job to finish and fails unless every job succeeded and an X3D-M fight run completed.

python -m scripts.smoke_pipeline /tmp/smoke.mp4 [--timeout 1800]
"""
from __future__ import annotations

import argparse
import asyncio
import secrets
import sys
import time
from pathlib import Path

from sqlalchemy import func, select, text

from app.db import session_scope
from app.models import Case, CaseMember, EvidenceItem, Job, SystemSetting, User, X3dRun
from app.security.passwords import hash_password


async def _chunks(path: Path):
    with open(path, "rb") as f:
        while b := f.read(1 << 22):
            yield b


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("clip")
    ap.add_argument("--timeout", type=float, default=1800)
    a = ap.parse_args()
    from app.services import evidence as ev_svc
    from app.services import experimental_x3d as x3d
    from app.services import investigation_overview as io

    with session_scope() as db:
        if db.execute(select(func.count()).select_from(EvidenceItem)).scalar():
            sys.exit("refusing: this database already holds evidence; run the smoke test on an empty, isolated project")
        user = User(username="smoke.test", full_name="Deployment smoke test", role="investigator",
                    password_hash=hash_password(secrets.token_urlsafe(24) + "aA1!"), must_change_password=False)
        db.add(user)
        db.flush()
        case = Case(case_number="SMOKE/0001", title="Deployment smoke test", description="Not case evidence.",
                    created_by=user.id)
        db.add(case)
        db.flush()
        db.add(CaseMember(case_id=case.id, user_id=user.id, case_role="lead", added_by=user.id))
        row = db.get(SystemSetting, x3d.SETTING_KEY)
        value = x3d.validate_setting({"enabled": True, "acknowledged_experimental": True})   # licence gate applies
        if row:
            row.value = value
        else:
            db.add(SystemSetting(key=x3d.SETTING_KEY, value=value, updated_by=user.id))
        db.commit()
        av = x3d.availability()
        if not av["available"]:
            sys.exit("FAIL: fight detection is not available in this deployment: " + "; ".join(av["problems"]))
        ev = asyncio.run(ev_svc.ingest_upload(db, case, user, Path(a.clip).name, _chunks(Path(a.clip)),
                                              description=None, source_description=None, camera_id=None,
                                              camera_label=None, ip=None))
        db.commit()
        io.start(db, ev.recording, user)
        db.commit()
        rec_id = ev.recording.id

    t0 = time.time()
    while time.time() - t0 < a.timeout:
        with session_scope() as db:
            n = db.execute(text("SELECT count(*) FROM jobs WHERE status IN ('queued','running')")).scalar()
        if n == 0:
            break
        time.sleep(5)
    else:
        print(f"FAIL: jobs still queued or running after {a.timeout:.0f} s (a worker type is probably missing)")
        with session_scope() as db:
            for j in db.execute(select(Job).where(Job.status.in_(["queued", "running"]))).scalars():
                print("  waiting:", j.job_type, j.status)
        return 1

    ok = True
    with session_scope() as db:
        for j in db.execute(select(Job).order_by(Job.created_at)).scalars():
            print(f"  job {j.job_type:22} {j.status:10} {j.message or ''}"[:160])
            ok &= j.status == "succeeded"
        run = db.execute(select(X3dRun).where(X3dRun.recording_id == rec_id)).scalars().first()
        print("  fight run:", run.status if run else "none", f"({run.windows_scored} windows)" if run else "")
        ok &= bool(run and run.status == "completed" and run.windows_scored > 0)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
