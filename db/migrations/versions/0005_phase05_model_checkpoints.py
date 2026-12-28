"""Phase 05 model checkpoint registry table (forward-only migration).

Revision ID: 0005_phase05_model_checkpoints
Revises: 0004_phase04_evaluations
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_phase05_model_checkpoints"
down_revision: str | None = "0004_phase04_evaluations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_checkpoints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("checkpoint_key", sa.String(length=128), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("architecture", sa.String(length=128), nullable=False),
        sa.Column("base_model_id", sa.String(length=128), nullable=False),
        sa.Column("base_model_revision", sa.String(length=64), nullable=False),
        sa.Column("license_id", sa.String(length=64), nullable=False),
        sa.Column("adapter_or_weights_sha256", sa.String(length=64), nullable=False),
        sa.Column("tokenizer_sha256", sa.String(length=64), nullable=False),
        sa.Column("target_format_version", sa.String(length=64), nullable=False),
        sa.Column("dataset_id", sa.String(length=128), nullable=False),
        sa.Column("dataset_manifest_sha256", sa.String(length=64), nullable=False),
        sa.Column("protocol_sha256", sa.String(length=64), nullable=True),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("artifact_rel_path", sa.Text(), nullable=False),
        sa.Column("is_cpu_fixture_only", sa.Boolean(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "mode IN ('dsi','trained_stair','stratum','cpu_fixture_demo')",
            name="ck_model_checkpoints_mode",
        ),
        sa.CheckConstraint(
            "role IN ('baseline','research_candidate','cpu_demo')",
            name="ck_model_checkpoints_role",
        ),
        sa.CheckConstraint(
            "status IN ('candidate','verified','active','retired','failed')",
            name="ck_model_checkpoints_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("checkpoint_key", name="uq_model_checkpoints_key"),
    )
    op.create_index(
        "ix_model_checkpoints_mode_status",
        "model_checkpoints",
        ["mode", "status"],
    )


def downgrade() -> None:
    op.drop_table("model_checkpoints")
