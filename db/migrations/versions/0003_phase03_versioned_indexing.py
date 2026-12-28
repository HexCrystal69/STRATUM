"""Phase 03 versioned indexing: index_generations, changes, ancestry, structural fingerprints.

Revision ID: 0003_phase03_versioned_indexing
Revises: 0002_phase02_ingestion
Create Date: 2026-12-25
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0003_phase03_versioned_indexing"
down_revision: str | None = "0002_phase02_ingestion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _compute_manifest_sha256(rows: list[tuple[object, ...]]) -> str:
    """Compute canonical manifest SHA-256 matching stratum_core.structure.identifiers."""
    ordered = sorted(
        [
            {
                "qualified_address": str(r[0]),
                "symbol_version_id": str(r[1]),
                "lineage_id": str(r[2]),
                "symbol_kind": str(r[3]),
                "file_path": str(r[4]),
                "body_hash": str(r[5]),
            }
            for r in rows
        ],
        key=lambda item: item["qualified_address"],
    )
    payload = {
        "schema_version": "stratum_generation_manifest_v1",
        "active_symbol_count": len(ordered),
        "symbols": ordered,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def upgrade() -> None:
    # 1. Extend snapshots with first-parent ancestry & base pointer
    op.add_column("snapshots", sa.Column("first_parent_sha", sa.String(length=40), nullable=True))
    op.add_column("snapshots", sa.Column("first_parent_index", sa.Integer(), nullable=True))
    op.add_column(
        "snapshots",
        sa.Column(
            "is_on_first_parent_chain",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column("snapshots", sa.Column("base_snapshot_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_snapshots_base_snapshot",
        "snapshots",
        "snapshots",
        ["base_snapshot_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_snapshots_repo_fp_index",
        "snapshots",
        ["repository_id", "first_parent_index"],
    )

    # 2. Extend symbol_lineages with origin rule and status
    op.add_column("symbol_lineages", sa.Column("origin_rule", sa.String(length=64), nullable=True))
    op.add_column(
        "symbol_lineages",
        sa.Column(
            "lineage_status",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
    )
    op.create_check_constraint(
        "ck_symbol_lineages_status",
        "symbol_lineages",
        "lineage_status IN ('active', 'ambiguous_split')",
    )

    # 3. Extend symbol_versions with structural fingerprint columns
    op.add_column(
        "symbol_versions", sa.Column("normalized_ast_hash", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "symbol_versions", sa.Column("normalized_ast_nodes", sa.Integer(), nullable=True)
    )
    op.add_column("symbol_versions", sa.Column("normalized_tokens_json", sa.JSON(), nullable=True))
    op.add_column(
        "symbol_versions", sa.Column("docstring_stripped_hash", sa.String(length=64), nullable=True)
    )
    op.create_index(
        "ix_symbol_versions_lineage_snap",
        "symbol_versions",
        ["lineage_id", "snapshot_id"],
    )
    op.create_index(
        "ix_symbol_versions_norm_ast",
        "symbol_versions",
        ["snapshot_id", "normalized_ast_hash"],
    )

    # 4. Widen job_type check constraint to allow 'sync'
    op.drop_constraint("ck_jobs_job_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_job_type",
        "jobs",
        "job_type IN ('platform_diagnostic', 'ingest', 'sync')",
    )

    # 5. Create index_generations
    op.create_table(
        "index_generations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("parent_generation_id", sa.Uuid(), nullable=True),
        sa.Column("generation_seq", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("active_symbol_count", sa.Integer(), nullable=False),
        sa.Column("delta_symbol_count", sa.Integer(), nullable=False),
        sa.Column("reused_file_count", sa.Integer(), nullable=False),
        sa.Column("reparsed_file_count", sa.Integer(), nullable=False),
        sa.Column("reused_bytes", sa.BigInteger(), nullable=False),
        sa.Column("reparsed_bytes", sa.BigInteger(), nullable=False),
        sa.Column("manifest_sha256", sa.String(length=64), nullable=False),
        sa.Column("manifest_artifact_sha256", sa.String(length=64), nullable=True),
        sa.Column("trie_artifact_sha256", sa.String(length=64), nullable=True),
        sa.Column("tokenizer_sha256", sa.String(length=64), nullable=True),
        sa.Column("intermediate_commits_skipped", sa.Integer(), nullable=False),
        sa.Column("sync_job_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('staging', 'validating', 'published', 'failed', 'retired', 'superseded')",
            name="ck_index_generations_state",
        ),
        sa.CheckConstraint("generation_seq >= 1", name="ck_index_generations_seq"),
        sa.CheckConstraint(
            "active_symbol_count >= 0 AND delta_symbol_count >= 0",
            name="ck_index_generations_counts",
        ),
        sa.ForeignKeyConstraint(
            ["parent_generation_id"], ["index_generations.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sync_job_id"], ["jobs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repository_id", "generation_seq", name="uq_index_generations_repo_seq"),
    )
    op.create_index(
        "ix_index_generations_repo_snap_state",
        "index_generations",
        ["repository_id", "snapshot_id", "state"],
    )

    # 6. Create changes
    op.create_table(
        "changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("generation_id", sa.Uuid(), nullable=True),
        sa.Column("base_snapshot_id", sa.Uuid(), nullable=True),
        sa.Column("target_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("change_kind", sa.String(length=32), nullable=False),
        sa.Column("old_symbol_version_id", sa.String(length=40), nullable=True),
        sa.Column("new_symbol_version_id", sa.String(length=40), nullable=True),
        sa.Column("old_address", sa.Text(), nullable=True),
        sa.Column("new_address", sa.Text(), nullable=True),
        sa.Column("old_file_path", sa.Text(), nullable=True),
        sa.Column("new_file_path", sa.Text(), nullable=True),
        sa.Column("match_rule", sa.String(length=64), nullable=False),
        sa.Column("match_score", sa.Float(), nullable=True),
        sa.Column("is_ambiguous", sa.Boolean(), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "change_kind IN ("
            "'unchanged','added','modified','moved','renamed',"
            "'moved_and_renamed','renamed_or_moved_fuzzy','deleted',"
            "'ambiguous_match','indeterminate'"
            ")",
            name="ck_changes_kind",
        ),
        sa.CheckConstraint(
            "match_score IS NULL OR (match_score >= 0.0 AND match_score <= 1.0)",
            name="ck_changes_score_range",
        ),
        sa.ForeignKeyConstraint(["base_snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["generation_id"], ["index_generations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["new_symbol_version_id"], ["symbol_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["old_symbol_version_id"], ["symbol_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_changes_repo_base_target_kind",
        "changes",
        ["repository_id", "base_snapshot_id", "target_snapshot_id", "change_kind"],
    )
    op.create_index("ix_changes_generation", "changes", ["generation_id"])

    # 7. Extend repositories with current_generation_id and anchor_snapshot_id
    op.add_column("repositories", sa.Column("current_generation_id", sa.Uuid(), nullable=True))
    op.add_column("repositories", sa.Column("anchor_snapshot_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_repositories_current_generation",
        "repositories",
        "index_generations",
        ["current_generation_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_repositories_anchor_snapshot",
        "repositories",
        "snapshots",
        ["anchor_snapshot_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # 8. Deterministic backfill for existing Phase 02 ready snapshots.
    # Preserves ALL existing symbol_version IDs, lineage IDs, blobs, hashes, and addresses!
    conn = op.get_bind()
    now = datetime.now(UTC)
    repos = conn.execute(
        sa.text("SELECT id, resolved_commit_sha FROM repositories")
    ).fetchall()
    for repo_id, resolved_sha in repos:
        snaps = conn.execute(
            sa.text(
                "SELECT id, commit_sha, parent_shas, published_at, created_at "
                "FROM snapshots "
                "WHERE repository_id = :rid AND state = 'ready' "
                "ORDER BY published_at ASC NULLS LAST, created_at ASC"
            ),
            {"rid": repo_id},
        ).fetchall()
        if not snaps:
            continue
        anchor_snap = next((s for s in snaps if s[1] == resolved_sha), snaps[0])
        anchor_snap_id = anchor_snap[0]

        gen_seq = 0
        for snap in snaps:
            snap_id, _commit_sha, parent_shas, pub_at, created_at = snap
            first_parent = None
            if isinstance(parent_shas, list) and parent_shas:
                first_parent = str(parent_shas[0])[:40]
            is_anchor = snap_id == anchor_snap_id
            conn.execute(
                sa.text(
                    "UPDATE snapshots SET first_parent_sha = :fp, "
                    "first_parent_index = :fpi, is_on_first_parent_chain = :on_chain "
                    "WHERE id = :sid"
                ),
                {
                    "fp": first_parent,
                    "fpi": 0 if is_anchor else None,
                    "on_chain": is_anchor,
                    "sid": snap_id,
                },
            )
            gen_seq += 1
            sym_rows = conn.execute(
                sa.text(
                    "SELECT qualified_address, id, lineage_id, symbol_kind, file_path, body_hash "
                    "FROM symbol_versions "
                    "WHERE snapshot_id = :sid AND is_active = true"
                ),
                {"sid": snap_id},
            ).fetchall()
            manifest_sha = _compute_manifest_sha256(list(sym_rows))
            gen_id = uuid.uuid4()
            gen_state = "published" if is_anchor else "superseded"
            conn.execute(
                sa.text(
                    "INSERT INTO index_generations ("
                    "id, repository_id, snapshot_id, parent_generation_id, generation_seq, "
                    "state, active_symbol_count, delta_symbol_count, reused_file_count, "
                    "reparsed_file_count, reused_bytes, reparsed_bytes, manifest_sha256, "
                    "intermediate_commits_skipped, created_at, published_at"
                    ") VALUES ("
                    ":id, :rid, :sid, NULL, :seq, :state, :active_cnt, 0, 0, 0, 0, 0, "
                    ":msha, 0, :cat, :pat"
                    ")"
                ),
                {
                    "id": gen_id,
                    "rid": repo_id,
                    "sid": snap_id,
                    "seq": gen_seq,
                    "state": gen_state,
                    "active_cnt": len(sym_rows),
                    "msha": manifest_sha,
                    "cat": created_at or now,
                    "pat": pub_at or created_at or now,
                },
            )
            if is_anchor:
                conn.execute(
                    sa.text(
                        "UPDATE repositories SET current_generation_id = :gid, "
                        "anchor_snapshot_id = :sid WHERE id = :rid"
                    ),
                    {"gid": gen_id, "sid": snap_id, "rid": repo_id},
                )
        conn.execute(
            sa.text(
                "UPDATE symbol_lineages SET origin_rule = 'phase02_anchor_backfill' "
                "WHERE repository_id = :rid AND origin_rule IS NULL"
            ),
            {"rid": repo_id},
        )


def downgrade() -> None:
    op.drop_constraint("fk_repositories_anchor_snapshot", "repositories", type_="foreignkey")
    op.drop_constraint("fk_repositories_current_generation", "repositories", type_="foreignkey")
    op.drop_column("repositories", "anchor_snapshot_id")
    op.drop_column("repositories", "current_generation_id")
    op.drop_table("changes")
    op.drop_table("index_generations")
    op.drop_constraint("ck_jobs_job_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_job_type", "jobs", "job_type IN ('platform_diagnostic', 'ingest')"
    )
    op.drop_index("ix_symbol_versions_norm_ast", table_name="symbol_versions")
    op.drop_index("ix_symbol_versions_lineage_snap", table_name="symbol_versions")
    op.drop_column("symbol_versions", "docstring_stripped_hash")
    op.drop_column("symbol_versions", "normalized_tokens_json")
    op.drop_column("symbol_versions", "normalized_ast_nodes")
    op.drop_column("symbol_versions", "normalized_ast_hash")
    op.drop_constraint("ck_symbol_lineages_status", "symbol_lineages", type_="check")
    op.drop_column("symbol_lineages", "lineage_status")
    op.drop_column("symbol_lineages", "origin_rule")
    op.drop_index("ix_snapshots_repo_fp_index", table_name="snapshots")
    op.drop_constraint("fk_snapshots_base_snapshot", "snapshots", type_="foreignkey")
    op.drop_column("snapshots", "base_snapshot_id")
    op.drop_column("snapshots", "is_on_first_parent_chain")
    op.drop_column("snapshots", "first_parent_index")
    op.drop_column("snapshots", "first_parent_sha")
