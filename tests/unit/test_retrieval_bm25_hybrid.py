"""Unit tests for B1 BM25, B3 RRF hybrid fusion, and shared mandatory post-validator."""

import hashlib
import uuid
from pathlib import Path

from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.retrieval.baselines.bm25 import BM25Index, tokenize_code_text
from stratum_core.retrieval.baselines.hybrid import rrf_fuse_candidates
from stratum_core.retrieval.interfaces import (
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
)
from stratum_core.retrieval.validation import validate_candidates

REPO = uuid.UUID("11111111-1111-1111-1111-111111111111")
OTHER_REPO = uuid.UUID("22222222-2222-2222-2222-222222222222")
GEN = uuid.UUID("33333333-3333-3333-3333-333333333333")
OTHER_GEN = uuid.UUID("44444444-4444-4444-4444-444444444444")
SHA = "a" * 40
OTHER_SHA = "b" * 40


def _doc(
    sv_id: str,
    addr: str,
    name: str,
    src: str,
    *,
    repo: uuid.UUID = REPO,
    sha: str = SHA,
    gen: uuid.UUID = GEN,
    active: bool = True,
) -> tuple[CandidateDocument, bytes]:
    raw = src.encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    return (
        CandidateDocument(
            repository_id=repo,
            commit_sha=sha,
            index_generation_id=gen,
            symbol_version_id=sv_id,
            lineage_id=f"ln_{sv_id}",
            qualified_address=addr,
            symbol_name=name,
            symbol_kind="function",
            file_path=addr.split("::")[0],
            start_line=1,
            end_line=3,
            start_byte=0,
            end_byte=len(raw),
            blob_sha256=digest,
            body_hash=digest,
            signature_text=f"def {name}()",
            docstring_or_snippet=src,
            is_active=active,
        ),
        raw,
    )


def test_tokenize_code_splits_snake_and_camel() -> None:
    assert tokenize_code_text("PluginManager.register_hook") == [
        "plugin",
        "manager",
        "register",
        "hook",
    ]


def test_bm25_ranks_relevant_symbol_first_and_handles_empty_query() -> None:
    d1, _ = _doc("sv1", "pkg/auth.py::verify_token", "verify_token", "Verify session token hash.")
    d2, _ = _doc("sv2", "pkg/bill.py::compute_tax", "compute_tax", "Compute invoice sales tax.")
    idx = BM25Index(
        repository_id=REPO,
        commit_sha=SHA,
        index_generation_id=GEN,
        documents=[d1, d2],
    )
    res, trace = idx.search("verify token signature", top_k=5)
    assert len(res) == 1
    assert res[0].symbol_version_id_or_address == "sv1"
    assert trace["doc_count"] == 2

    empty_res, empty_trace = idx.search("!!!", top_k=5)
    assert empty_res == []
    assert empty_trace["empty_reason"] == "empty_query_tokens"


def test_rrf_hybrid_fuses_ranks_without_raw_score_mixing() -> None:
    bm25 = [
        RawCandidate("sv_a", 12.5, "bm25", "lexical"),
        RawCandidate("sv_b", 8.0, "bm25", "lexical"),
    ]
    dense = [
        RawCandidate("sv_b", 0.91, "cosine", "dense"),
        RawCandidate("sv_c", 0.85, "cosine", "dense"),
    ]
    fused = rrf_fuse_candidates(bm25, dense, rrf_k0=60, w_bm25=1.0, w_dense=1.0, top_k=5)
    assert fused[0].symbol_version_id_or_address == "sv_b"  # appeared in both lists
    assert fused[0].score_type == "rrf_rank_fusion"
    assert len(fused) == 3


def test_post_validator_rejects_cross_repo_snapshot_gen_inactive_dup_and_corrupt(
    tmp_path: Path,
) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    good, good_raw = _doc("sv_ok", "a.py::ok", "ok", "def ok(): return 1\n")
    store.put_blob_bytes(uuid.uuid4(), good_raw)
    cross_repo, _ = _doc("sv_repo", "b.py::r", "r", "x", repo=OTHER_REPO)
    cross_snap, _ = _doc("sv_snap", "c.py::s", "s", "x", sha=OTHER_SHA)
    cross_gen, _ = _doc("sv_gen", "d.py::g", "g", "x", gen=OTHER_GEN)
    inactive, _ = _doc("sv_del", "e.py::d", "d", "x", active=False)
    missing_blob, _ = _doc("sv_miss", "f.py::m", "m", "def m(): pass\n")

    docs = [good, cross_repo, cross_snap, cross_gen, inactive, missing_blob]
    raw = [
        RawCandidate("sv_ok", 1.0, "s", "r"),
        RawCandidate("sv_ok", 0.9, "s", "r"),  # duplicate
        RawCandidate("sv_nonexistent", 0.8, "s", "r"),
        RawCandidate("sv_repo", 0.7, "s", "r"),
        RawCandidate("sv_snap", 0.6, "s", "r"),
        RawCandidate("sv_gen", 0.5, "s", "r"),
        RawCandidate("sv_del", 0.4, "s", "r"),
        RawCandidate("sv_miss", 0.3, "s", "r"),
    ]
    ctx = RetrievalQueryContext(
        repository_id=REPO,
        commit_sha=SHA,
        index_generation_id=GEN,
        query="ok",
        mode="bm25",
        top_k=10,
    )
    val, rejected, reasons = validate_candidates(
        raw,
        ctx,
        {d.symbol_version_id: d for d in docs},
        {d.qualified_address: d for d in docs},
        artifacts=store,
        verify_artifact_hash=True,
    )
    assert [v.symbol_version_id for v in val] == ["sv_ok"]
    assert rejected == 7
    assert reasons == {
        "DUPLICATE": 1,
        "NOT_IN_SNAPSHOT": 1,
        "CROSS_REPO": 1,
        "CROSS_SNAPSHOT": 1,
        "GENERATION_MISMATCH": 1,
        "INACTIVE_OR_DELETED": 1,
        "HASH_MISMATCH": 1,
    }
