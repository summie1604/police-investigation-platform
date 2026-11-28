"""FastAPI dependencies for authentication, CSRF, global roles and case-level access.

Authorisation is enforced here, on the server, for every request. A user who is not a member of a
case receives 404 for that case and everything in it, so case existence is not disclosed.
"""

from __future__ import annotations

import hmac
import uuid
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Case, CaseMember, CaseRole, GlobalRole, User, UserSession
from app.security.sessions import COOKIE_NAME, resolve_session

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# Case capability → minimum case role
_RANK = {CaseRole.viewer.value: 0, CaseRole.reviewer.value: 1, CaseRole.investigator.value: 2, CaseRole.lead.value: 3}
CAPABILITY = {
    "view": CaseRole.viewer.value,
    "review": CaseRole.reviewer.value,
    "edit": CaseRole.investigator.value,
    "manage": CaseRole.lead.value,
}


@dataclass
class AuthContext:
    user: User
    session: UserSession
    ip: str | None


def client_ip(request: Request) -> str | None:
    # The reverse proxy sets X-Forwarded-For; uvicorn is started with --proxy-headers
    # and trusts only the proxy, so request.client.host is already the real client.
    return request.client.host if request.client else None


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    sess = resolve_session(db, request.cookies.get(COOKIE_NAME))
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    if request.method not in SAFE_METHODS:
        sent = request.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(sent, sess.csrf_token):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF token missing or invalid")
    return AuthContext(user=sess.user, session=sess, ip=client_ip(request))


def require_password_current(auth: AuthContext = Depends(get_auth)) -> AuthContext:
    if auth.user.must_change_password:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password change required")
    return auth


def require_role(*roles: GlobalRole):
    allowed = {r.value for r in roles}

    def dep(auth: AuthContext = Depends(require_password_current)) -> AuthContext:
        if auth.user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        return auth

    return dep


def case_membership(db: Session, user: User, case_id: uuid.UUID) -> CaseMember | None:
    return db.execute(
        select(CaseMember).where(CaseMember.case_id == case_id, CaseMember.user_id == user.id)
    ).scalar_one_or_none()


def check_case_access(db: Session, user: User, case_id: uuid.UUID | None, capability: str = "view") -> CaseMember:
    """Raise 404 if the user may not see the case, 403 if they may see it but not do `capability`."""
    if case_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    member = case_membership(db, user, case_id)
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if _RANK[member.case_role] < _RANK[CAPABILITY[capability]]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Case role '{member.case_role}' cannot {capability}")
    case = db.get(Case, case_id)
    if capability in ("edit",) and case is not None and case.status == "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, "Case is archived and read-only")
    return member


def can(member: CaseMember, capability: str) -> bool:
    return _RANK[member.case_role] >= _RANK[CAPABILITY[capability]]
