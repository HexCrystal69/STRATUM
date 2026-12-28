"""FastAPI request dependencies for DB sessions, authentication, and CSRF."""

from collections.abc import Generator
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from stratum_api.auth.rate_limit import LoginRateLimiter
from stratum_api.auth.sessions import lookup_active_session, verify_csrf_token
from stratum_core.config import Settings
from stratum_core.errors import AuthenticationError, ForbiddenError
from stratum_core.storage.models import User, UserSession


@dataclass(frozen=True)
class AuthContext:
    user: User
    session: UserSession
    via_cookie: bool


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_rate_limiter(request: Request) -> LoginRateLimiter:
    limiter: LoginRateLimiter = request.app.state.login_limiter
    return limiter


def get_db(request: Request) -> Generator[Session, None, None]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    db = factory()
    try:
        yield db
    finally:
        db.close()


def _extract_token(request: Request, cookie_name: str) -> tuple[str | None, bool]:
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        return (token or None), False
    cookie_token = request.cookies.get(cookie_name)
    if cookie_token:
        return cookie_token, True
    return None, False


def get_auth_context(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> AuthContext:
    """Resolve authenticated active user & session; fail closed."""
    raw_token, via_cookie = _extract_token(request, settings.cookie_name)
    if not raw_token:
        raise AuthenticationError()
    resolved = lookup_active_session(db, raw_token)
    if resolved is None:
        raise AuthenticationError("Session is invalid or expired.")
    sess, user = resolved
    return AuthContext(user=user, session=sess, via_cookie=via_cookie)


def require_csrf_if_cookie(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> AuthContext:
    """Require valid CSRF header on state-changing cookie-authenticated requests."""
    if ctx.via_cookie and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        provided = request.headers.get(settings.csrf_header)
        if not verify_csrf_token(ctx.session.csrf_token, provided):
            raise ForbiddenError("Missing or invalid CSRF token.")
    return ctx
