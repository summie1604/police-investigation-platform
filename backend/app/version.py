"""Which code is running (roadmap Phase 2: every result records the code that produced it; stale processes show).

CODE_VERSION comes from PIP_CODE_VERSION (set at image build from the git commit) or, in a git checkout, from
`git rev-parse --short HEAD` with "-dirty" when there are uncommitted changes. It is read once, when the process
starts, so a process left running after the code changed still reports the version it actually runs.
"""
from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STARTED_AT = datetime.now(timezone.utc).isoformat()


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _detect() -> str:
    if v := os.environ.get("PIP_CODE_VERSION", "").strip():
        return v
    sha = _git("rev-parse", "--short=12", "HEAD")
    if not sha:
        return "unknown"
    return sha + ("-dirty" if _git("status", "--porcelain", "--untracked-files=no") else "")


CODE_VERSION = _detect()


def migration_head() -> str | None:
    """The newest migration this code ships."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))     # independent of the working directory
    return ScriptDirectory.from_config(cfg).get_current_head()


def schema_status(db) -> dict:
    from sqlalchemy import text
    current = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    head = migration_head()
    return {"database_revision": current, "code_revision": head, "schema_current": current == head}


def info(db) -> dict:
    return {"code_version": CODE_VERSION, "process_started_at": STARTED_AT, **schema_status(db)}
