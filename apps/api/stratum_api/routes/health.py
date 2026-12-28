"""Liveness and readiness endpoints (no secrets or internal paths exposed)."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from stratum_api.dependencies import get_app_settings, get_db
from stratum_api.schemas.health import (
    ComponentCheck,
    LivenessResponse,
    ModelAvailability,
    ReadinessResponse,
)
from stratum_core.config import Settings
from stratum_core.storage.db import check_db_connectivity, get_alembic_revision
from stratum_core.storage.heartbeats import get_fresh_workers

router = APIRouter(tags=["health"])


@router.get("/health/live", response_model=LivenessResponse)
def health_live() -> LivenessResponse:
    """Minimal process liveness independent of DB/worker state."""
    return LivenessResponse(status="ok")


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse}},
)
def health_ready(
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> ReadinessResponse:
    """Report actual DB, Alembic migration head, worker heartbeat, and model state."""
    db_ok = False
    db_detail = "unreachable"
    mig_ok = False
    mig_detail = "unavailable"
    worker_ok = False
    worker_detail = "unavailable"

    try:
        db_ok = check_db_connectivity(db)
        db_detail = "connected" if db_ok else "ping_failed"
    except Exception:
        db.rollback()
        db_ok = False
        db_detail = "connection_error"

    if db_ok:
        rev = get_alembic_revision(db)
        if rev == settings.expected_alembic_head:
            mig_ok = True
            mig_detail = f"at_head:{rev}"
        elif rev is None:
            mig_detail = "not_migrated"
        else:
            mig_detail = f"revision_mismatch:{rev}"

    if db_ok and mig_ok:
        try:
            fresh = get_fresh_workers(db, settings.worker_ready_max_age_seconds)
            if fresh:
                worker_ok = True
                worker_detail = f"active_workers:{len(fresh)}"
            else:
                worker_detail = "no_recent_heartbeat"
        except Exception:
            db.rollback()
            worker_detail = "heartbeat_check_error"

    model_avail = ModelAvailability(
        available=False,
        status="not_configured" if not settings.model_mode_enabled else "unavailable",
        detail=(
            "Phase 01 platform-only deployment; no retrieval model configured."
            if not settings.model_mode_enabled
            else "No compatible trained checkpoint loaded."
        ),
    )

    overall_ready = db_ok and mig_ok and worker_ok
    if not overall_ready:
        response.status_code = 503

    return ReadinessResponse(
        status="ready" if overall_ready else "not_ready",
        checked_at=datetime.now(UTC),
        database=ComponentCheck(ready=db_ok, detail=db_detail),
        migrations=ComponentCheck(ready=mig_ok, detail=mig_detail),
        worker=ComponentCheck(ready=worker_ok, detail=worker_detail),
        model_availability=model_avail,
    )
