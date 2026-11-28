"""Authentication, sessions, CSRF, lockout, RBAC."""

from fastapi.testclient import TestClient

from tests.conftest import PASSWORD, Client, make_user, new_case


def test_login_sets_httponly_cookie_and_returns_csrf(app, users):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert r.json()["csrf_token"]
    assert "password_hash" not in r.text


def test_bad_password_rejected_and_unauthenticated_blocked(app, users):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": "alice", "password": "wrong"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "nobody", "password": "wrong"}).status_code == 401
    assert c.get("/api/cases").status_code == 401


def test_lockout_after_repeated_failures(app):
    make_user("locky")
    c = TestClient(app)
    for _ in range(5):
        assert c.post("/api/auth/login", json={"username": "locky", "password": "nope"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "locky", "password": PASSWORD}).status_code == 423


def test_csrf_required_for_state_changes(app, alice):
    r = alice.c.post("/api/cases", json={"case_number": "CSRF-1", "title": "x"})  # no header
    assert r.status_code == 403
    r = alice.c.post("/api/cases", json={"case_number": "CSRF-1", "title": "x"}, headers={"X-CSRF-Token": "forged"})
    assert r.status_code == 403


def test_logout_revokes_session(app, users):
    c = Client(app, "bob")
    assert c.get("/api/auth/me").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401


def test_passwords_hashed_with_argon2(users):
    from app.db import session_scope
    from app.models import User
    with session_scope() as db:
        u = db.get(User, users["alice"])
        assert u.password_hash.startswith("$argon2id$")


def test_must_change_password_blocks_api(app, admin):
    r = admin.post("/api/users", json={"username": "newbie", "full_name": "New Bie", "role": "investigator",
                                       "initial_password": "Temporary-Pass-1"})
    assert r.status_code == 201, r.text
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": "newbie", "password": "Temporary-Pass-1"})
    csrf = r.json()["csrf_token"]
    assert c.get("/api/cases").status_code == 403
    weak = c.post("/api/auth/change-password", json={"current_password": "Temporary-Pass-1", "new_password": "short"},
                  headers={"X-CSRF-Token": csrf})
    assert weak.status_code == 422
    ok = c.post("/api/auth/change-password", json={"current_password": "Temporary-Pass-1",
                                                   "new_password": "Much-Better-Pass-9"}, headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 200
    assert c.get("/api/cases").status_code == 200


def test_role_based_access(admin, alice):
    assert alice.get("/api/users").status_code == 403
    assert alice.get("/api/audit").status_code == 403
    assert admin.get("/api/users").status_code == 200
    # administrators manage the system but do not get implicit case access, and cannot create cases
    case = new_case(alice)
    assert admin.get(f"/api/cases/{case['id']}").status_code == 404
    assert admin.post("/api/cases", json={"case_number": "ADM-1", "title": "x"}).status_code == 403


def test_security_headers(alice):
    r = alice.get("/api/cases")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
