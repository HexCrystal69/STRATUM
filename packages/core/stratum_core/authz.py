"""Deny-by-default authorization helpers enforced in the service/storage layer."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from stratum_core.errors import ForbiddenError
from stratum_core.storage.models import Job, Repository, RepositoryMembership, User
from stratum_core.types import GlobalRole, RepoRole

_REPO_ROLE_RANK: dict[str, int] = {
    RepoRole.VIEWER.value: 1,
    RepoRole.MAINTAINER.value: 2,
    RepoRole.OWNER.value: 3,
}


def is_admin(user: User) -> bool:
    return user.is_active and user.global_role == GlobalRole.ADMIN.value


def get_authorized_repository_ids(db: Session, user: User) -> list[uuid.UUID] | None:
    """Return None if admin (all repos), otherwise list of accessible repo IDs."""
    if not user.is_active:
        return []
    if is_admin(user):
        return None
    stmt = (
        select(RepositoryMembership.repository_id)
        .join(Repository, Repository.id == RepositoryMembership.repository_id)
        .where(
            RepositoryMembership.user_id == user.id,
            Repository.deleted_at.is_(None),
        )
    )
    return list(db.scalars(stmt).all())


def require_repository_role(
    db: Session,
    user: User,
    repository_id: uuid.UUID,
    min_role: RepoRole = RepoRole.VIEWER,
) -> None:
    """Raise ForbiddenError unless user is active admin or holds >= min_role."""
    if not user.is_active:
        raise ForbiddenError()
    if is_admin(user):
        return
    role_val = db.scalar(
        select(RepositoryMembership.role).where(
            RepositoryMembership.repository_id == repository_id,
            RepositoryMembership.user_id == user.id,
        )
    )
    if role_val is None or _REPO_ROLE_RANK.get(role_val, 0) < _REPO_ROLE_RANK[min_role.value]:
        raise ForbiddenError()


def can_access_job(db: Session, user: User, job: Job) -> bool:
    """Check owner, global admin, or repository membership for a job."""
    if not user.is_active:
        return False
    if is_admin(user) or job.owner_id == user.id:
        return True
    if job.repository_id is not None:
        role_val = db.scalar(
            select(RepositoryMembership.role).where(
                RepositoryMembership.repository_id == job.repository_id,
                RepositoryMembership.user_id == user.id,
            )
        )
        return role_val is not None
    return False
