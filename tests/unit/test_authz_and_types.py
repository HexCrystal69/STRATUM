"""Unit tests for domain enums, schemas, and error handling."""

import pytest
from pydantic import ValidationError

from stratum_api.schemas.jobs import DiagnosticJobRequest
from stratum_core.types import TERMINAL_JOB_STATUSES, JobStatus, JobType


def test_job_type_allowlist_phase03() -> None:
    assert [t.value for t in JobType] == [
        "platform_diagnostic",
        "ingest",
        "sync",
        "training_run",
        "consolidation",
        "evaluation",
    ]


def test_terminal_job_statuses() -> None:
    assert JobStatus.SUCCEEDED in TERMINAL_JOB_STATUSES
    assert JobStatus.FAILED in TERMINAL_JOB_STATUSES
    assert JobStatus.CANCELLED in TERMINAL_JOB_STATUSES
    assert JobStatus.QUEUED not in TERMINAL_JOB_STATUSES
    assert JobStatus.RUNNING not in TERMINAL_JOB_STATUSES


def test_diagnostic_job_request_rejects_control_chars_and_bounds_steps() -> None:
    ok = DiagnosticJobRequest(note="  smoke check  ", simulated_steps=2)
    assert ok.note == "smoke check"
    assert ok.simulated_steps == 2

    with pytest.raises(ValidationError):
        DiagnosticJobRequest(note="bad\x00note", simulated_steps=1)

    with pytest.raises(ValidationError):
        DiagnosticJobRequest(note="ok", simulated_steps=99)
