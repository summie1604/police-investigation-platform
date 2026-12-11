"""Append-only, hash-chained audit log.

Each entry stores the SHA-256 of the previous entry, so deleting or editing any row breaks the
chain and is detected by `verify_chain`. Writers serialise on a PostgreSQL advisory lock so the
chain never forks under concurrency.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import AuditEntry, User, utcnow

GENESIS = "0" * 64
_LOCK_KEY = 7_340_001


def _canonical(entry: AuditEntry) -> str:
    payload = {
        "at": entry.at.isoformat() if isinstance(entry.at, datetime) else str(entry.at),
        "actor_id": str(entry.actor_id) if entry.actor_id else None,
        "actor_username": entry.actor_username,
        "action": entry.action,
        "case_id": str(entry.case_id) if entry.case_id else None,
        "object_type": entry.object_type,
        "object_id": entry.object_id,
        "ip_address": entry.ip_address,
        "outcome": entry.outcome,
        "details": entry.details,
        "prev_hash": entry.prev_hash,
    }
    return json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))


def record(
    db: Session,
    action: str,
    *,
    actor: User | None = None,
    case_id: uuid.UUID | None = None,
    object_type: str | None = None,
    object_id: object | None = None,
    ip: str | None = None,
    outcome: str = "success",
    details: dict | None = None,
) -> AuditEntry:
    """Add an audit entry to the current transaction (committed with the caller's work)."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    last = db.execute(select(AuditEntry.entry_hash).order_by(AuditEntry.id.desc()).limit(1)).scalar()
    entry = AuditEntry(
        at=utcnow(),
        actor_id=actor.id if actor else None,
        actor_username=actor.username if actor else None,
        action=action,
        case_id=case_id,
        object_type=object_type,
        object_id=str(object_id) if object_id is not None else None,
        ip_address=ip,
        outcome=outcome,
        details=details,
        prev_hash=last or GENESIS,
    )
    entry.entry_hash = hashlib.sha256(_canonical(entry).encode()).hexdigest()
    db.add(entry)
    db.flush()
    return entry


def verify_chain(db: Session) -> dict:
    prev = GENESIS
    count = 0
    for entry in db.execute(select(AuditEntry).order_by(AuditEntry.id)).scalars():
        count += 1
        if entry.prev_hash != prev:
            return {"ok": False, "entries_checked": count, "broken_at_id": entry.id, "reason": "prev_hash mismatch"}
        # Timestamps round-trip through the DB; normalise tz for SQLite which drops tzinfo.
        if entry.at.tzinfo is None:
            from datetime import timezone
            entry_at = entry.at.replace(tzinfo=timezone.utc)
            original = entry.at
            entry.at = entry_at
            expected = hashlib.sha256(_canonical(entry).encode()).hexdigest()
            entry.at = original
        else:
            expected = hashlib.sha256(_canonical(entry).encode()).hexdigest()
        if expected != entry.entry_hash:
            return {"ok": False, "entries_checked": count, "broken_at_id": entry.id, "reason": "entry content altered"}
        prev = entry.entry_hash
    return {"ok": True, "entries_checked": count}


# ---------------------------------------------------------------- external anchors (roadmap Phase 2)
# The chain alone detects editing or deleting single rows, but someone with write access to the database could
# rewrite the whole chain consistently. Anchors defeat that: the chain head (entry id + hash) is copied regularly to
# a file OUTSIDE the database (PIP_AUDIT_ANCHOR_PATH, on backup media / a NAS / WORM storage), and printed in every
# report. verify_anchors() checks that every anchored entry still exists with the same hash.

def head(db: Session) -> dict | None:
    e = db.execute(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1)).scalars().first()
    return {"entry_id": e.id, "entry_hash": e.entry_hash, "at": e.at.isoformat()} if e else None


def _anchors(path: str) -> list[dict]:
    import os
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def anchor(db: Session, path: str) -> dict | None:
    """Append the current chain head to the anchor file if it moved since the last anchor. Returns what was written."""
    import os
    from app.version import CODE_VERSION
    h = head(db)
    if not path or h is None:
        return None
    previous = _anchors(path)
    if previous and previous[-1].get("entry_id") == h["entry_id"]:
        return None
    rec = {"anchored_at": utcnow().isoformat(), **h, "code_version": CODE_VERSION}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:            # append-only use; put the file on append-only/WORM media
        f.write(json.dumps(rec, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return rec


def verify_anchors(db: Session, path: str) -> dict:
    """Every anchored entry must still exist with the anchored hash (detects a rewritten or truncated chain)."""
    if not path:
        return {"configured": False}
    rows = _anchors(path)
    bad = []
    for a in rows:
        e = db.get(AuditEntry, a["entry_id"])
        if e is None:
            bad.append({"entry_id": a["entry_id"], "reason": "anchored entry missing from the database"})
        elif e.entry_hash != a["entry_hash"]:
            bad.append({"entry_id": a["entry_id"], "reason": "anchored hash differs: the chain was rewritten"})
    return {"configured": True, "ok": not bad, "anchors_checked": len(rows), "mismatches": bad[:20],
            "last_anchor": rows[-1] if rows else None}
