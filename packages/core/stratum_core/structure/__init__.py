"""STRATUM Phase 03 structural indexing, lineage resolution, and incremental sync."""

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
from stratum_core.structure.lineage import (
    ChangeRecord,
    SymbolSnapshotRecord,
    resolve_lineage_and_diff,
)

__all__ = [
    "ChangeRecord",
    "StructuralFingerprint",
    "SymbolSnapshotRecord",
    "build_generation_manifest",
    "compute_structural_fingerprint",
    "make_initial_lineage_id",
    "make_symbol_version_id",
    "resolve_lineage_and_diff",
    "verify_hierarchy_invariants",
]
