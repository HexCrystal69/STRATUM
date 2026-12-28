"""Worker handler for allowlisted Phase 02 'ingest' jobs."""

from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from stratum_core.config import Settings
from stratum_core.errors import StratumError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.ingestion.pipeline import ingest_repository_commit
from stratum_core.storage.models import Job, Repository
from stratum_worker.handlers.diagnostic import JobCancelledError
from stratum_worker.queue import renew_lease


def run_ingest_job(
    db: Session,
    job: Job,
    worker_id: str,
    settings: Settings,
) -> dict[str, Any]:
    """Execute a real hardened repository ingestion job with cooperative cancel checkpoints."""
    if job.cancel_requested:
        raise JobCancelledError()
    if job.repository_id is None:
        raise StratumError("INVALID_INGEST_JOB", "Ingest job missing repository_id.", 422)

    repository = db.get(Repository, job.repository_id)
    if repository is None or repository.deleted_at is not None:
        raise StratumError("REPOSITORY_NOT_FOUND", "Target repository not found.", 404)

    requested_ref = str(job.request_payload_json.get("commit_or_ref", "")).strip()
    if not requested_ref:
        raise StratumError("MISSING_COMMIT_OR_REF", "Ingest job missing commit_or_ref.", 422)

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
        return ingest_repository_commit(
            db,
            repository,
            job_id=job.id,
            requested_ref=requested_ref,
            artifacts=artifacts,
            allow_local_fixture=settings.allow_local_fixture_ingest,
            fixtures_dir=Path(settings.fixtures_dir),
            require_exact_sha=settings.require_exact_commit_sha,
            check_dns=settings.ingestion_check_dns,
            progress_cb=_on_progress,
        )
    except JobCancelledError:
        db.rollback()
        raise
    except StratumError as exc:
        db.rollback()
        repo_row = db.get(Repository, repository.id)
        if repo_row is not None:
            repo_row.ingestion_status = "error"
            repo_row.last_error_code = exc.code[:64]
            repo_row.last_error_message_sanitized = exc.message[:500]
            db.commit()
        raise
    except Exception as exc:
        db.rollback()
        repo_row = db.get(Repository, repository.id)
        if repo_row is not None:
            repo_row.ingestion_status = "error"
            repo_row.last_error_code = "INGEST_INTERNAL_ERROR"
            repo_row.last_error_message_sanitized = f"Ingestion failed ({type(exc).__name__})."
            db.commit()
        raise
