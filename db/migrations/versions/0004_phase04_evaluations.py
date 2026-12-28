"""Phase 04 evaluation tables: evaluation_runs and metrics (forward-only migration).

Revision ID: 0004_phase04_evaluations
Revises: 0003_phase03_versioned_indexing
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_phase04_evaluations"
down_revision: str | None = "0003_phase03_versioned_indexing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=True),
        sa.Column("protocol_id", sa.String(length=64), nullable=False),
        sa.Column("protocol_sha256", sa.String(length=64), nullable=False),
        sa.Column("dataset_manifest_sha256", sa.String(length=64), nullable=False),
        sa.Column("index_generation_id", sa.Uuid(), nullable=True),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=True),
        sa.Column("model_revision", sa.String(length=64), nullable=True),
        sa.Column("split", sa.String(length=32), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("hardware_json", sa.JSON(), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("raw_artifact_path", sa.Text(), nullable=True),
        sa.Column("raw_artifact_sha256", sa.String(length=64), nullable=True),
        sa.Column("limitations_note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "mode IN ('bm25','dense','hybrid','dsi','zero_shot_structural','trained_stair','stratum')",
            name="ck_evaluation_runs_mode",
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','blocked')",
            name="ck_evaluation_runs_status",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["index_generation_id"], ["index_generations.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_eval_runs_protocol_split_mode",
        "evaluation_runs",
        ["protocol_id", "split", "mode", "created_at"],
    )

    op.create_table(
        "metrics",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_run_id", sa.Uuid(), nullable=False),
        sa.Column("metric_name", sa.String(length=64), nullable=False),
        sa.Column("slice_key", sa.String(length=128), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=True),
        sa.Column("ci_low", sa.Float(), nullable=True),
        sa.Column("ci_high", sa.Float(), nullable=True),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evaluation_run_id"], ["evaluation_runs.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "evaluation_run_id",
            "metric_name",
            "slice_key",
            name="uq_metrics_run_name_slice",
        ),
    )
    op.create_index("ix_metrics_run_name", "metrics", ["evaluation_run_id", "metric_name"])


def downgrade() -> None:
    op.drop_table("metrics")
    op.drop_table("evaluation_runs")
