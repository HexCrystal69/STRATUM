"""Phase 06 version-scoped dynamic memory & fixed routing prototype."""

from stratum_core.memory.dynamic import (
    DYNAMIC_ALGO_VERSION,
    DYNAMIC_CONFIG,
    ActiveSymbolInput,
    AnchorSymbolState,
    DynamicMembershipPlan,
    DynamicMemberSpec,
    DynamicTombstoneSpec,
    build_dynamic_revision_in_db,
    compute_dynamic_config_sha256,
    compute_dynamic_membership,
    compute_entry_features,
    compute_logical_checksum,
    rrf_fuse_stair_and_dynamic,
    search_dynamic_entries,
    search_dynamic_memory,
    verify_rebuild_equivalence,
)

__all__ = [
    "DYNAMIC_ALGO_VERSION",
    "DYNAMIC_CONFIG",
    "ActiveSymbolInput",
    "AnchorSymbolState",
    "DynamicMemberSpec",
    "DynamicMembershipPlan",
    "DynamicTombstoneSpec",
    "build_dynamic_revision_in_db",
    "compute_dynamic_config_sha256",
    "compute_dynamic_membership",
    "compute_entry_features",
    "compute_logical_checksum",
    "rrf_fuse_stair_and_dynamic",
    "search_dynamic_entries",
    "search_dynamic_memory",
    "verify_rebuild_equivalence",
]
