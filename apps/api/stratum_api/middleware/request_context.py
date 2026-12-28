"""Request correlation ID, security response headers, and redacted access logging."""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from stratum_core.logging import correlation_id_var

logger = logging.getLogger("stratum_api.http")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach X-Correlation-ID, security headers, and log sanitized timing."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        raw_cid = request.headers.get("X-Correlation-ID", "").strip()
        try:
            cid = str(uuid.UUID(raw_cid))
        except ValueError:
            cid = str(uuid.uuid4())
        token = correlation_id_var.set(cid)
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            correlation_id_var.reset(token)

        response.headers["X-Correlation-ID"] = cid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        settings = getattr(request.app.state, "settings", None)
        if settings is not None and (settings.cookie_secure or settings.env == "production"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"

        logger.info(
            "http_request",
            extra={
                "extra_fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "elapsed_ms": elapsed_ms,
                    "correlation_id": cid,
                }
            },
        )
        return response
