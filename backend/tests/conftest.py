"""Test fixtures. Tests run against a real PostgreSQL database (PIP_TEST_DATABASE_URL)."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
# The test videos and model weights are not committed (identifiable people; licensed weights): see
# scripts/make_test_fixtures.sh. Where they are missing (CI), tests that need them are SKIPPED with the reason,
# never silently passed. PIP_TEST_SIMULATE_NO_MEDIA=1 reproduces the CI situation locally.
MEDIA = ("cam1_20s.mp4", "cam2_20s.mp4")
MODELS_DIR = Path(__file__).parent.parent / "models"
MEDIA_PRESENT = (os.environ.get("PIP_TEST_SIMULATE_NO_MEDIA") != "1"
                 and all((FIXTURES / m).exists() for m in MEDIA) and (MODELS_DIR / "yolov8n.pt").exists())
TEST_DB = os.environ.get("PIP_TEST_DATABASE_URL", "postgresql+psycopg://pip:pip_test_only@127.0.0.1:55432/pip_test")
_EVIDENCE = tempfile.mkdtemp(prefix="pip-evidence-")

os.environ.update({
    "PIP_ENVIRONMENT": "test", "PIP_DATABASE_URL": TEST_DB, "PIP_EVIDENCE_ROOT": _EVIDENCE,
    "PIP_COOKIE_SECURE": "false", "PIP_SECRET_KEY": "test-secret-key-0123456789abcdef0123456789",
    "PIP_YOLO_MODEL": str(Path(__file__).parent.parent / "models" / "yolov8n.pt"),
    "PIP_LLM_PROVIDER": os.environ.get("PIP_LLM_PROVIDER", "none"), "PIP_MIN_PASSWORD_LENGTH": "12",
    "PIP_DISPLAY_TIMEZONE": "UTC",
})

PASSWORD = "Correct-Horse-42!"


def _reset_db() -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    eng = create_engine(TEST_DB)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    eng.dispose()
    cfg = Config(str(Path(__file__).parent.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).parent.parent / "migrations"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def database():
    _reset_db()
    from app.db import reset_engine, session_scope
    reset_engine()
    # Fight detection and the analyst are on by default in a real install (docs/19) and chain automatically after
    # analysis. Tests start with both switched OFF so unrelated tests never queue model jobs; tests that need them
    # switch them on explicitly.
    from app.models import SystemSetting
    with session_scope() as db:
        db.add(SystemSetting(key="experimental_x3d", value={"enabled": False}))
        db.add(SystemSetting(key="detection_analyst", value={"enabled": False, "vision_enabled": False}))
        db.add(SystemSetting(key="auto_investigate", value={"enabled": False}))  # tests start analysis explicitly
        db.add(SystemSetting(key="verification", value={"enabled": False}))      # docs/23; tests switch it on
    yield
    reset_engine()
    shutil.rmtree(_EVIDENCE, ignore_errors=True)


@pytest.fixture(scope="session")
def app():
    from app.main import create_app
    return create_app()


def make_user(username: str, role: str = "investigator", full_name: str | None = None):
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import User
    from app.security.passwords import hash_password
    with session_scope() as db:
        u = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
        if u is None:
            u = User(username=username, full_name=full_name or username.title(), role=role,
                     password_hash=hash_password(PASSWORD), must_change_password=False, badge_number=username.upper())
            db.add(u)
            db.flush()
        return u.id


class Client:
    """TestClient wrapper that logs in and sends the CSRF token on unsafe requests."""

    def __init__(self, app, username: str):
        from fastapi.testclient import TestClient
        self.c = TestClient(app)
        r = self.c.post("/api/auth/login", json={"username": username, "password": PASSWORD})
        assert r.status_code == 200, r.text
        self.csrf = r.json()["csrf_token"]
        self.user = r.json()["user"]

    def _h(self, headers=None):
        return {"X-CSRF-Token": self.csrf, **(headers or {})}

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, **kw):
        return self.c.post(url, headers=self._h(kw.pop("headers", None)), **kw)

    def patch(self, url, **kw):
        return self.c.patch(url, headers=self._h(kw.pop("headers", None)), **kw)

    def put(self, url, **kw):
        return self.c.put(url, headers=self._h(kw.pop("headers", None)), **kw)

    def delete(self, url, **kw):
        return self.c.delete(url, headers=self._h(kw.pop("headers", None)), **kw)

    def upload(self, case_id: str, path: Path, filename: str | None = None, **params):
        from urllib.parse import quote
        return self.post(f"/api/cases/{case_id}/evidence", content=path.read_bytes(), params=params,
                         headers={"X-Filename": quote(filename or path.name), "Content-Type": "application/octet-stream"})


@pytest.fixture(scope="session")
def users():
    return {name: make_user(name, role) for name, role in
            [("admin1", "admin"), ("alice", "investigator"), ("bob", "investigator"), ("sam", "supervisor"),
             ("vera", "investigator")]}


@pytest.fixture(scope="session")
def alice(app, users):
    return Client(app, "alice")


@pytest.fixture(scope="session")
def bob(app, users):
    return Client(app, "bob")


@pytest.fixture(scope="session")
def admin(app, users):
    return Client(app, "admin1")


@pytest.fixture(scope="session")
def sam(app, users):
    return Client(app, "sam")


@pytest.fixture(scope="session")
def vera(app, users):
    return Client(app, "vera")


_counter = {"n": 0}


def new_case(client: Client, **extra) -> dict:
    _counter["n"] += 1
    r = client.post("/api/cases", json={"case_number": f"T-{os.getpid()}-{_counter['n']}", "title": "Test case",
                                        "description": "test", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def run_worker_until_idle(max_jobs: int = 20) -> int:
    """Run queued standard jobs, and camera jobs (which have their own workers since roadmap Phase 3), one at a time."""
    from app.services.jobs import LIVE_JOB_TYPES
    from worker.runner import run_one
    n = 0
    while n < max_jobs and (run_one("test-worker") or run_one("test-live-worker", list(LIVE_JOB_TYPES))):
        n += 1
    return n


def _needs_media(item) -> bool:
    """A test needs the uncommitted media if its own code or any fixture it uses refers to the fixture videos."""
    import inspect
    srcs = [item.function]
    for defs in getattr(item, "_fixtureinfo", None).name2fixturedefs.values() if getattr(item, "_fixtureinfo", None) else []:
        srcs += [d.func for d in defs]
    for f in srcs:
        try:
            code = inspect.getsource(f)
        except (OSError, TypeError):
            continue
        if "FIXTURES" in code or "VIDEO" in code or "_rec(" in code or "upload(" in code:
            return True
    return False


def pytest_collection_modifyitems(config, items):
    if MEDIA_PRESENT:
        return
    skip = pytest.mark.skip(reason="test media / model weights not present (not committed; scripts/make_test_fixtures.sh)")
    for item in items:
        if _needs_media(item):
            item.add_marker(skip)
