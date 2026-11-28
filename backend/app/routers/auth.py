"""Login/logout/me and administrator user management."""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.db import get_db
from app.models import AuditEntry, GlobalRole, User, utcnow
from app.schemas import ChangePasswordIn, LoginIn, UserBrief, UserCreate, UserOut, UserUpdate
from app.security.deps import AuthContext, client_ip, get_auth, require_password_current, require_role
from app.security.passwords import hash_password, needs_rehash, password_problems, verify_password
from app.security.sessions import COOKIE_NAME, create_session, revoke_all_for_user, revoke_session
from app.services.timeutil import aware

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    ip = client_ip(request)
    user = db.execute(select(User).where(User.username == body.username.strip().lower())).scalar_one_or_none()
    now = utcnow()
    if user and user.locked_until and aware(user.locked_until) > now:
        audit.record(db, "auth.login", actor=user, ip=ip, outcome="failure", details={"reason": "locked"})
        db.commit()
        raise HTTPException(423, "Account temporarily locked after repeated failed logins")
    ok = verify_password(body.password, user.password_hash if user else None)
    if not user or not ok or not user.is_active:
        if user:
            user.failed_logins += 1
            if user.failed_logins >= s.max_failed_logins:
                user.locked_until, user.failed_logins = now + timedelta(minutes=s.lockout_minutes), 0
        audit.record(db, "auth.login", actor=user, ip=ip, outcome="failure",
                     details={"username": body.username[:64], "reason": "bad credentials or inactive"})
        db.commit()
        raise HTTPException(401, "Invalid username or password")
    user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    token, sess = create_session(db, user, ip, request.headers.get("user-agent"))
    audit.record(db, "auth.login", actor=user, ip=ip)
    db.commit()
    response.set_cookie(COOKIE_NAME, token, httponly=True, secure=s.cookie_secure, samesite="strict",
                        max_age=s.session_absolute_hours * 3600, path="/")
    return {"user": UserOut.model_validate(user), "csrf_token": sess.csrf_token}


@router.post("/auth/logout")
def logout(response: Response, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    sess = db.merge(auth.session)
    revoke_session(db, sess)
    audit.record(db, "auth.logout", actor=auth.user, ip=auth.ip)
    db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(auth: AuthContext = Depends(get_auth)):
    return {"user": UserOut.model_validate(auth.user), "csrf_token": auth.session.csrf_token}


@router.post("/auth/change-password")
def change_password(body: ChangePasswordIn, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    user = db.get(User, auth.user.id)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    if problems := password_problems(body.new_password, user.username):
        raise HTTPException(422, "Password " + "; ".join(problems))
    user.password_hash, user.must_change_password = hash_password(body.new_password), False
    audit.record(db, "auth.password_changed", actor=user, ip=auth.ip)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- users
@router.get("/users/directory", response_model=list[UserBrief])
def directory(auth: AuthContext = Depends(require_password_current), db: Session = Depends(get_db)):
    """Minimal list of active users (for assigning investigators to cases)."""
    return db.execute(select(User).where(User.is_active.is_(True)).order_by(User.full_name)).scalars().all()


@router.get("/users", response_model=list[UserOut])
def list_users(auth: AuthContext = Depends(require_role(GlobalRole.admin)), db: Session = Depends(get_db)):
    return db.execute(select(User).order_by(User.username)).scalars().all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, auth: AuthContext = Depends(require_role(GlobalRole.admin)),
                db: Session = Depends(get_db)):
    username = body.username.lower()
    if db.execute(select(User).where(User.username == username)).scalar_one_or_none():
        raise HTTPException(409, "Username already exists")
    if problems := password_problems(body.initial_password, username):
        raise HTTPException(422, "Password " + "; ".join(problems))
    user = User(username=username, full_name=body.full_name, role=body.role, badge_number=body.badge_number,
                rank_title=body.rank_title, unit=body.unit, password_hash=hash_password(body.initial_password),
                must_change_password=True)
    db.add(user)
    db.flush()
    audit.record(db, "user.create", actor=auth.user, object_type="user", object_id=user.id, ip=auth.ip,
                 details={"username": username, "role": body.role})
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserUpdate, auth: AuthContext = Depends(require_role(GlobalRole.admin)),
                db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "Not found")
    changes = body.model_dump(exclude_unset=True)
    if user.id == auth.user.id and (changes.get("is_active") is False or changes.get("role") not in (None, "admin")):
        raise HTTPException(400, "Administrators cannot deactivate or demote themselves")
    pw = changes.pop("reset_password", None)
    for k, v in changes.items():
        setattr(user, k, v)
    if pw:
        if problems := password_problems(pw, user.username):
            raise HTTPException(422, "Password " + "; ".join(problems))
        user.password_hash, user.must_change_password = hash_password(pw), True
        revoke_all_for_user(db, user.id)
    if changes.get("is_active") is False:
        revoke_all_for_user(db, user.id)
    audit.record(db, "user.update", actor=auth.user, object_type="user", object_id=user.id, ip=auth.ip,
                 details={**changes, "password_reset": bool(pw)})
    db.commit()
    return user


@router.get("/users/{user_id}/activity")
def user_activity(user_id: uuid.UUID, limit: int = 200, auth: AuthContext = Depends(require_password_current),
                  db: Session = Depends(get_db)):
    if auth.user.role != "admin" and auth.user.id != user_id:
        raise HTTPException(403, "Only administrators can view other users' activity")
    rows = db.execute(select(AuditEntry).where(AuditEntry.actor_id == user_id).order_by(AuditEntry.id.desc())
                      .limit(min(limit, 1000))).scalars()
    return [{"at": r.at, "action": r.action, "case_id": r.case_id, "object_type": r.object_type,
             "object_id": r.object_id, "outcome": r.outcome, "ip": r.ip_address} for r in rows]
