"""Server-side sessions. The cookie carries a random token; the DB stores only its SHA-256."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import User, UserSession, utcnow

COOKIE_NAME = "pip_session"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def create_session(db: Session, user: User, ip: str | None, user_agent: str | None) -> tuple[str, UserSession]:
    s = get_settings()
    token = secrets.token_urlsafe(32)
    sess = UserSession(
        user_id=user.id,
        token_hash=_hash(token),
        csrf_token=secrets.token_urlsafe(32),
        expires_at=utcnow() + timedelta(hours=s.session_absolute_hours),
        ip_address=ip,
        user_agent=(user_agent or "")[:300],
    )
    db.add(sess)
    db.flush()
    return token, sess


def resolve_session(db: Session, token: str | None) -> UserSession | None:
    """Return the live session for a cookie token, enforcing idle and absolute timeouts."""
    if not token:
        return None
    sess = db.execute(select(UserSession).where(UserSession.token_hash == _hash(token))).scalar_one_or_none()
    if sess is None or sess.revoked_at is not None:
        return None
    now = utcnow()
    idle = timedelta(minutes=get_settings().session_idle_minutes)
    if _aware(sess.expires_at) <= now or _aware(sess.last_seen_at) + idle <= now:
        sess.revoked_at = now
        db.commit()
        return None
    if not sess.user.is_active:
        return None
    # Touch at most once a minute to limit write load.
    if now - _aware(sess.last_seen_at) > timedelta(seconds=60):
        sess.last_seen_at = now
        db.commit()
    return sess


def revoke_session(db: Session, sess: UserSession) -> None:
    sess.revoked_at = utcnow()


def revoke_all_for_user(db: Session, user_id) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
