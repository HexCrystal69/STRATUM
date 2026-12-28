"""Main entrypoint for the STRATUM durable background worker."""

import logging
import os
import signal
import socket
import threading
import uuid
from types import FrameType

from sqlalchemy.orm import Session, sessionmaker

from stratum_core.config import Settings, get_settings
from stratum_core.errors import StratumError
from stratum_core.logging import configure_logging
from stratum_core.storage.db import create_db_engine, create_session_factory
from stratum_core.types import JobType
from stratum_worker.handlers.diagnostic import JobCancelledError, run_platform_diagnostic
from stratum_worker.handlers.evaluation import run_evaluation_job
from stratum_worker.handlers.ingestion import run_ingest_job
from stratum_worker.handlers.sync import run_sync_job
from stratum_worker.handlers.training import run_training_job
from stratum_worker.lifecycle import record_heartbeat
from stratum_worker.queue import claim_next_job, mark_cancelled, mark_failed, mark_succeeded

logger = logging.getLogger("stratum_worker")


def _make_worker_id() -> str:
    host = socket.gethostname()[:48]
    return f"worker-{host}-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def process_one_job(
    factory: sessionmaker[Session],
    worker_id: str,
    settings: Settings,
    step_delay_seconds: float = 0.35,
) -> bool:
    """Attempt to claim and execute a single allowlisted job. Returns True if a job was handled."""
    with factory() as db:
        job = claim_next_job(db, worker_id, settings.worker_lease_seconds)
        if job is None:
            return False
        job_id = job.id
        job_type = job.job_type
        logger.info(
            "claimed_job",
            extra={"extra_fields": {"job_id": str(job_id), "type": job_type}},
        )
        record_heartbeat(db, worker_id, status="alive", current_job_id=job_id)

        try:
            if job_type == JobType.PLATFORM_DIAGNOSTIC.value:
                result = run_platform_diagnostic(
                    db,
                    job,
                    worker_id,
                    settings.worker_lease_seconds,
                    step_delay_seconds=step_delay_seconds,
                )
                mark_succeeded(db, job_id, worker_id, result)
                logger.info("job_succeeded", extra={"extra_fields": {"job_id": str(job_id)}})
            elif job_type == JobType.INGEST.value:
                result = run_ingest_job(db, job, worker_id, settings)
                mark_succeeded(db, job_id, worker_id, result)
                logger.info("job_succeeded", extra={"extra_fields": {"job_id": str(job_id)}})
            elif job_type == JobType.SYNC.value:
                result = run_sync_job(db, job, worker_id, settings)
                mark_succeeded(db, job_id, worker_id, result)
                logger.info("job_succeeded", extra={"extra_fields": {"job_id": str(job_id)}})
            elif job_type in (JobType.TRAINING_RUN.value, JobType.CONSOLIDATION.value):
                result = run_training_job(db, job, worker_id, settings)
                mark_succeeded(db, job_id, worker_id, result)
                logger.info("job_succeeded", extra={"extra_fields": {"job_id": str(job_id)}})
            elif job_type == JobType.EVALUATION.value:
                result = run_evaluation_job(db, job, worker_id, settings)
                mark_succeeded(db, job_id, worker_id, result)
                logger.info("job_succeeded", extra={"extra_fields": {"job_id": str(job_id)}})
            else:
                mark_failed(
                    db,
                    job_id,
                    worker_id,
                    error_code="UNSUPPORTED_JOB_TYPE",
                    error_message_sanitized="Job type is not permitted by this worker.",
                    retryable=False,
                )
        except JobCancelledError:
            mark_cancelled(db, job_id, worker_id)
            logger.info("job_cancelled", extra={"extra_fields": {"job_id": str(job_id)}})
        except StratumError as exc:
            db.rollback()
            logger.warning(
                "job_rejected",
                extra={"extra_fields": {"job_id": str(job_id), "code": exc.code}},
            )
            mark_failed(
                db,
                job_id,
                worker_id,
                error_code=exc.code,
                error_message_sanitized=exc.message,
                retryable=exc.status_code >= 500,
            )
        except Exception as exc:
            db.rollback()
            logger.exception("job_failed", extra={"extra_fields": {"job_id": str(job_id)}})
            mark_failed(
                db,
                job_id,
                worker_id,
                error_code="WORKER_EXECUTION_ERROR",
                error_message_sanitized=f"Job failed with {type(exc).__name__}.",
                retryable=True,
            )
        finally:
            try:
                record_heartbeat(db, worker_id, status="alive", current_job_id=None)
            except Exception:
                db.rollback()
        return True


def run_worker() -> None:
    """Run persistent poll + heartbeat loop until SIGTERM/SIGINT."""
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    engine = create_db_engine(settings)
    factory = create_session_factory(engine)
    worker_id = _make_worker_id()
    stop_event = threading.Event()

    def _handle_stop(signum: int, _frame: FrameType | None) -> None:
        logger.info("worker_stopping", extra={"extra_fields": {"signal": signum}})
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    def _heartbeat_loop() -> None:
        while not stop_event.is_set():
            try:
                with factory() as hb_db:
                    record_heartbeat(hb_db, worker_id, status="alive")
            except Exception:
                logger.exception("heartbeat_error")
            stop_event.wait(settings.worker_heartbeat_interval_seconds)

    hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True, name="worker-heartbeat")
    hb_thread.start()
    logger.info("worker_started", extra={"extra_fields": {"worker_id": worker_id}})

    try:
        while not stop_event.is_set():
            try:
                handled = process_one_job(factory, worker_id, settings)
                if not handled:
                    stop_event.wait(settings.worker_poll_interval_seconds)
            except Exception:
                logger.exception("worker_loop_error")
                stop_event.wait(min(5.0, settings.worker_poll_interval_seconds * 2))
    finally:
        stop_event.set()
        try:
            with factory() as db:
                record_heartbeat(db, worker_id, status="stopped")
        except Exception:
            logger.exception("shutdown_heartbeat_error")
        engine.dispose()
        logger.info("worker_stopped", extra={"extra_fields": {"worker_id": worker_id}})


if __name__ == "__main__":
    run_worker()
