"""Re-hash every stored original and compare with the database: `python -m scripts.verify_evidence`.

Records a `hash_verified` / `hash_mismatch` custody entry for each item. Exit code 1 if any mismatch.
Schedule it (e.g. weekly cron) as a standing integrity check, and run it after every restore.
"""

from __future__ import annotations

import sys

from sqlalchemy import select

from app.db import session_factory
from app.models import EvidenceItem
from app.services.evidence import verify_integrity


def main() -> int:
    db = session_factory()()
    bad = 0
    try:
        items = db.execute(select(EvidenceItem).order_by(EvidenceItem.uploaded_at)).scalars().all()
        for ev in items:
            r = verify_integrity(db, ev, None)
            if not r["ok"]:
                bad += 1
                print(f"MISMATCH {ev.evidence_number} {ev.id}: {r['error'] or r['observed_sha256']}")
        print(f"verified {len(items)} evidence items, {bad} problem(s)")
    finally:
        db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
