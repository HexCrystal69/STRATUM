"""Deterministic Phase 02 ingestion pipeline: acquire -> resolve -> parse -> validate -> publish."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stratum_core.errors import ConflictError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.ingestion.git_reader import (
    acquire_bare_repo,
    list_tree_entries,
    read_blob_bytes,
    read_commit_info,
)
from stratum_core.ingestion.limits import DEFAULT_LIMITS, IngestionLimits
from stratum_core.ingestion.parsers.base import ParsedEdge, ParsedSymbol
from stratum_core.ingestion.parsers.python_parser import PythonStructuralParser
from stratum_core.ingestion.policy import (
    validate_commit_or_ref,
    validate_repo_relative_path,
    validate_repository_origin,
)
from stratum_core.memory.dynamic import build_dynamic_revision_in_db
from stratum_core.storage.models import (
    IndexGeneration,
    Repository,
    Snapshot,
    SnapshotFile,
    StructuralEdge,
    SymbolLineage,
    SymbolVersion,
)
from stratum_core.structure.hierarchy import (
    StructuralFingerprint,
    compute_structural_fingerprint,
    verify_hierarchy_invariants,
)
from stratum_core.structure.identifiers import (
    build_generation_manifest,
    make_initial_lineage_id,
    make_symbol_version_id,
)

ProgressFn = Callable[[int, str], None]

_ALLOWED_REGULAR_MODES = frozenset({"100644", "100755"})
_SYMLINK_MODE = "120000"
_GITLINK_MODE = "160000"

__all__ = [
    "ingest_repository_commit",
    "make_initial_lineage_id",
    "make_symbol_version_id",
]


@dataclass
class _FileRecord:
    file_path: str
    git_mode: str
    git_blob_oid: str | None
    raw_sha256: str | None
    byte_size: int
    encoding: str | None
    status: str
    reason_code: str | None
    symbol_count: int = 0
    symbols: list[ParsedSymbol] = field(default_factory=list)
    fingerprints: dict[str, StructuralFingerprint] = field(default_factory=dict)
    edges: list[ParsedEdge] = field(default_factory=list)


def _decode_git_path(raw_path: bytes) -> tuple[str | None, str | None]:
    try:
        decoded = raw_path.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None, "non_utf8_path"
    return decoded, None


def _safe_display_path(raw_path: bytes) -> str:
    import hashlib

    return hashlib.sha256(raw_path).hexdigest()[:16]


def ingest_repository_commit(
    db: Session,
    repository: Repository,
    *,
    job_id: uuid.UUID,
    requested_ref: str,
    artifacts: ArtifactStore,
    allow_local_fixture: bool = False,
    fixtures_dir: Path | None = None,
    require_exact_sha: bool = True,
    check_dns: bool = True,
    limits: IngestionLimits = DEFAULT_LIMITS,
    progress_cb: ProgressFn | None = None,
) -> dict[str, Any]:
    """Execute full hardened ingestion for a single immutable commit and publish atomically."""

    def _progress(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    _progress(5, "Validating origin and commit policy")
    origin_input = (
        repository.normalized_origin_url.removeprefix("fixture://")
        if repository.origin_kind == "local_fixture"
        else repository.normalized_origin_url
    )
    validated_origin = validate_repository_origin(
        repository.origin_kind,
        origin_input,
        allow_local_fixture=allow_local_fixture,
        check_dns=check_dns and repository.origin_kind == "https_allowlisted",
    )
    validated_ref = validate_commit_or_ref(requested_ref, require_exact_sha=require_exact_sha)

    # Idempotent short-circuit if an identical ready snapshot already exists
    if validated_ref.is_exact_sha:
        existing_ready = db.scalar(
            select(Snapshot).where(
                Snapshot.repository_id == repository.id,
                Snapshot.commit_sha == validated_ref.raw,
                Snapshot.state == "ready",
            )
        )
        if existing_ready is not None:
            repository.resolved_commit_sha = existing_ready.commit_sha
            repository.requested_ref = requested_ref
            repository.ingestion_status = "ready"
            repository.parse_summary_json = existing_ready.parse_summary_json
            repository.last_error_code = None
            repository.last_error_message_sanitized = None
            db.commit()
            _progress(100, "Snapshot already ready (idempotent).")
            return {
                "repository_id": str(repository.id),
                "snapshot_id": str(existing_ready.id),
                "commit_sha": existing_ready.commit_sha,
                "tree_sha": existing_ready.tree_sha,
                "idempotent_reuse": True,
                "parse_summary": existing_ready.parse_summary_json,
            }

    stage_dir = artifacts.create_job_staging(job_id)
    bare_dir = stage_dir / "bare.git"
    parser = PythonStructuralParser(limits=limits)

    try:
        _progress(15, "Acquiring immutable Git objects")
        fixture_path = (
            (fixtures_dir / origin_input).resolve()
            if (validated_origin.origin_kind == "local_fixture" and fixtures_dir is not None)
            else None
        )
        resolved_sha = acquire_bare_repo(
            bare_dir,
            validated_origin,
            validated_ref,
            local_fixture_path=fixture_path,
            limits=limits,
            pin_dns=check_dns,
        )

        # Check again after ref resolution in case a mutable ref resolved to a ready SHA
        existing_ready = db.scalar(
            select(Snapshot).where(
                Snapshot.repository_id == repository.id,
                Snapshot.commit_sha == resolved_sha,
                Snapshot.state == "ready",
            )
        )
        if existing_ready is not None:
            repository.resolved_commit_sha = existing_ready.commit_sha
            repository.requested_ref = requested_ref
            repository.ingestion_status = "ready"
            repository.parse_summary_json = existing_ready.parse_summary_json
            repository.last_error_code = None
            repository.last_error_message_sanitized = None
            db.commit()
            _progress(100, "Snapshot already ready (idempotent).")
            return {
                "repository_id": str(repository.id),
                "snapshot_id": str(existing_ready.id),
                "commit_sha": existing_ready.commit_sha,
                "tree_sha": existing_ready.tree_sha,
                "idempotent_reuse": True,
                "parse_summary": existing_ready.parse_summary_json,
            }

        _progress(35, "Reading commit metadata and tree entries")
        commit_info = read_commit_info(bare_dir, resolved_sha, limits=limits)
        entries = list_tree_entries(bare_dir, resolved_sha, limits=limits)

        file_records: list[_FileRecord] = []
        blob_sizes_by_sha: dict[str, int] = {}
        python_seen = 0
        total_bytes_read = 0

        _progress(50, f"Classifying and parsing {len(entries)} tree entries")
        for entry in entries:
            decoded_path, dec_err = _decode_git_path(entry.raw_path_bytes)
            if decoded_path is None:
                file_records.append(
                    _FileRecord(
                        file_path=f"<invalid:{_safe_display_path(entry.raw_path_bytes)}>",
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid if entry.obj_type == "blob" else None,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_path",
                        reason_code=dec_err,
                    )
                )
                continue

            ok_path, path_err = validate_repo_relative_path(
                decoded_path, max_chars=limits.max_path_chars
            )
            if not ok_path:
                file_records.append(
                    _FileRecord(
                        file_path=f"<rejected:{_safe_display_path(entry.raw_path_bytes)}>",
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid if entry.obj_type == "blob" else None,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_path",
                        reason_code=path_err,
                    )
                )
                continue

            if entry.mode == _SYMLINK_MODE:
                file_records.append(
                    _FileRecord(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_symlink",
                        reason_code="symlink_not_followed",
                    )
                )
                continue

            if entry.mode == _GITLINK_MODE or entry.obj_type != "blob":
                file_records.append(
                    _FileRecord(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=None,
                        raw_sha256=None,
                        byte_size=0,
                        encoding=None,
                        status="excluded_gitlink",
                        reason_code="submodule_gitlink_skipped",
                    )
                )
                continue

            if entry.mode not in _ALLOWED_REGULAR_MODES:
                file_records.append(
                    _FileRecord(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_unsupported",
                        reason_code="unsupported_git_mode",
                    )
                )
                continue

            if not decoded_path.endswith(".py"):
                # Still detect binary-ish/non-python deterministically without storing blobs
                file_records.append(
                    _FileRecord(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_unsupported",
                        reason_code="non_python_extension",
                    )
                )
                continue

            python_seen += 1
            if python_seen > limits.max_python_files:
                file_records.append(
                    _FileRecord(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_oversized",
                        reason_code="python_file_count_limit",
                    )
                )
                continue

            if entry.size is not None and entry.size > limits.max_file_bytes:
                file_records.append(
                    _FileRecord(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size,
                        encoding=None,
                        status="excluded_oversized",
                        reason_code="file_size_limit",
                    )
                )
                continue

            raw_bytes = read_blob_bytes(
                bare_dir,
                entry.oid,
                max_bytes=limits.max_file_bytes,
                timeout_seconds=min(30, limits.git_timeout_seconds),
            )
            total_bytes_read += len(raw_bytes)
            if total_bytes_read > limits.max_repo_bytes:
                raise ConflictError("REPO_BYTE_QUOTA", "Total parsed bytes exceeded repo quota.")

            blob_sha = artifacts.put_blob_bytes(job_id, raw_bytes)
            blob_sizes_by_sha[blob_sha] = len(raw_bytes)
            parsed = parser.parse_file(decoded_path, raw_bytes)

            # Bind exact blob_sha256 and compute structural fingerprint on each parsed symbol
            bound_symbols = [
                ParsedSymbol(
                    qualified_address=s.qualified_address,
                    symbol_name=s.symbol_name,
                    symbol_kind=s.symbol_kind,
                    parent_address=s.parent_address,
                    decorator_role=s.decorator_role,
                    is_async=s.is_async,
                    file_path=s.file_path,
                    start_line=s.start_line,
                    end_line=s.end_line,
                    start_byte=s.start_byte,
                    end_byte=s.end_byte,
                    declaration_includes_decorators=s.declaration_includes_decorators,
                    signature_text=s.signature_text,
                    body_hash=s.body_hash,
                    parse_status=s.parse_status,
                )
                for s in parsed.symbols
            ]
            fps = {
                s.qualified_address: compute_structural_fingerprint(
                    raw_bytes[s.start_byte : s.end_byte],
                    symbol_name=s.symbol_name,
                    symbol_kind=s.symbol_kind,
                )
                for s in bound_symbols
            }
            file_records.append(
                _FileRecord(
                    file_path=decoded_path,
                    git_mode=entry.mode,
                    git_blob_oid=entry.oid,
                    raw_sha256=blob_sha,
                    byte_size=len(raw_bytes),
                    encoding=parsed.encoding,
                    status=parsed.status,
                    reason_code=parsed.reason_code,
                    symbol_count=len(bound_symbols),
                    symbols=bound_symbols,
                    fingerprints=fps,
                    edges=parsed.edges,
                )
            )

        _progress(75, "Validating structural invariants")
        all_sym_entries: list[tuple[ParsedSymbol, StructuralFingerprint, str, int, str]] = []
        for rec in file_records:
            if rec.raw_sha256 is None:
                continue
            blen = blob_sizes_by_sha[rec.raw_sha256]
            for sym in rec.symbols:
                sv_id = make_symbol_version_id(repository.id, resolved_sha, sym.qualified_address)
                all_sym_entries.append(
                    (sym, rec.fingerprints[sym.qualified_address], sv_id, blen, rec.raw_sha256)
                )

        if len(all_sym_entries) > limits.max_symbols_per_snapshot:
            raise ConflictError("SYMBOL_LIMIT_EXCEEDED", "Snapshot exceeded symbol count limit.")

        verify_hierarchy_invariants(
            [(s, sv_id, blen) for s, _fp, sv_id, blen, _ in all_sym_entries]
        )

        # Compute explicit parse accounting with transparent denominators
        counts_by_status: dict[str, int] = {}
        for rec in file_records:
            counts_by_status[rec.status] = counts_by_status.get(rec.status, 0) + 1
        enumerated = len(file_records)
        eligible = sum(
            counts_by_status.get(k, 0)
            for k in (
                "parsed",
                "partial",
                "error",
                "excluded_binary",
                "excluded_lfs",
                "excluded_encoding",
                "excluded_oversized",
            )
        )
        parsed_ok = counts_by_status.get("parsed", 0)
        partial_cnt = counts_by_status.get("partial", 0)
        error_cnt = counts_by_status.get("error", 0)
        excluded_cnt = enumerated - (parsed_ok + partial_cnt + error_cnt)
        coverage_pct = round(((parsed_ok + partial_cnt) / eligible) * 100.0, 2) if eligible else 0.0

        summary: dict[str, Any] = {
            "enumerated_files": enumerated,
            "eligible_python_files": eligible,
            "parsed_files": parsed_ok,
            "partial_files": partial_cnt,
            "error_files": error_cnt,
            "excluded_files": excluded_cnt,
            "symbol_count": len(all_sym_entries),
            "parse_coverage_pct": coverage_pct,
            "counts_by_status": counts_by_status,
            "parser_name": parser.name,
            "parser_version": parser.version,
        }

        _progress(90, "Publishing immutable snapshot transactionally")
        # Remove any stale non-ready snapshot for same (repo, commit) from prior failed attempt
        stale = db.scalar(
            select(Snapshot).where(
                Snapshot.repository_id == repository.id,
                Snapshot.commit_sha == resolved_sha,
                Snapshot.state != "ready",
            )
        )
        if stale is not None:
            db.delete(stale)
            db.flush()

        is_initial_anchor = repository.anchor_snapshot_id is None
        now = datetime.now(UTC)

        snap = Snapshot(
            repository_id=repository.id,
            commit_sha=resolved_sha,
            tree_sha=commit_info.tree_sha,
            requested_ref=requested_ref,
            parent_shas=list(commit_info.parent_shas),
            first_parent_sha=commit_info.parent_shas[0] if commit_info.parent_shas else None,
            first_parent_index=0 if is_initial_anchor else None,
            is_on_first_parent_chain=is_initial_anchor,
            author_date=commit_info.author_date,
            commit_date=commit_info.commit_date,
            parser_name=parser.name,
            parser_version=parser.version,
            parser_config_sha256=parser.config_sha256(),
            parse_summary_json=summary,
            state="staging",
        )
        db.add(snap)
        db.flush()

        for rec in file_records:
            db.add(
                SnapshotFile(
                    repository_id=repository.id,
                    snapshot_id=snap.id,
                    file_path=rec.file_path,
                    git_mode=rec.git_mode,
                    git_blob_oid=rec.git_blob_oid,
                    raw_sha256=rec.raw_sha256,
                    byte_size=rec.byte_size,
                    encoding=rec.encoding,
                    status=rec.status,
                    reason_code=rec.reason_code,
                    symbol_count=rec.symbol_count,
                )
            )

        addr_to_sv_id: dict[str, str] = {}
        manifest_symbols: list[dict[str, Any]] = []
        for sym, fp, sv_id, _blen, blob_sha in all_sym_entries:
            addr_to_sv_id[sym.qualified_address] = sv_id
            ln_id = make_initial_lineage_id(repository.id, resolved_sha, sym.qualified_address)
            manifest_symbols.append(
                {
                    "qualified_address": sym.qualified_address,
                    "symbol_version_id": sv_id,
                    "lineage_id": ln_id,
                    "symbol_kind": sym.symbol_kind,
                    "file_path": sym.file_path,
                    "body_hash": sym.body_hash,
                }
            )
            db.add(
                SymbolLineage(
                    id=ln_id,
                    repository_id=repository.id,
                    first_seen_snapshot_id=snap.id,
                    initial_address=sym.qualified_address,
                    initial_kind=sym.symbol_kind,
                    origin_rule="initial_anchor" if is_initial_anchor else "unmatched_new",
                    lineage_status="active",
                )
            )
            db.flush()
            parent_sv_id = addr_to_sv_id.get(sym.parent_address) if sym.parent_address else None
            db.add(
                SymbolVersion(
                    id=sv_id,
                    repository_id=repository.id,
                    snapshot_id=snap.id,
                    lineage_id=ln_id,
                    parent_symbol_version_id=parent_sv_id,
                    qualified_address=sym.qualified_address,
                    symbol_name=sym.symbol_name,
                    symbol_kind=sym.symbol_kind,
                    decorator_role=sym.decorator_role,
                    is_async=sym.is_async,
                    file_path=sym.file_path,
                    start_line=sym.start_line,
                    end_line=sym.end_line,
                    start_byte=sym.start_byte,
                    end_byte=sym.end_byte,
                    declaration_includes_decorators=sym.declaration_includes_decorators,
                    blob_sha256=blob_sha,
                    body_hash=sym.body_hash,
                    normalized_ast_hash=fp.normalized_ast_hash,
                    normalized_ast_nodes=fp.normalized_ast_nodes,
                    normalized_tokens_json=list(fp.normalized_tokens),
                    docstring_stripped_hash=fp.docstring_stripped_hash,
                    signature_text=sym.signature_text,
                    parse_status=sym.parse_status,
                    is_active=True,
                )
            )
        db.flush()

        for rec in file_records:
            for edge in rec.edges:
                src_id = addr_to_sv_id.get(edge.source_address)
                if src_id is None:
                    continue
                tgt_id = addr_to_sv_id.get(edge.target_address) if edge.target_address else None
                db.add(
                    StructuralEdge(
                        repository_id=repository.id,
                        snapshot_id=snap.id,
                        source_symbol_version_id=src_id,
                        target_symbol_version_id=tgt_id,
                        target_external_name=edge.target_external_name,
                        edge_kind=edge.edge_kind,
                        resolved=edge.resolved,
                    )
                )

        # Build & persist deterministic generation manifest (Phase 05 trie input)
        manifest_payload, manifest_sha = build_generation_manifest(manifest_symbols)
        manifest_artifact_sha = artifacts.put_json_manifest(job_id, manifest_payload)

        # Supersede prior published generation (remains readable historically)
        prev_gen_id = repository.current_generation_id
        if prev_gen_id is not None:
            prev_gen = db.get(IndexGeneration, prev_gen_id)
            if prev_gen is not None and prev_gen.state == "published":
                prev_gen.state = "superseded"
                prev_gen.retired_at = now

        next_seq = int(
            db.scalar(
                select(func.coalesce(func.max(IndexGeneration.generation_seq), 0)).where(
                    IndexGeneration.repository_id == repository.id
                )
            )
            or 0
        ) + 1
        gen = IndexGeneration(
            repository_id=repository.id,
            snapshot_id=snap.id,
            parent_generation_id=prev_gen_id,
            generation_seq=next_seq,
            state="published",
            active_symbol_count=len(all_sym_entries),
            delta_symbol_count=len(all_sym_entries),
            reused_file_count=0,
            reparsed_file_count=parsed_ok + partial_cnt,
            reused_bytes=0,
            reparsed_bytes=total_bytes_read,
            manifest_sha256=manifest_sha,
            manifest_artifact_sha256=manifest_artifact_sha,
            intermediate_commits_skipped=0,
            sync_job_id=job_id,
            created_at=now,
            published_at=now,
        )
        db.add(gen)
        db.flush()

        # Atomic publication flip inside the single transaction
        snap.state = "ready"
        snap.published_at = now
        repository.current_generation_id = gen.id
        if is_initial_anchor:
            repository.anchor_snapshot_id = snap.id
        repository.requested_ref = requested_ref
        repository.resolved_commit_sha = resolved_sha
        repository.ingestion_status = "ready"
        repository.parse_summary_json = summary
        repository.last_error_code = None
        repository.last_error_message_sanitized = None

        anchor_snap_obj = (
            snap
            if is_initial_anchor
            else (
                db.get(Snapshot, repository.anchor_snapshot_id)
                if repository.anchor_snapshot_id is not None
                else None
            )
        )
        dyn_rev = build_dynamic_revision_in_db(
            db,
            repository_id=repository.id,
            snapshot=snap,
            generation=gen,
            anchor_snapshot=anchor_snap_obj,
            artifacts=artifacts,
            commit_now=False,
        )
        db.commit()

        _progress(100, "Snapshot published.")
        return {
            "repository_id": str(repository.id),
            "snapshot_id": str(snap.id),
            "generation_id": str(gen.id),
            "generation_seq": gen.generation_seq,
            "dynamic_memory_revision_id": str(dyn_rev.id),
            "dynamic_memory_revision_seq": dyn_rev.revision_seq,
            "dynamic_memory_member_count": dyn_rev.member_count,
            "commit_sha": resolved_sha,
            "tree_sha": commit_info.tree_sha,
            "manifest_sha256": manifest_sha,
            "idempotent_reuse": False,
            "parse_summary": summary,
        }
    finally:
        artifacts.cleanup_job_staging(job_id)
