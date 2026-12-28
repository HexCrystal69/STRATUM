"""Health and readiness schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class LivenessResponse(BaseModel):
    status: Literal["ok"]


class ComponentCheck(BaseModel):
    ready: bool
    detail: str


class ModelAvailability(BaseModel):
    available: bool
    status: Literal["not_configured", "unavailable", "ready"]
    detail: str


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checked_at: datetime
    database: ComponentCheck
    migrations: ComponentCheck
    worker: ComponentCheck
    model_availability: ModelAvailability
