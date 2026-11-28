"""Backup + restore with deploy/backup.sh and deploy/restore.sh (container mode), then hash verification."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.conftest import FIXTURES, TEST_DB, new_case

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
CONTAINER = os.environ.get("PIP_TEST_PG_CONTAINER", "pip-test-db")


def _have_container() -> bool:
    return shutil.which("docker") is not None and subprocess.run(
        ["docker", "exec", CONTAINER, "true"], capture_output=True).returncode == 0


@pytest.mark.skipif(not _have_container(), reason="needs the PostgreSQL test container for pg_dump/pg_restore")
def test_backup_and_restore_round_trip(alice, tmp_path):
    case = new_case(alice)
    ev = alice.upload(case["id"], FIXTURES / "cam2_20s.mp4").json()
    test_db = TEST_DB.rsplit("/", 1)[1]
    env = {**os.environ, "PIP_BACKUP_MODE": "container", "PIP_PG_CONTAINER": CONTAINER, "PIP_PG_DB": test_db,
           "PIP_EVIDENCE_ROOT": os.environ["PIP_EVIDENCE_ROOT"]}
    r = subprocess.run([str(DEPLOY / "backup.sh"), str(tmp_path / "b")], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    bdir = next((tmp_path / "b").iterdir())
    assert {"db.dump", "evidence.tar", "MANIFEST.sha256", "evidence_index.tsv"} <= {p.name for p in bdir.iterdir()}
    assert ev["sha256"] in (bdir / "evidence_index.tsv").read_text()

    subprocess.run(["docker", "exec", CONTAINER, "psql", "-U", "pip", "-d", test_db, "-c",
                    "DROP DATABASE IF EXISTS pip_restore_t"], capture_output=True)
    subprocess.run(["docker", "exec", CONTAINER, "psql", "-U", "pip", "-d", test_db, "-c",
                    "CREATE DATABASE pip_restore_t"], check=True, capture_output=True)
    restored = tmp_path / "restored"
    renv = {**env, "PIP_PG_DB": "pip_restore_t", "PIP_EVIDENCE_ROOT": str(restored),
            "PIP_DATABASE_URL": TEST_DB.rsplit("/", 1)[0] + "/pip_restore_t",
            "PYTHON": str(Path(os.sys.executable))}
    r = subprocess.run([str(DEPLOY / "restore.sh"), str(bdir)], env=renv, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 problem(s)" in r.stdout
    # restoring again over existing evidence is refused
    r2 = subprocess.run([str(DEPLOY / "restore.sh"), str(bdir)], env=renv, capture_output=True, text=True)
    assert r2.returncode == 2
