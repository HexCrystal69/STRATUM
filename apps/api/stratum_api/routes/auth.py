"""Authentication endpoints: login, logout, and current identity."""

import uuid

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from stratum_api.auth.passwords import verify_password
from stratum_api.auth.rate_limit import LoginRateLimiter
from stratum_api.auth.sessions import create_session, revoke_session
from stratum_api.dependencies import (
    AuthContext,
    get_app_settings,
    get_auth_context,
    get_db,
    get_rate_limiter,
    require_csrf_if_cookie,
)
from stratum_api.schemas.auth import LoginRequest, LoginResponse, RepoScope, UserIdentity
from stratum_core.config import Settings
from stratum_core.errors import AuthenticationError, RateLimitError
from stratum_core.logging import correlation_id_var
from stratum_core.storage.models import AuditEvent, RepositoryMembership, User
from stratum_core.types import AuditOutcome

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _build_identity(db: Session, user: User, csrf_token: str | None = None) -> UserIdentity:
    scopes_rows = db.execute(
        select(RepositoryMembership.repository_id, RepositoryMembership.role).where(
            RepositoryMembership.user_id == user.id
        )
    ).all()
    scopes = [RepoScope(repository_id=r[0], role=r[1]) for r in scopes_rows]
    return UserIdentity(
        id=user.id,
        username=user.username,
        email=user.email,
        global_role=user.global_role,
        repo_scopes=scopes,
        csrf_token=csrf_token,
    )


def _record_audit(
    db: Session,
    action: str,
    outcome: AuditOutcome,
    actor_user_id: uuid.UUID | None = None,
    resource_id: str | None = None,
) -> None:
    raw_cid = correlation_id_var.get()
    try:
        cid = uuid.UUID(raw_cid)
    except ValueError:
        cid = None
    db.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action=action,
            resource_type="session",
            resource_id=resource_id,
            outcome=outcome.value,
            correlation_id=cid,
            metadata_json={},
        )
    )
    db.commit()


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
    limiter: LoginRateLimiter = Depends(get_rate_limiter),  # noqa: B008
) -> LoginResponse:
    """Authenticate local user with Argon2id and issue HttpOnly opaque session cookie."""
    client_host = request.client.host if request.client else "unknown"
    rate_key = f"{client_host}:{payload.username.lower()}"
    if limiter.is_limited(rate_key):
        _record_audit(db, "auth.login_rate_limited", AuditOutcome.DENY)
        raise RateLimitError()

    user = db.scalar(
        select(User).where(User.username == payload.username.strip())
    )
    if user is None or not user.is_active or not verify_password(
        user.password_hash, payload.password
    ):
        limiter.record_failure(rate_key)
        _record_audit(db, "auth.login_failed", AuditOutcome.DENY)
        raise AuthenticationError("Invalid credentials.")

    limiter.reset(rate_key)
    raw_token, sess = create_session(
        db,
        user=user,
        ttl_seconds=settings.session_ttl_seconds,
        user_agent=request.headers.get("User-Agent"),
    )
    response.set_cookie(
        key=settings.cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_seconds,
        path="/",
    )
    _record_audit(
        db,
        "auth.login_succeeded",
        AuditOutcome.ALLOW,
        actor_user_id=user.id,
        resource_id=str(sess.id),
    )
    return LoginResponse(
        user=_build_identity(db, user, csrf_token=sess.csrf_token),
        csrf_token=sess.csrf_token,
        expires_at=sess.expires_at,
    )


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> Response:
    """Invalidate current session server-side and clear cookie."""
    revoke_session(db, ctx.session)
    _record_audit(
        db,
        "auth.logout",
        AuditOutcome.ALLOW,
        actor_user_id=ctx.user.id,
        resource_id=str(ctx.session.id),
    )
    response.delete_cookie(key=settings.cookie_name, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=UserIdentity)
def me(
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> UserIdentity:
    """Return authenticated user identity, repo scopes, and current session CSRF token."""
    return _build_identity(db, ctx.user, csrf_token=ctx.session.csrf_token)
