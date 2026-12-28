"""Bounded, safe platform diagnostic job handler (Phase 01 only).

Never accepts or executes arbitrary shell commands, SQL, paths, or code.
"""

import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from stratum_core.storage.db import check_db_connectivity, get_alembic_revision
from stratum_core.storage.models import Job
from stratum_worker.queue import renew_lease


class JobCancelledError(Exception):
    """Raised when cooperative cancellation is detected at a checkpoint."""


def run_platform_diagnostic(
    db: Session,
    job: Job,
    worker_id: str,
    lease_seconds: int,
    step_delay_seconds: float = 0.35,
) -> dict[str, Any]:
    """Run bounded database/migration health probes with cooperative cancel checkpoints."""
    t0 = time.perf_counter()
    raw_steps = job.request_payload_json.get("simulated_steps", 2)
    steps = max(1, min(3, int(raw_steps))) if isinstance(raw_steps, int) else 2
    note = job.request_payload_json.get("note")
    safe_note = str(note)[:120] if isinstance(note, str) else None

    if job.cancel_requested:
        raise JobCancelledError()

    db_ok = False
    revision: str | None = None
    for idx in range(1, steps + 1):
        pct = int((idx / (steps + 1)) * 100)
        msg = f"Diagnostic probe step {idx}/{steps}"
        if not renew_lease(
            db, job.id, worker_id, lease_seconds, progress_pct=pct, progress_message=msg
        ):
            raise JobCancelledError()
        if idx == 1:
            db_ok = check_db_connectivity(db)
        elif idx == 2 or steps == 1:
            revision = get_alembic_revision(db)
        if step_delay_seconds > 0:
            time.sleep(step_delay_seconds)

    if revision is None:
        revision = get_alembic_revision(db)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "check": "platform_diagnostic",
        "db_ping_ok": db_ok,
        "alembic_revision": revision,
        "worker_id": worker_id,
        "steps_completed": steps,
        "elapsed_ms": elapsed_ms,
        "completed_at": datetime.now(UTC).isoformat(),
        "note": safe_note,
    }
