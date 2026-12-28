"""Phase 02 ingestion tables: snapshots, snapshot_files, symbol_lineages, symbol_versions, structural_edges.

Revision ID: 0002_phase02_ingestion
Revises: 0001_phase01_foundation
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_phase02_ingestion"
down_revision: str | None = "0001_phase01_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Extend repositories with pinned commit metadata & sanitized parse summary
    op.add_column("repositories", sa.Column("requested_ref", sa.String(length=255), nullable=True))
    op.add_column(
        "repositories", sa.Column("resolved_commit_sha", sa.String(length=40), nullable=True)
    )
    op.add_column(
        "repositories", sa.Column("last_error_code", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "repositories",
        sa.Column("last_error_message_sanitized", sa.String(length=500), nullable=True),
    )
    op.add_column("repositories", sa.Column("parse_summary_json", sa.JSON(), nullable=True))

    # Widen allowlisted job types to include 'ingest'
    op.drop_constraint("ck_jobs_job_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_job_type",
        "jobs",
        "job_type IN ('platform_diagnostic', 'ingest')",
    )

    op.create_table(
        "snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("commit_sha", sa.String(length=40), nullable=False),
        sa.Column("tree_sha", sa.String(length=40), nullable=False),
        sa.Column("requested_ref", sa.String(length=255), nullable=True),
        sa.Column("parent_shas", sa.JSON(), nullable=False),
        sa.Column("author_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("commit_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("parser_name", sa.String(length=64), nullable=False),
        sa.Column("parser_version", sa.String(length=64), nullable=False),
        sa.Column("parser_config_sha256", sa.String(length=64), nullable=False),
        sa.Column("parse_summary_json", sa.JSON(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("state IN ('staging', 'ready', 'failed')", name="ck_snapshots_state"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repository_id", "commit_sha", name="uq_snapshots_repo_commit"),
    )
    op.create_index("ix_snapshots_repo_state", "snapshots", ["repository_id", "state"])

    op.create_table(
        "snapshot_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("git_mode", sa.String(length=16), nullable=False),
        sa.Column("git_blob_oid", sa.String(length=40), nullable=True),
        sa.Column("raw_sha256", sa.String(length=64), nullable=True),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("encoding", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("symbol_count", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "status IN ("
            "'parsed','partial','error','excluded_binary','excluded_unsupported',"
            "'excluded_symlink','excluded_gitlink','excluded_oversized',"
            "'excluded_lfs','excluded_path','excluded_encoding'"
            ")",
            name="ck_snapshot_files_status",
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("snapshot_id", "file_path", name="uq_snapshot_files_snap_path"),
    )
    op.create_index("ix_snapshot_files_snap_status", "snapshot_files", ["snapshot_id", "status"])

    op.create_table(
        "symbol_lineages",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("first_seen_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("initial_address", sa.Text(), nullable=False),
        sa.Column("initial_kind", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "initial_kind IN ('module', 'class', 'method', 'function')",
            name="ck_symbol_lineages_kind",
        ),
        sa.ForeignKeyConstraint(["first_seen_snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_symbol_lineages_repo", "symbol_lineages", ["repository_id"])

    op.create_table(
        "symbol_versions",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("lineage_id", sa.String(length=40), nullable=False),
        sa.Column("parent_symbol_version_id", sa.String(length=40), nullable=True),
        sa.Column("qualified_address", sa.Text(), nullable=False),
        sa.Column("symbol_name", sa.Text(), nullable=False),
        sa.Column("symbol_kind", sa.String(length=16), nullable=False),
        sa.Column("decorator_role", sa.String(length=32), nullable=False),
        sa.Column("is_async", sa.Boolean(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column("start_byte", sa.Integer(), nullable=False),
        sa.Column("end_byte", sa.Integer(), nullable=False),
        sa.Column("declaration_includes_decorators", sa.Boolean(), nullable=False),
        sa.Column("blob_sha256", sa.String(length=64), nullable=False),
        sa.Column("body_hash", sa.String(length=64), nullable=False),
        sa.Column("signature_text", sa.Text(), nullable=False),
        sa.Column("parse_status", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "symbol_kind IN ('module', 'class', 'method', 'function')",
            name="ck_symbol_versions_kind",
        ),
        sa.CheckConstraint("parse_status IN ('ok', 'partial')", name="ck_symbol_versions_parse"),
        sa.CheckConstraint("start_line >= 1 AND end_line >= start_line", name="ck_sym_lines"),
        sa.CheckConstraint("start_byte >= 0 AND end_byte >= start_byte", name="ck_sym_bytes"),
        sa.ForeignKeyConstraint(["lineage_id"], ["symbol_lineages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["parent_symbol_version_id"], ["symbol_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "snapshot_id", "qualified_address", name="uq_symbol_versions_snap_addr"
        ),
    )
    op.create_index(
        "ix_symbol_versions_repo_snap_active",
        "symbol_versions",
        ["repository_id", "snapshot_id", "is_active"],
    )
    op.create_index(
        "ix_symbol_versions_parent",
        "symbol_versions",
        ["snapshot_id", "parent_symbol_version_id"],
    )

    op.create_table(
        "structural_edges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("source_symbol_version_id", sa.String(length=40), nullable=False),
        sa.Column("target_symbol_version_id", sa.String(length=40), nullable=True),
        sa.Column("target_external_name", sa.Text(), nullable=True),
        sa.Column("edge_kind", sa.String(length=16), nullable=False),
        sa.Column("resolved", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "edge_kind IN ('contains', 'imports', 'inherits')",
            name="ck_structural_edges_kind",
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_symbol_version_id"], ["symbol_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["target_symbol_version_id"], ["symbol_versions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_structural_edges_snap_src",
        "structural_edges",
        ["snapshot_id", "source_symbol_version_id"],
    )


def downgrade() -> None:
    op.drop_table("structural_edges")
    op.drop_table("symbol_versions")
    op.drop_table("symbol_lineages")
    op.drop_table("snapshot_files")
    op.drop_table("snapshots")
    op.drop_constraint("ck_jobs_job_type", "jobs", type_="check")
    op.create_check_constraint("ck_jobs_job_type", "jobs", "job_type IN ('platform_diagnostic')")
    op.drop_column("repositories", "parse_summary_json")
    op.drop_column("repositories", "last_error_message_sanitized")
    op.drop_column("repositories", "last_error_code")
    op.drop_column("repositories", "resolved_commit_sha")
    op.drop_column("repositories", "requested_ref")
