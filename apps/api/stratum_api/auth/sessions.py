"""Opaque CSPRNG session token generation, SHA-256 hashing, and DB lifecycle."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from stratum_core.storage.models import User, UserSession


def hash_token(raw_token: str) -> str:
    """Hash an opaque session token or user-agent with SHA-256."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_session(
    db: Session,
    user: User,
    ttl_seconds: int,
    user_agent: str | None = None,
) -> tuple[str, UserSession]:
    """Create a persisted opaque session; returns (raw_token, session_row)."""
    raw_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(24)
    now = datetime.now(UTC)
    row = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        csrf_token=csrf_token,
        expires_at=now + timedelta(seconds=ttl_seconds),
        created_at=now,
        last_seen_at=now,
        user_agent_hash=hash_token(user_agent) if user_agent else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return raw_token, row


def lookup_active_session(
    db: Session,
    raw_token: str,
) -> tuple[UserSession, User] | None:
    """Resolve active non-revoked, non-expired session and active user."""
    if not raw_token or len(raw_token) > 256:
        return None
    token_hash = hash_token(raw_token)
    now = datetime.now(UTC)
    stmt = (
        select(UserSession, User)
        .join(User, User.id == UserSession.user_id)
        .where(
            UserSession.token_hash == token_hash,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
            User.is_active.is_(True),
        )
    )
    row = db.execute(stmt).first()
    if row is None:
        return None
    sess, user = row[0], row[1]
    sess.last_seen_at = now
    db.commit()
    return sess, user


def revoke_session(db: Session, session_row: UserSession) -> None:
    """Revoke a session server-side immediately."""
    if session_row.revoked_at is None:
        session_row.revoked_at = datetime.now(UTC)
        db.commit()


def verify_csrf_token(expected: str, provided: str | None) -> bool:
    """Constant-time CSRF token comparison."""
    if not provided:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))
