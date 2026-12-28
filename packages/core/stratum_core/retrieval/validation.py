"""Shared mandatory post-generation validator enforced identically across all modes."""

from collections.abc import Mapping, Sequence

from stratum_core.errors import StratumError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.retrieval.interfaces import (
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
    ValidatedCandidate,
)


def validate_candidates(
    raw_candidates: Sequence[RawCandidate],
    ctx: RetrievalQueryContext,
    active_by_id: Mapping[str, CandidateDocument],
    active_by_address: Mapping[str, CandidateDocument],
    *,
    artifacts: ArtifactStore | None = None,
    verify_artifact_hash: bool = False,
) -> tuple[list[ValidatedCandidate], int, dict[str, int]]:
    """Filter and verify raw candidates strictly against the pinned authorized snapshot.

    Rejects:
    - unknown / invalid identifiers not in active namespace
    - duplicates (keeps first/highest-ranked occurrence)
    - cross-repository or cross-snapshot records
    - mismatched generation IDs
    - inactive/deleted symbols
    - artifact SHA-256 / byte-span mismatches (when artifacts store provided)
    Never substitutes another snapshot or mode.
    """
    validated: list[ValidatedCandidate] = []
    seen_sv_ids: set[str] = set()
    rejection_reasons: dict[str, int] = {}

    def _reject(reason: str) -> None:
        rejection_reasons[reason] = rejection_reasons.get(reason, 0) + 1

    for raw in raw_candidates:
        key = raw.symbol_version_id_or_address.strip()
        cand = active_by_id.get(key) or active_by_address.get(key)
        if cand is None:
            _reject("NOT_IN_SNAPSHOT")
            continue
        if cand.repository_id != ctx.repository_id:
            _reject("CROSS_REPO")
            continue
        if cand.commit_sha != ctx.commit_sha:
            _reject("CROSS_SNAPSHOT")
            continue
        if cand.index_generation_id != ctx.index_generation_id:
            _reject("GENERATION_MISMATCH")
            continue
        if not cand.is_active:
            _reject("INACTIVE_OR_DELETED")
            continue
        if cand.symbol_version_id in seen_sv_ids:
            _reject("DUPLICATE")
            continue
        if verify_artifact_hash and artifacts is not None:
            try:
                artifacts.read_verified_slice(
                    cand.blob_sha256,
                    cand.start_byte,
                    cand.end_byte,
                    cand.body_hash,
                )
            except StratumError:
                _reject("HASH_MISMATCH")
                continue

        seen_sv_ids.add(cand.symbol_version_id)
        validated.append(
            ValidatedCandidate(
                rank=len(validated) + 1,
                symbol_version_id=cand.symbol_version_id,
                lineage_id=cand.lineage_id,
                qualified_address=cand.qualified_address,
                symbol_name=cand.symbol_name,
                symbol_kind=cand.symbol_kind,
                file_path=cand.file_path,
                start_line=cand.start_line,
                end_line=cand.end_line,
                content_hash=cand.body_hash,
                blob_sha256=cand.blob_sha256,
                route=raw.route,
                score=round(float(raw.score), 6),
                score_type=raw.score_type,
                validation_status="verified",
            )
        )
        if len(validated) >= ctx.top_k:
            break

    rejected_total = sum(rejection_reasons.values())
    return validated, rejected_total, rejection_reasons
