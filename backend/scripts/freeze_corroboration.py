"""Freeze the fight-corroboration measurements of existing X3D-M runs (roadmap Phase 2, after migration 0011).

New runs are frozen automatically once both the fight run and detection/tracking have finished. This script does
the same for runs that completed before that existed. It never changes a run that is already frozen, so it is safe
to run repeatedly.  python -m scripts.freeze_corroboration
"""
from sqlalchemy import select

from app import audit
from app.db import session_scope
from app.models import X3dRun
from app.services import fight


def main() -> None:
    done = skipped = 0
    with session_scope() as db:
        ids = [r.id for r in db.execute(select(X3dRun).where(X3dRun.status == "completed")).scalars()]
    for rid in ids:
        with session_scope() as db:
            run = db.get(X3dRun, rid)
            if fight.freeze_corroboration(db, run):
                audit.record(db, "fight.corroboration_frozen", case_id=run.case_id, object_type="x3d_run",
                             object_id=run.id, details={"rule": run.corroboration["rule"],
                                                        "incidents": len(run.corroboration["incidents"]),
                                                        "backfilled_rule": bool(run.corroboration.get("backfilled"))})
                done += 1
            else:
                skipped += 1
    print(f"frozen {done} run(s); {skipped} already frozen or not ready (tracking not finished)")


if __name__ == "__main__":
    main()
