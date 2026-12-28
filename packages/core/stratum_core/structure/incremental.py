"""Incremental repository synchronization, ancestry verification, and CAS publication."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stratum_core.errors import ConflictError, StratumError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.ingestion.git_reader import (
    acquire_bare_repo,
    list_tree_entries,
    read_blob_bytes,
    read_commit_info,
    verify_first_parent_ancestry,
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
    StructuralChange,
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
    make_symbol_version_id,
)
from stratum_core.structure.lineage import (
    SymbolSnapshotRecord,
    resolve_lineage_and_diff,
)

ProgressFn = Callable[[int, str], None]
FaultInjectorFn = Callable[[str], None]

_ALLOWED_REGULAR_MODES = frozenset({"100644", "100755"})
_SYMLINK_MODE = "120000"
_GITLINK_MODE = "160000"


@dataclass
class _StagedFile:
    file_path: str
    git_mode: str
    git_blob_oid: str | None
    raw_sha256: str | None
    byte_size: int
    encoding: str | None
    status: str
    reason_code: str | None
    symbol_count: int
    symbols: list[tuple[ParsedSymbol, StructuralFingerprint]]
    edges: list[ParsedEdge]
    reused: bool = False


def _decode_git_path(raw_path: bytes) -> tuple[str | None, str | None]:
    try:
        return raw_path.decode("utf-8", errors="strict"), None
    except UnicodeDecodeError:
        return None, "non_utf8_path"


def _safe_display_path(raw_path: bytes) -> str:
    import hashlib

    return hashlib.sha256(raw_path).hexdigest()[:16]


def _load_base_records(
    db: Session,
    base_snapshot: Snapshot,
) -> tuple[
    dict[str, SnapshotFile],
    dict[str, list[SymbolVersion]],
    dict[str, list[StructuralEdge]],
    list[SymbolSnapshotRecord],
    dict[str, str],
]:
    files = list(
        db.scalars(
            select(SnapshotFile).where(SnapshotFile.snapshot_id == base_snapshot.id)
        ).all()
    )
    files_by_path = {f.file_path: f for f in files}
    file_statuses = {f.file_path: f.status for f in files}

    syms = list(
        db.scalars(
            select(SymbolVersion)
            .where(
                SymbolVersion.snapshot_id == base_snapshot.id,
                SymbolVersion.is_active.is_(True),
            )
            .order_by(SymbolVersion.file_path.asc(), SymbolVersion.start_byte.asc())
        ).all()
    )
    sv_by_id = {s.id: s for s in syms}
    syms_by_path: dict[str, list[SymbolVersion]] = {}
    base_records: list[SymbolSnapshotRecord] = []
    for s in syms:
        syms_by_path.setdefault(s.file_path, []).append(s)
        toks = tuple(s.normalized_tokens_json or ())
        base_records.append(
            SymbolSnapshotRecord(
                symbol_version_id=s.id,
                lineage_id=s.lineage_id,
                qualified_address=s.qualified_address,
                symbol_name=s.symbol_name,
                symbol_kind=s.symbol_kind,
                file_path=s.file_path,
                decorator_role=s.decorator_role,
                start_line=s.start_line,
                end_line=s.end_line,
                start_byte=s.start_byte,
                end_byte=s.end_byte,
                blob_sha256=s.blob_sha256,
                body_hash=s.body_hash,
                normalized_ast_hash=s.normalized_ast_hash,
                normalized_ast_nodes=int(s.normalized_ast_nodes or 0),
                normalized_tokens=toks,
                docstring_stripped_hash=s.docstring_stripped_hash,
                parse_status=s.parse_status,
            )
        )

    edges = list(
        db.scalars(
            select(StructuralEdge).where(StructuralEdge.snapshot_id == base_snapshot.id)
        ).all()
    )
    edges_by_path: dict[str, list[StructuralEdge]] = {}
    for e in edges:
        src = sv_by_id.get(e.source_symbol_version_id)
        if src is not None:
            edges_by_path.setdefault(src.file_path, []).append(e)

    return files_by_path, syms_by_path, edges_by_path, base_records, file_statuses


def sync_repository_commit(
    db: Session,
    repository: Repository,
    *,
    job_id: uuid.UUID,
    requested_ref: str,
    artifacts: ArtifactStore,
    expected_base_sha: str | None = None,
    allow_local_fixture: bool = False,
    fixtures_dir: Path | None = None,
    require_exact_sha: bool = True,
    check_dns: bool = True,
    max_fetch_depth: int = 128,
    limits: IngestionLimits = DEFAULT_LIMITS,
    progress_cb: ProgressFn | None = None,
    fault_injector: FaultInjectorFn | None = None,
) -> dict[str, Any]:
    """Incrementally synchronize a repository along its selected first-parent chain.

    Guarantees:
    - Proves first-parent ancestry via Git objects (never timestamps).
    - Reuses verified unchanged blobs & parsed CST metadata when parser config matches.
    - Publishes atomically under repository row lock with compare-and-set base check.
    - Leaves the previously published generation and historical snapshots intact on any failure.
    """

    def _progress(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    def _fault(stage: str) -> None:
        if fault_injector is not None:
            fault_injector(stage)

    _progress(5, "Validating sync origin, target commit, and base generation")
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

    if repository.current_generation_id is None:
        raise ConflictError(
            "BASE_SNAPSHOT_MISSING",
            "Repository has no published base generation; register/ingest an anchor commit first.",
        )
    base_gen = db.get(IndexGeneration, repository.current_generation_id)
    if base_gen is None or base_gen.state != "published":
        raise ConflictError(
            "BASE_GENERATION_INVALID",
            "Current repository generation is not in published state.",
        )
    base_snap = db.get(Snapshot, base_gen.snapshot_id)
    if base_snap is None or base_snap.state != "ready":
        raise ConflictError("BASE_SNAPSHOT_MISSING", "Base snapshot is not ready.")

    if expected_base_sha is not None and expected_base_sha.lower() != base_snap.commit_sha:
        raise ConflictError(
            "STALE_BASE_CONFLICT",
            "Repository head advanced past expected base commit before sync started.",
        )

    # Idempotent no-op when target already equals current published snapshot
    if validated_ref.is_exact_sha and validated_ref.raw == base_snap.commit_sha:
        _progress(100, "Target commit matches current published generation (idempotent no-op).")
        return {
            "repository_id": str(repository.id),
            "snapshot_id": str(base_snap.id),
            "generation_id": str(base_gen.id),
            "generation_seq": base_gen.generation_seq,
            "commit_sha": base_snap.commit_sha,
            "base_commit_sha": base_snap.commit_sha,
            "idempotent_noop": True,
            "reused_file_count": 0,
            "reparsed_file_count": 0,
            "manifest_sha256": base_gen.manifest_sha256,
            "intermediate_commits_skipped": 0,
            "change_counts": {},
            "parse_summary": base_snap.parse_summary_json,
        }

    base_gen_id = base_gen.id
    base_snap_id = base_snap.id
    base_commit_sha = base_snap.commit_sha
    base_fp_index = base_snap.first_parent_index or 0
    base_parser_version = base_snap.parser_version
    base_parser_cfg = base_snap.parser_config_sha256

    stage_dir = artifacts.create_job_staging(job_id)
    bare_dir = stage_dir / "bare.git"
    parser = PythonStructuralParser(limits=limits)
    can_reuse_parser = (
        base_parser_version == parser.version and base_parser_cfg == parser.config_sha256()
    )

    try:
        _fault("before_staging")
        _progress(15, "Acquiring target commit and bounded first-parent history")
        fixture_path = (
            (fixtures_dir / origin_input).resolve()
            if (validated_origin.origin_kind == "local_fixture" and fixtures_dir is not None)
            else None
        )
        target_sha = acquire_bare_repo(
            bare_dir,
            validated_origin,
            validated_ref,
            local_fixture_path=fixture_path,
            limits=limits,
            fetch_depth=max_fetch_depth,
            pin_dns=check_dns,
        )

        # Idempotent no-op after mutable ref resolution
        if target_sha == base_commit_sha:
            _progress(100, "Resolved target matches current generation (idempotent no-op).")
            return {
                "repository_id": str(repository.id),
                "snapshot_id": str(base_snap_id),
                "generation_id": str(base_gen_id),
                "generation_seq": base_gen.generation_seq,
                "commit_sha": base_commit_sha,
                "base_commit_sha": base_commit_sha,
                "idempotent_noop": True,
                "reused_file_count": 0,
                "reparsed_file_count": 0,
                "manifest_sha256": base_gen.manifest_sha256,
                "intermediate_commits_skipped": 0,
                "change_counts": {},
                "parse_summary": base_snap.parse_summary_json,
            }

        # Check if a ready snapshot already exists for target_sha (e.g., crash after publish)
        existing_target = db.scalar(
            select(Snapshot).where(
                Snapshot.repository_id == repository.id,
                Snapshot.commit_sha == target_sha,
                Snapshot.state == "ready",
            )
        )
        if existing_target is not None:
            existing_gen = db.scalar(
                select(IndexGeneration).where(
                    IndexGeneration.repository_id == repository.id,
                    IndexGeneration.snapshot_id == existing_target.id,
                    IndexGeneration.state.in_(("published", "superseded")),
                )
            )
            if existing_gen is not None and existing_gen.state == "published":
                return {
                    "repository_id": str(repository.id),
                    "snapshot_id": str(existing_target.id),
                    "generation_id": str(existing_gen.id),
                    "generation_seq": existing_gen.generation_seq,
                    "commit_sha": existing_target.commit_sha,
                    "base_commit_sha": base_commit_sha,
                    "idempotent_noop": True,
                    "reused_file_count": existing_gen.reused_file_count,
                    "reparsed_file_count": existing_gen.reparsed_file_count,
                    "manifest_sha256": existing_gen.manifest_sha256,
                    "intermediate_commits_skipped": existing_gen.intermediate_commits_skipped,
                    "change_counts": {},
                    "parse_summary": existing_target.parse_summary_json,
                }
            raise ConflictError(
                "TARGET_ALREADY_INGESTED",
                "Target commit already exists as a ready historical snapshot; "
                "cannot re-sync onto an older or side-branch commit.",
            )

        _progress(28, "Verifying first-parent Git ancestry")
        ancestry = verify_first_parent_ancestry(
            bare_dir,
            base_commit_sha,
            target_sha,
            max_depth=max_fetch_depth,
            limits=limits,
        )
        if not ancestry.is_descendant:
            if ancestry.is_shallow_truncated:
                raise ConflictError(
                    "SHALLOW_ANCESTRY_UNPROVEN",
                    "Cannot prove first-parent ancestry within bounded shallow fetch depth.",
                )
            raise ConflictError(
                "ANCESTRY_NOT_PROVEN",
                "Target commit is not a descendant on the selected first-parent chain.",
            )

        commit_info = read_commit_info(bare_dir, target_sha, limits=limits)
        entries = list_tree_entries(bare_dir, target_sha, limits=limits)
        (
            base_files_by_path,
            base_syms_by_path,
            base_edges_by_path,
            base_records,
            base_file_statuses,
        ) = _load_base_records(db, base_snap)

        staged_files: list[_StagedFile] = []
        blob_sizes_by_sha: dict[str, int] = {}
        reused_files = 0
        reparsed_files = 0
        reused_bytes = 0
        reparsed_bytes = 0
        python_seen = 0
        total_bytes_read = 0

        _progress(45, f"Incrementally staging {len(entries)} tree entries")
        for entry in entries:
            decoded_path, dec_err = _decode_git_path(entry.raw_path_bytes)
            if decoded_path is None:
                staged_files.append(
                    _StagedFile(
                        file_path=f"<invalid:{_safe_display_path(entry.raw_path_bytes)}>",
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid if entry.obj_type == "blob" else None,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_path",
                        reason_code=dec_err,
                        symbol_count=0,
                        symbols=[],
                        edges=[],
                    )
                )
                continue

            ok_path, path_err = validate_repo_relative_path(
                decoded_path, max_chars=limits.max_path_chars
            )
            if not ok_path:
                staged_files.append(
                    _StagedFile(
                        file_path=f"<rejected:{_safe_display_path(entry.raw_path_bytes)}>",
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid if entry.obj_type == "blob" else None,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_path",
                        reason_code=path_err,
                        symbol_count=0,
                        symbols=[],
                        edges=[],
                    )
                )
                continue

            if entry.mode == _SYMLINK_MODE:
                staged_files.append(
                    _StagedFile(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_symlink",
                        reason_code="symlink_not_followed",
                        symbol_count=0,
                        symbols=[],
                        edges=[],
                    )
                )
                continue

            if entry.mode == _GITLINK_MODE or entry.obj_type != "blob":
                staged_files.append(
                    _StagedFile(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=None,
                        raw_sha256=None,
                        byte_size=0,
                        encoding=None,
                        status="excluded_gitlink",
                        reason_code="submodule_gitlink_skipped",
                        symbol_count=0,
                        symbols=[],
                        edges=[],
                    )
                )
                continue

            if entry.mode not in _ALLOWED_REGULAR_MODES or not decoded_path.endswith(".py"):
                staged_files.append(
                    _StagedFile(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_unsupported",
                        reason_code=(
                            "non_python_extension"
                            if entry.mode in _ALLOWED_REGULAR_MODES
                            else "unsupported_git_mode"
                        ),
                        symbol_count=0,
                        symbols=[],
                        edges=[],
                    )
                )
                continue

            python_seen += 1
            if python_seen > limits.max_python_files:
                staged_files.append(
                    _StagedFile(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size or 0,
                        encoding=None,
                        status="excluded_oversized",
                        reason_code="python_file_count_limit",
                        symbol_count=0,
                        symbols=[],
                        edges=[],
                    )
                )
                continue

            if entry.size is not None and entry.size > limits.max_file_bytes:
                staged_files.append(
                    _StagedFile(
                        file_path=decoded_path,
                        git_mode=entry.mode,
                        git_blob_oid=entry.oid,
                        raw_sha256=None,
                        byte_size=entry.size,
                        encoding=None,
                        status="excluded_oversized",
                        reason_code="file_size_limit",
                        symbol_count=0,
                        symbols=[],
                        edges=[],
                    )
                )
                continue

            # Real incremental reuse when blob OID, path, status, and parser config match
            base_f = base_files_by_path.get(decoded_path)
            if (
                can_reuse_parser
                and base_f is not None
                and base_f.git_blob_oid == entry.oid
                and base_f.raw_sha256 is not None
                and base_f.status == "parsed"
            ):
                base_file_syms = base_syms_by_path.get(decoded_path, [])
                if all(s.normalized_ast_hash is not None for s in base_file_syms):
                    sv_id_to_addr = {s.id: s.qualified_address for s in base_file_syms}
                    reused_sym_pairs: list[tuple[ParsedSymbol, StructuralFingerprint]] = []
                    for bs in base_file_syms:
                        parent_addr = (
                            sv_id_to_addr.get(bs.parent_symbol_version_id)
                            if bs.parent_symbol_version_id
                            else None
                        )
                        ps = ParsedSymbol(
                            qualified_address=bs.qualified_address,
                            symbol_name=bs.symbol_name,
                            symbol_kind=bs.symbol_kind,
                            parent_address=parent_addr,
                            decorator_role=bs.decorator_role,
                            is_async=bs.is_async,
                            file_path=bs.file_path,
                            start_line=bs.start_line,
                            end_line=bs.end_line,
                            start_byte=bs.start_byte,
                            end_byte=bs.end_byte,
                            declaration_includes_decorators=bs.declaration_includes_decorators,
                            signature_text=bs.signature_text,
                            body_hash=bs.body_hash,
                            parse_status=bs.parse_status,
                        )
                        fp = StructuralFingerprint(
                            normalized_ast_hash=bs.normalized_ast_hash or "",
                            normalized_ast_nodes=int(bs.normalized_ast_nodes or 0),
                            normalized_tokens=tuple(bs.normalized_tokens_json or ()),
                            docstring_stripped_hash=bs.docstring_stripped_hash or bs.body_hash,
                        )
                        reused_sym_pairs.append((ps, fp))
                    reused_edges: list[ParsedEdge] = []
                    for be in base_edges_by_path.get(decoded_path, []):
                        src_addr = sv_id_to_addr.get(be.source_symbol_version_id)
                        if src_addr is None:
                            continue
                        tgt_addr = (
                            sv_id_to_addr.get(be.target_symbol_version_id)
                            if be.target_symbol_version_id
                            else None
                        )
                        reused_edges.append(
                            ParsedEdge(
                                source_address=src_addr,
                                target_address=tgt_addr,
                                target_external_name=be.target_external_name,
                                edge_kind=be.edge_kind,
                                resolved=be.resolved,
                            )
                        )
                    blob_sizes_by_sha[base_f.raw_sha256] = base_f.byte_size
                    reused_files += 1
                    reused_bytes += base_f.byte_size
                    staged_files.append(
                        _StagedFile(
                            file_path=decoded_path,
                            git_mode=entry.mode,
                            git_blob_oid=entry.oid,
                            raw_sha256=base_f.raw_sha256,
                            byte_size=base_f.byte_size,
                            encoding=base_f.encoding,
                            status=base_f.status,
                            reason_code=base_f.reason_code,
                            symbol_count=len(reused_sym_pairs),
                            symbols=reused_sym_pairs,
                            edges=reused_edges,
                            reused=True,
                        )
                    )
                    continue

            # Changed or new file: read blob, verify SHA-1/SHA-256, parse, and fingerprint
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
            sym_pairs = [
                (
                    s,
                    compute_structural_fingerprint(
                        raw_bytes[s.start_byte : s.end_byte],
                        symbol_name=s.symbol_name,
                        symbol_kind=s.symbol_kind,
                    ),
                )
                for s in parsed.symbols
            ]
            reparsed_files += 1
            reparsed_bytes += len(raw_bytes)
            staged_files.append(
                _StagedFile(
                    file_path=decoded_path,
                    git_mode=entry.mode,
                    git_blob_oid=entry.oid,
                    raw_sha256=blob_sha,
                    byte_size=len(raw_bytes),
                    encoding=parsed.encoding,
                    status=parsed.status,
                    reason_code=parsed.reason_code,
                    symbol_count=len(sym_pairs),
                    symbols=sym_pairs,
                    edges=parsed.edges,
                    reused=False,
                )
            )

        _fault("after_staging")
        _progress(68, "Validating hierarchy invariants and resolving conservative lineages")

        all_sym_entries: list[tuple[ParsedSymbol, StructuralFingerprint, str, int, str]] = []
        new_records: list[SymbolSnapshotRecord] = []
        new_file_statuses: dict[str, str] = {}
        for rec in staged_files:
            new_file_statuses[rec.file_path] = rec.status
            if rec.raw_sha256 is None:
                continue
            blen = blob_sizes_by_sha[rec.raw_sha256]
            for sym, fp in rec.symbols:
                sv_id = make_symbol_version_id(repository.id, target_sha, sym.qualified_address)
                all_sym_entries.append((sym, fp, sv_id, blen, rec.raw_sha256))
                new_records.append(
                    SymbolSnapshotRecord(
                        symbol_version_id=sv_id,
                        lineage_id="",
                        qualified_address=sym.qualified_address,
                        symbol_name=sym.symbol_name,
                        symbol_kind=sym.symbol_kind,
                        file_path=sym.file_path,
                        decorator_role=sym.decorator_role,
                        start_line=sym.start_line,
                        end_line=sym.end_line,
                        start_byte=sym.start_byte,
                        end_byte=sym.end_byte,
                        blob_sha256=rec.raw_sha256,
                        body_hash=sym.body_hash,
                        normalized_ast_hash=fp.normalized_ast_hash,
                        normalized_ast_nodes=fp.normalized_ast_nodes,
                        normalized_tokens=fp.normalized_tokens,
                        docstring_stripped_hash=fp.docstring_stripped_hash,
                        parse_status=sym.parse_status,
                    )
                )

        if len(all_sym_entries) > limits.max_symbols_per_snapshot:
            raise ConflictError("SYMBOL_LIMIT_EXCEEDED", "Snapshot exceeded symbol count limit.")

        verify_hierarchy_invariants(
            [(sym, sv_id, blen) for sym, _fp, sv_id, blen, _bsha in all_sym_entries]
        )

        resolution = resolve_lineage_and_diff(
            base_records,
            new_records,
            repository_id=repository.id,
            target_commit_sha=target_sha,
            old_file_statuses=base_file_statuses,
            new_file_statuses=new_file_statuses,
        )

        # Build deterministic generation manifest artifact (trie input for Phase 05)
        manifest_symbols = [
            {
                "qualified_address": sym.qualified_address,
                "symbol_version_id": sv_id,
                "lineage_id": resolution.assigned_lineages[sv_id],
                "symbol_kind": sym.symbol_kind,
                "file_path": sym.file_path,
                "body_hash": sym.body_hash,
            }
            for sym, _fp, sv_id, _blen, _bsha in all_sym_entries
        ]
        manifest_payload, manifest_sha = build_generation_manifest(manifest_symbols)
        manifest_artifact_sha = artifacts.put_json_manifest(job_id, manifest_payload)

        # Compute parse summary
        counts_by_status: dict[str, int] = {}
        for rec in staged_files:
            counts_by_status[rec.status] = counts_by_status.get(rec.status, 0) + 1
        enumerated = len(staged_files)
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

        delta_count = sum(
            cnt for kind, cnt in resolution.counts_by_kind.items() if kind != "unchanged"
        )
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

        _progress(86, "Publishing new snapshot and index generation atomically (CAS)")
        _fault("before_publish")

        # Short atomic compare-and-set publish transaction under repository row lock
        locked_repo = db.scalar(
            select(Repository).where(Repository.id == repository.id).with_for_update()
        )
        if locked_repo is None or locked_repo.deleted_at is not None:
            raise ConflictError("REPOSITORY_NOT_FOUND", "Repository no longer exists.")
        if locked_repo.current_generation_id != base_gen_id:
            raise ConflictError(
                "STALE_BASE_CONFLICT",
                "Repository head changed concurrently; retry sync against current generation.",
            )

        stale = db.scalar(
            select(Snapshot).where(
                Snapshot.repository_id == locked_repo.id,
                Snapshot.commit_sha == target_sha,
                Snapshot.state != "ready",
            )
        )
        if stale is not None:
            db.delete(stale)
            db.flush()

        next_seq = int(
            db.scalar(
                select(func.coalesce(func.max(IndexGeneration.generation_seq), 0)).where(
                    IndexGeneration.repository_id == locked_repo.id
                )
            )
            or 0
        ) + 1
        now = datetime.now(UTC)

        snap = Snapshot(
            repository_id=locked_repo.id,
            commit_sha=target_sha,
            tree_sha=commit_info.tree_sha,
            requested_ref=requested_ref,
            parent_shas=list(commit_info.parent_shas),
            first_parent_sha=commit_info.parent_shas[0] if commit_info.parent_shas else None,
            first_parent_index=base_fp_index + (ancestry.distance or 1),
            is_on_first_parent_chain=True,
            base_snapshot_id=base_snap_id,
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

        for rec in staged_files:
            db.add(
                SnapshotFile(
                    repository_id=locked_repo.id,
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

        # Insert only brand-new lineage anchors
        existing_ln_ids = set(
            db.scalars(
                select(SymbolLineage.id).where(
                    SymbolLineage.repository_id == locked_repo.id,
                    SymbolLineage.id.in_(list(resolution.assigned_lineages.values())),
                )
            ).all()
        )
        created_ln_ids: set[str] = set()
        for sym, _fp, sv_id, _blen, _bsha in all_sym_entries:
            ln_id = resolution.assigned_lineages[sv_id]
            if ln_id in existing_ln_ids or ln_id in created_ln_ids:
                continue
            origin_rule, ln_status = resolution.lineage_origins.get(
                ln_id, ("unmatched_new", "active")
            )
            db.add(
                SymbolLineage(
                    id=ln_id,
                    repository_id=locked_repo.id,
                    first_seen_snapshot_id=snap.id,
                    initial_address=sym.qualified_address,
                    initial_kind=sym.symbol_kind,
                    origin_rule=origin_rule,
                    lineage_status=ln_status,
                )
            )
            created_ln_ids.add(ln_id)
        db.flush()

        addr_to_sv_id: dict[str, str] = {}
        for sym, fp, sv_id, _blen, blob_sha in all_sym_entries:
            addr_to_sv_id[sym.qualified_address] = sv_id
            parent_sv_id = addr_to_sv_id.get(sym.parent_address) if sym.parent_address else None
            db.add(
                SymbolVersion(
                    id=sv_id,
                    repository_id=locked_repo.id,
                    snapshot_id=snap.id,
                    lineage_id=resolution.assigned_lineages[sv_id],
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

        for rec in staged_files:
            for edge in rec.edges:
                src_id = addr_to_sv_id.get(edge.source_address)
                if src_id is None:
                    continue
                tgt_id = addr_to_sv_id.get(edge.target_address) if edge.target_address else None
                db.add(
                    StructuralEdge(
                        repository_id=locked_repo.id,
                        snapshot_id=snap.id,
                        source_symbol_version_id=src_id,
                        target_symbol_version_id=tgt_id,
                        target_external_name=edge.target_external_name,
                        edge_kind=edge.edge_kind,
                        resolved=edge.resolved,
                    )
                )

        gen = IndexGeneration(
            repository_id=locked_repo.id,
            snapshot_id=snap.id,
            parent_generation_id=base_gen_id,
            generation_seq=next_seq,
            state="published",
            active_symbol_count=len(all_sym_entries),
            delta_symbol_count=delta_count,
            reused_file_count=reused_files,
            reparsed_file_count=reparsed_files,
            reused_bytes=reused_bytes,
            reparsed_bytes=reparsed_bytes,
            manifest_sha256=manifest_sha,
            manifest_artifact_sha256=manifest_artifact_sha,
            intermediate_commits_skipped=ancestry.intermediate_commits_skipped,
            sync_job_id=job_id,
            created_at=now,
            published_at=now,
        )
        db.add(gen)
        db.flush()

        for ch in resolution.changes:
            db.add(
                StructuralChange(
                    repository_id=locked_repo.id,
                    generation_id=gen.id,
                    base_snapshot_id=base_snap_id,
                    target_snapshot_id=snap.id,
                    change_kind=ch.change_kind,
                    old_symbol_version_id=(
                        ch.old_symbol.symbol_version_id if ch.old_symbol else None
                    ),
                    new_symbol_version_id=(
                        ch.new_symbol.symbol_version_id if ch.new_symbol else None
                    ),
                    old_address=ch.old_symbol.qualified_address if ch.old_symbol else None,
                    new_address=ch.new_symbol.qualified_address if ch.new_symbol else None,
                    old_file_path=ch.old_symbol.file_path if ch.old_symbol else None,
                    new_file_path=ch.new_symbol.file_path if ch.new_symbol else None,
                    match_rule=ch.match_rule,
                    match_score=ch.match_score,
                    is_ambiguous=ch.is_ambiguous,
                    evidence_json=ch.evidence,
                )
            )

        # Flip base generation to superseded (remains readable historically) & advance repo pointer
        locked_base_gen = db.get(IndexGeneration, base_gen_id)
        if locked_base_gen is not None:
            locked_base_gen.state = "superseded"
            locked_base_gen.retired_at = now

        snap.state = "ready"
        snap.published_at = now
        locked_repo.current_generation_id = gen.id
        locked_repo.requested_ref = requested_ref
        locked_repo.resolved_commit_sha = target_sha
        locked_repo.ingestion_status = "ready"
        locked_repo.parse_summary_json = summary
        locked_repo.last_error_code = None
        locked_repo.last_error_message_sanitized = None

        anchor_snap_obj = (
            db.get(Snapshot, locked_repo.anchor_snapshot_id)
            if locked_repo.anchor_snapshot_id is not None
            else base_snap
        )
        dyn_rev = build_dynamic_revision_in_db(
            db,
            repository_id=locked_repo.id,
            snapshot=snap,
            generation=gen,
            anchor_snapshot=anchor_snap_obj,
            artifacts=artifacts,
            commit_now=False,
        )
        db.commit()

        _fault("after_publish")
        _progress(100, "Sync generation and dynamic memory revision published atomically.")
        return {
            "repository_id": str(locked_repo.id),
            "snapshot_id": str(snap.id),
            "generation_id": str(gen.id),
            "generation_seq": gen.generation_seq,
            "dynamic_memory_revision_id": str(dyn_rev.id),
            "dynamic_memory_revision_seq": dyn_rev.revision_seq,
            "dynamic_memory_member_count": dyn_rev.member_count,
            "dynamic_memory_reused_entries": dyn_rev.reused_entry_count,
            "dynamic_memory_computed_entries": dyn_rev.computed_entry_count,
            "dynamic_memory_tombstone_count": dyn_rev.tombstone_count,
            "dynamic_memory_checksum": dyn_rev.logical_checksum_sha256,
            "commit_sha": target_sha,
            "base_commit_sha": base_commit_sha,
            "idempotent_noop": False,
            "reused_file_count": reused_files,
            "reparsed_file_count": reparsed_files,
            "reused_bytes": reused_bytes,
            "reparsed_bytes": reparsed_bytes,
            "manifest_sha256": manifest_sha,
            "intermediate_commits_skipped": ancestry.intermediate_commits_skipped,
            "change_counts": resolution.counts_by_kind,
            "parse_summary": summary,
        }
    except StratumError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        artifacts.cleanup_job_staging(job_id)
