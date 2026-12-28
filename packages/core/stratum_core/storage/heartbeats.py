"""Worker heartbeat persistence and freshness queries shared by API and worker."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from stratum_core.storage.models import WorkerHeartbeat


def record_heartbeat(
    db: Session,
    worker_id: str,
    status: str = "alive",
    current_job_id: uuid.UUID | None = None,
) -> WorkerHeartbeat:
    """Upsert worker heartbeat timestamp and active job metadata."""
    now = datetime.now(UTC)
    hb = db.get(WorkerHeartbeat, worker_id)
    if hb is None:
        hb = WorkerHeartbeat(
            worker_id=worker_id,
            status=status,
            started_at=now,
            last_heartbeat_at=now,
            current_job_id=current_job_id,
        )
        db.add(hb)
    else:
        hb.status = status
        hb.last_heartbeat_at = now
        hb.current_job_id = current_job_id
    db.commit()
    return hb


def get_fresh_workers(db: Session, max_age_seconds: int) -> list[WorkerHeartbeat]:
    """Return alive workers that reported a heartbeat within max_age_seconds."""
    cutoff = datetime.now(UTC) - timedelta(seconds=max_age_seconds)
    stmt = (
        select(WorkerHeartbeat)
        .where(
            WorkerHeartbeat.status == "alive",
            WorkerHeartbeat.last_heartbeat_at >= cutoff,
        )
        .order_by(WorkerHeartbeat.last_heartbeat_at.desc())
    )
    return list(db.scalars(stmt).all())
