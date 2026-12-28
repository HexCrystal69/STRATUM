"""Phase 06 version-scoped dynamic memory tables (forward-only migration).

Revision ID: 0006_phase06_dynamic_memory
Revises: 0005_phase05_model_checkpoints
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_phase06_dynamic_memory"
down_revision: str | None = "0005_phase05_model_checkpoints"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dynamic_memory_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("index_generation_id", sa.Uuid(), nullable=False),
        sa.Column("parent_revision_id", sa.Uuid(), nullable=True),
        sa.Column("revision_seq", sa.BigInteger(), nullable=False),
        sa.Column("anchor_key", sa.String(length=128), nullable=False),
        sa.Column("anchor_kind", sa.String(length=24), nullable=False),
        sa.Column("anchor_snapshot_id", sa.Uuid(), nullable=True),
        sa.Column("anchor_commit_sha", sa.String(length=40), nullable=True),
        sa.Column("algorithm_version", sa.String(length=48), nullable=False),
        sa.Column("config_sha256", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("eligible_count", sa.Integer(), nullable=False),
        sa.Column("member_count", sa.Integer(), nullable=False),
        sa.Column("tombstone_count", sa.Integer(), nullable=False),
        sa.Column("reused_entry_count", sa.Integer(), nullable=False),
        sa.Column("computed_entry_count", sa.Integer(), nullable=False),
        sa.Column("reverted_count", sa.Integer(), nullable=False),
        sa.Column("bytes_written", sa.BigInteger(), nullable=False),
        sa.Column("bytes_reused", sa.BigInteger(), nullable=False),
        sa.Column("build_wall_ms", sa.Float(), nullable=False),
        sa.Column("logical_checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "anchor_kind IN ('anchor_delta', 'cold_start')",
            name="ck_dyn_mem_rev_anchor_kind",
        ),
        sa.CheckConstraint(
            "state IN ('staging', 'published', 'failed', 'superseded')",
            name="ck_dyn_mem_rev_state",
        ),
        sa.CheckConstraint("revision_seq >= 1", name="ck_dyn_mem_rev_seq"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["index_generation_id"], ["index_generations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["parent_revision_id"], ["dynamic_memory_revisions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["anchor_snapshot_id"], ["snapshots.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repository_id", "revision_seq", name="uq_dyn_mem_rev_repo_seq"),
        sa.UniqueConstraint(
            "repository_id",
            "index_generation_id",
            "anchor_key",
            "config_sha256",
            name="uq_dyn_mem_rev_repo_gen_anchor_cfg",
        ),
    )
    op.create_index(
        "ix_dyn_mem_rev_repo_snap_state",
        "dynamic_memory_revisions",
        ["repository_id", "snapshot_id", "state"],
    )

    op.create_table(
        "dynamic_memory_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("index_generation_id", sa.Uuid(), nullable=False),
        sa.Column("symbol_version_id", sa.String(length=40), nullable=False),
        sa.Column("lineage_id", sa.String(length=40), nullable=False),
        sa.Column("qualified_address", sa.Text(), nullable=False),
        sa.Column("symbol_name", sa.Text(), nullable=False),
        sa.Column("symbol_kind", sa.String(length=16), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("body_hash", sa.String(length=64), nullable=False),
        sa.Column("blob_sha256", sa.String(length=64), nullable=False),
        sa.Column("membership_reason", sa.String(length=40), nullable=False),
        sa.Column("change_provenance_json", sa.JSON(), nullable=False),
        sa.Column("doc_len", sa.Integer(), nullable=False),
        sa.Column("term_freqs_json", sa.JSON(), nullable=False),
        sa.Column("entry_payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("reused_from_revision_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "membership_reason IN ("
            "'added_since_anchor','modified_since_anchor',"
            "'moved_or_renamed_since_anchor','cold_start_eligible'"
            ")",
            name="ck_dyn_mem_entry_reason",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"], ["dynamic_memory_revisions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["index_generation_id"], ["index_generations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["symbol_version_id"], ["symbol_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["lineage_id"], ["symbol_lineages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["reused_from_revision_id"], ["dynamic_memory_revisions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", "symbol_version_id", name="uq_dyn_mem_entry_rev_sv"),
        sa.UniqueConstraint("revision_id", "qualified_address", name="uq_dyn_mem_entry_rev_addr"),
    )
    op.create_index(
        "ix_dyn_mem_entry_rev_lineage",
        "dynamic_memory_entries",
        ["revision_id", "lineage_id"],
    )

    op.create_table(
        "dynamic_memory_tombstones",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("old_lineage_id", sa.String(length=40), nullable=False),
        sa.Column("old_address", sa.Text(), nullable=False),
        sa.Column("tombstone_kind", sa.String(length=32), nullable=False),
        sa.Column("last_seen_commit_sha", sa.String(length=40), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "tombstone_kind IN ('deleted_since_anchor', 'superseded_by_rename')",
            name="ck_dyn_mem_tombstone_kind",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"], ["dynamic_memory_revisions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "revision_id", "old_lineage_id", "old_address", name="uq_dyn_mem_tomb_rev_lin_addr"
        ),
    )
    op.create_index("ix_dyn_mem_tomb_rev", "dynamic_memory_tombstones", ["revision_id"])


def downgrade() -> None:
    op.drop_table("dynamic_memory_tombstones")
    op.drop_table("dynamic_memory_entries")
    op.drop_table("dynamic_memory_revisions")
