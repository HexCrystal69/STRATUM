"""FastAPI application factory with strict error envelopes and security middleware."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from stratum_api.auth.rate_limit import LoginRateLimiter
from stratum_api.middleware.request_context import RequestContextMiddleware
from stratum_api.routes import (
    auth,
    evaluations,
    health,
    jobs,
    models,
    repositories,
    retrieval,
    training,
)
from stratum_api.schemas.common import ErrorBody, ErrorEnvelope
from stratum_core.config import Settings, get_settings
from stratum_core.errors import StratumError
from stratum_core.logging import configure_logging, correlation_id_var
from stratum_core.storage.db import create_db_engine, create_session_factory

logger = logging.getLogger("stratum_api")


def create_app(
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> FastAPI:
    """Create configured FastAPI app. Dependency injection supported for isolated tests."""
    resolved = settings or get_settings()
    configure_logging(resolved.log_level, resolved.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if session_factory is None:
            engine = create_db_engine(resolved)
            app.state.engine = engine
            app.state.session_factory = create_session_factory(engine)
        else:
            app.state.engine = None
            app.state.session_factory = session_factory
        yield
        if getattr(app.state, "engine", None) is not None:
            app.state.engine.dispose()

    app = FastAPI(
        title="STRATUM API",
        version="0.8.0",
        description=(
            "STRATUM Phase 08 API: complete full-stack research platform with secure repository "
            "lifecycle, versioned index generations, conservative lineage/diff, persistent dynamic "
            "memory, adaptive routing (P1 stratum) with active-tuple checkpoint serving, "
            "selective consolidation/training jobs, audited promotion/rollback, and durable "
            "evaluation jobs with safe export."
        ),
        lifespan=lifespan,
        docs_url="/docs" if resolved.env != "production" else None,
        redoc_url=None,
    )
    app.state.settings = resolved
    app.state.login_limiter = LoginRateLimiter(
        max_attempts=resolved.login_max_attempts,
        window_seconds=resolved.login_window_seconds,
    )

    if resolved.cors_origins_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved.cors_origins_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=[
                "Content-Type",
                "Authorization",
                resolved.csrf_header,
                "Idempotency-Key",
            ],
        )

    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(StratumError)
    async def handle_stratum_error(_request: Request, exc: StratumError) -> JSONResponse:
        body = ErrorEnvelope(
            error=ErrorBody(
                code=exc.code,
                message=exc.message,
                correlation_id=correlation_id_var.get(),
                details=exc.details,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = [
            {"loc": list(err.get("loc", ())), "msg": err.get("msg", "Invalid input")}
            for err in exc.errors()
        ]
        body = ErrorEnvelope(
            error=ErrorBody(
                code="VALIDATION_ERROR",
                message="Request validation failed.",
                correlation_id=correlation_id_var.get(),
                details={"fields": safe_errors},
            )
        )
        return JSONResponse(status_code=422, content=body.model_dump())

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        body = ErrorEnvelope(
            error=ErrorBody(
                code=f"HTTP_{exc.status_code}",
                message=str(exc.detail),
                correlation_id=correlation_id_var.get(),
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled_exception",
            extra={"extra_fields": {"type": type(exc).__name__}},
        )
        body = ErrorEnvelope(
            error=ErrorBody(
                code="INTERNAL_ERROR",
                message="An unexpected internal error occurred.",
                correlation_id=correlation_id_var.get(),
            )
        )
        return JSONResponse(status_code=500, content=body.model_dump())

    default_error_responses = {
        401: {"model": ErrorEnvelope, "description": "Authentication required or invalid session"},
        403: {"model": ErrorEnvelope, "description": "Forbidden or invalid CSRF token"},
        404: {"model": ErrorEnvelope, "description": "Resource not found"},
        422: {"model": ErrorEnvelope, "description": "Validation error"},
        500: {"model": ErrorEnvelope, "description": "Internal server error"},
    }
    app.include_router(health.router)
    app.include_router(auth.router, responses=default_error_responses)  # type: ignore[arg-type]
    app.include_router(repositories.router, responses=default_error_responses)  # type: ignore[arg-type]
    app.include_router(retrieval.router, responses=default_error_responses)  # type: ignore[arg-type]
    app.include_router(evaluations.router, responses=default_error_responses)  # type: ignore[arg-type]
    app.include_router(models.router, responses=default_error_responses)  # type: ignore[arg-type]
    app.include_router(training.router, responses=default_error_responses)  # type: ignore[arg-type]
    app.include_router(jobs.router, responses=default_error_responses)  # type: ignore[arg-type]
    return app


app = create_app()
