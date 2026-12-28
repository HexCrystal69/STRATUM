"""Phase 07 model lifecycle, atomic serving tuples, audits, GPU leases & job types.

Revision ID: 0007_phase07_model_lifecycle
Revises: 0006_phase06_dynamic_memory
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_phase07_model_lifecycle"
down_revision: str | None = "0006_phase06_dynamic_memory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_jobs_job_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_job_type",
        "jobs",
        "job_type IN ('platform_diagnostic', 'ingest', 'sync', 'training_run', 'consolidation')",
    )

    op.create_table(
        "active_model_tuples",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("namespace_key", sa.String(length=128), nullable=False),
        sa.Column("checkpoint_id", sa.Uuid(), nullable=False),
        sa.Column("anchor_key", sa.String(length=128), nullable=False),
        sa.Column("anchor_commit_sha", sa.String(length=40), nullable=True),
        sa.Column("dynamic_config_sha256", sa.String(length=64), nullable=False),
        sa.Column("router_policy_version", sa.String(length=64), nullable=False),
        sa.Column("calibrator_sha256", sa.String(length=64), nullable=False),
        sa.Column("epoch", sa.BigInteger(), nullable=False),
        sa.Column("previous_tuple_id", sa.Uuid(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("promoted_by", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("epoch >= 1", name="ck_active_model_tuple_epoch"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["checkpoint_id"], ["model_checkpoints.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["previous_tuple_id"], ["active_model_tuples.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["promoted_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "repository_id", "namespace_key", "epoch", name="uq_active_tuple_repo_ns_epoch"
        ),
    )
    op.create_index(
        "ix_active_tuple_repo_ns_current",
        "active_model_tuples",
        ["repository_id", "namespace_key", "is_current"],
    )

    op.create_table(
        "model_lifecycle_audits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("repository_id", sa.Uuid(), nullable=True),
        sa.Column("checkpoint_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=48), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("from_checkpoint_id", sa.Uuid(), nullable=True),
        sa.Column("to_checkpoint_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("outcome IN ('allow', 'deny', 'error')", name="ck_ml_audit_outcome"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["checkpoint_id"], ["model_checkpoints.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ml_audit_repo_created",
        "model_lifecycle_audits",
        ["repository_id", "created_at"],
    )

    op.create_table(
        "gpu_resource_leases",
        sa.Column("resource_key", sa.String(length=64), nullable=False),
        sa.Column("holder_id", sa.String(length=128), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "purpose IN ('training_run', 'consolidation', 'inference_exclusive')",
            name="ck_gpu_lease_purpose",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("resource_key"),
    )


def downgrade() -> None:
    op.drop_table("gpu_resource_leases")
    op.drop_table("model_lifecycle_audits")
    op.drop_table("active_model_tuples")
    op.drop_constraint("ck_jobs_job_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_job_type",
        "jobs",
        "job_type IN ('platform_diagnostic', 'ingest', 'sync')",
    )
