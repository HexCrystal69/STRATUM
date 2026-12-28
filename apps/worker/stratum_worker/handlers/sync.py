"""Worker handler for allowlisted Phase 03 'sync' jobs."""

from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from stratum_core.config import Settings
from stratum_core.errors import StratumError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.storage.models import Job, Repository
from stratum_core.structure.incremental import FaultInjectorFn, sync_repository_commit
from stratum_worker.handlers.diagnostic import JobCancelledError
from stratum_worker.queue import renew_lease


def run_sync_job(
    db: Session,
    job: Job,
    worker_id: str,
    settings: Settings,
    *,
    fault_injector: FaultInjectorFn | None = None,
) -> dict[str, Any]:
    """Execute an incremental repository sync job with cooperative cancel checkpoints.

    Note: ``fault_injector`` is strictly a Python-only test seam and is never exposed
    via API payloads, environment variables, or worker CLI flags.
    """
    if job.cancel_requested:
        raise JobCancelledError()
    if job.repository_id is None:
        raise StratumError("INVALID_SYNC_JOB", "Sync job missing repository_id.", 422)

    repository = db.get(Repository, job.repository_id)
    if repository is None or repository.deleted_at is not None:
        raise StratumError("REPOSITORY_NOT_FOUND", "Target repository not found.", 404)

    requested_ref = str(job.request_payload_json.get("commit_or_ref", "")).strip()
    if not requested_ref:
        raise StratumError("MISSING_COMMIT_OR_REF", "Sync job missing commit_or_ref.", 422)

    raw_base = job.request_payload_json.get("expected_base_sha")
    expected_base = str(raw_base).strip().lower() if raw_base else None

    artifacts = ArtifactStore(settings.artifacts_dir)

    def _on_progress(pct: int, msg: str) -> None:
        if not renew_lease(
            db,
            job.id,
            worker_id,
            settings.worker_lease_seconds,
            progress_pct=pct,
            progress_message=msg,
        ):
            raise JobCancelledError()

    try:
        return sync_repository_commit(
            db,
            repository,
            job_id=job.id,
            requested_ref=requested_ref,
            expected_base_sha=expected_base,
            artifacts=artifacts,
            allow_local_fixture=settings.allow_local_fixture_ingest,
            fixtures_dir=Path(settings.fixtures_dir),
            require_exact_sha=settings.require_exact_commit_sha,
            check_dns=settings.ingestion_check_dns,
            max_fetch_depth=settings.sync_max_fetch_depth,
            progress_cb=_on_progress,
            fault_injector=fault_injector,
        )
    except JobCancelledError:
        db.rollback()
        raise
    except StratumError as exc:
        # Preserve prior valid repository head & ready status on failed sync!
        db.rollback()
        repo_row = db.get(Repository, repository.id)
        if repo_row is not None:
            repo_row.last_error_code = exc.code[:64]
            repo_row.last_error_message_sanitized = exc.message[:500]
            db.commit()
        raise
    except Exception as exc:
        db.rollback()
        repo_row = db.get(Repository, repository.id)
        if repo_row is not None:
            repo_row.last_error_code = "SYNC_INTERNAL_ERROR"
            repo_row.last_error_message_sanitized = f"Sync failed ({type(exc).__name__})."
            db.commit()
        raise
