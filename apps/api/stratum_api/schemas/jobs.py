"""Job queue DTOs including strict Phase 01 platform diagnostic input."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator


class DiagnosticJobRequest(BaseModel):
    note: str | None = Field(default=None, max_length=120)
    simulated_steps: int = Field(default=2, ge=1, le=3)

    @field_validator("note")
    @classmethod
    def sanitize_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
            raise ValueError("Note must not contain control characters.")
        return cleaned


class JobResponse(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    repository_id: uuid.UUID | None = None
    job_type: str
    status: str
    idempotency_key: str | None = None
    progress_pct: int
    progress_message: str | None = None
    attempt: int
    max_attempts: int
    cancel_requested: bool
    result: dict[str, Any] | None = None
    error_code: str | None = None
    error_message_sanitized: str | None = None
    correlation_id: uuid.UUID
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
