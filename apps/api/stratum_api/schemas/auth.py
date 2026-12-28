"""Authentication and identity DTOs."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class RepoScope(BaseModel):
    repository_id: uuid.UUID
    role: str


class UserIdentity(BaseModel):
    id: uuid.UUID
    username: str
    email: str | None = None
    global_role: str
    repo_scopes: list[RepoScope] = []
    csrf_token: str | None = None


class LoginResponse(BaseModel):
    user: UserIdentity
    csrf_token: str
    expires_at: datetime
    auth_scheme: str = "cookie"
