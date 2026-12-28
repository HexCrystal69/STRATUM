"""Phase 08 evaluation jobs link and job_type check widening (forward-only)."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_phase08_evaluation_jobs"
down_revision: str | None = "0007_phase07_model_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_jobs_job_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_job_type",
        "jobs",
        "job_type IN ('platform_diagnostic', 'ingest', 'sync', 'training_run', "
        "'consolidation', 'evaluation')",
    )
    op.add_column(
        "evaluation_runs",
        sa.Column("job_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_evaluation_runs_job_id",
        "evaluation_runs",
        "jobs",
        ["job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_eval_runs_job_id", "evaluation_runs", ["job_id"])


def downgrade() -> None:
    op.drop_index("ix_eval_runs_job_id", table_name="evaluation_runs")
    op.drop_constraint("fk_evaluation_runs_job_id", "evaluation_runs", type_="foreignkey")
    op.drop_column("evaluation_runs", "job_id")
    op.drop_constraint("ck_jobs_job_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_job_type",
        "jobs",
        "job_type IN ('platform_diagnostic', 'ingest', 'sync', 'training_run', 'consolidation')",
    )
