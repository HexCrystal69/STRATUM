"""Unit & adversarial leakage-guard tests for Phase 05 STAIR serialization & tasks."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from stratum_core.retrieval.interfaces import CandidateDocument
from stratum_core.training.serialization import (
    PREFIX_PROMPT_DELIMITER,
    build_masked_sequence,
    canonicalize_address,
    compute_module_hints,
    format_indexing_prompt,
    format_query_prompt,
    format_target_text,
    parse_generated_address,
    validate_address_namespace,
)
from stratum_core.training.tasks import LeakageGuardError, build_b6_training_examples


def _doc(
    repo_id: uuid.UUID,
    commit_sha: str,
    addr: str,
    sv_id: str,
    file_path: str = "pkg/mod.py",
    kind: str = "function",
) -> CandidateDocument:
    return CandidateDocument(
        repository_id=repo_id,
        commit_sha=commit_sha,
        index_generation_id=uuid.uuid5(uuid.NAMESPACE_OID, f"{repo_id}:{commit_sha}"),
        symbol_version_id=sv_id,
        lineage_id=f"ln_{sv_id}",
        qualified_address=addr,
        symbol_name=addr.split("::")[-1].split(".")[-1],
        symbol_kind=kind,
        file_path=file_path,
        start_line=1,
        end_line=5,
        start_byte=0,
        end_byte=50,
        blob_sha256="a" * 64,
        body_hash="b" * 64,
        signature_text="def foo():",
        docstring_or_snippet="Example helper.",
        is_active=True,
    )


def test_canonicalize_and_parse_address() -> None:
    assert canonicalize_address("  pkg/a.py::Cls.fn#def-1  ") == "pkg/a.py::Cls.fn#def-1"
    with pytest.raises(ValueError, match="control characters"):
        canonicalize_address("pkg/a.py::fn\nBAD")
    with pytest.raises(ValueError, match="control characters"):
        canonicalize_address("pkg/a.py::fn\x00")
    with pytest.raises(ValueError, match="empty"):
        canonicalize_address("   ")
    assert parse_generated_address("  `pkg/a.py::Cls.fn` \nEXTRA") == "pkg/a.py::Cls.fn"
    assert parse_generated_address("") == ""


def test_namespace_bijection_detects_collisions() -> None:
    rid = uuid.uuid4()
    csha = "1" * 40
    d1 = _doc(rid, csha, "pkg/a.py::dup", "sv_1")
    d2 = _doc(rid, csha, "pkg/a.py::dup", "sv_2")
    _by_addr, collisions = validate_address_namespace([d1, d2])
    assert collisions == ["pkg/a.py::dup"]


def test_prompt_formatting_and_masking_invariants() -> None:
    rid = uuid.uuid4()
    csha = "2" * 40
    docs = [
        _doc(rid, csha, "pkg/alpha/a.py::f", "sv_1", file_path="pkg/alpha/a.py"),
        _doc(rid, csha, "pkg/beta/b.py::g", "sv_2", file_path="pkg/beta/b.py"),
    ]
    hints = compute_module_hints(docs)
    assert hints == ["pkg/alpha", "pkg/beta"]
    ip = format_indexing_prompt(docs[0])
    assert ip.endswith(PREFIX_PROMPT_DELIMITER)
    assert "HIERARCHY: pkg/alpha/a.py" in ip
    qp = format_query_prompt("owner/repo", "find alpha helper", hints)
    assert qp.endswith(PREFIX_PROMPT_DELIMITER)
    assert "HIERARCHY_HINTS: pkg/alpha, pkg/beta" in qp
    assert format_target_text("pkg/alpha/a.py::f", "<eos>") == " pkg/alpha/a.py::f<eos>"

    # Left-truncate prompt ONLY; full target must remain unmasked & intact
    p_ids = list(range(100, 120))
    t_ids = [901, 902, 999]
    inp, lbl = build_masked_sequence(p_ids, t_ids, max_prompt_tokens=6)
    assert inp == [114, 115, 116, 117, 118, 119, 901, 902, 999]
    assert lbl == [-100, -100, -100, -100, -100, -100, 901, 902, 999]


def _mini_fixture() -> tuple[dict, dict, list]:
    rid_seen = uuid.uuid4()
    rid_unseen = uuid.uuid4()
    c0 = "a" * 40
    c1 = "b" * 40
    cu = "c" * 40
    manifest = {
        "manifest_sha256": "deadbeef",
        "repositories": [
            {
                "repository_id": str(rid_seen),
                "repository_slug": "org/seen",
                "role": "seen_repo",
                "allow_parametric_training": True,
                "snapshots": [{"commit_sha": c0}, {"commit_sha": c1}],
            },
            {
                "repository_id": str(rid_unseen),
                "repository_slug": "org/unseen",
                "role": "unseen_repo",
                "allow_parametric_training": True,
                "snapshots": [{"commit_sha": cu}],
            },
        ],
    }
    by_snap = {
        (str(rid_seen), c0): [_doc(rid_seen, c0, "pkg/m.py::fn_a", "sv_a")],
        (str(rid_seen), c1): [_doc(rid_seen, c1, "pkg/m.py::fn_b", "sv_b")],
        (str(rid_unseen), cu): [_doc(rid_unseen, cu, "pkg/u.py::fn_u", "sv_u")],
    }
    queries = [
        {
            "query_id": "q_tr",
            "split": "train",
            "answerable": True,
            "repository_id": str(rid_seen),
            "repository_slug": "org/seen",
            "commit_sha": c0,
            "query_text": "locate function a",
            "relevant_symbol_version_ids": ["sv_a"],
        },
        {
            "query_id": "q_val",
            "split": "val",
            "answerable": True,
            "repository_id": str(rid_seen),
            "repository_slug": "org/seen",
            "commit_sha": c1,
            "query_text": "locate function b",
            "relevant_symbol_version_ids": ["sv_b"],
        },
    ]
    return manifest, by_snap, queries


def test_task_builder_happy_path_and_leakage_guards() -> None:
    manifest, by_snap, queries = _mini_fixture()
    examples, audit = build_b6_training_examples(
        manifest, by_snap, queries, query_upsample=3, expected_manifest_sha256="deadbeef"
    )
    assert audit["indexing_example_count"] == 1
    assert audit["unique_query_example_count"] == 1
    assert audit["query_example_count_upsampled"] == 3
    assert len(examples) == 4
    assert all(ex.split in ("train", "pre_cutoff_seen_repo_train_commit") for ex in examples)

    # Bad manifest SHA rejected
    with pytest.raises(LeakageGuardError, match="Manifest SHA"):
        build_b6_training_examples(
            manifest, by_snap, queries, expected_manifest_sha256="wrongsha"
        )

    # Post-cutoff commit inside train query rejected
    bad_q = [
        dict(queries[0], commit_sha="b" * 40, relevant_symbol_version_ids=["sv_b"]),
        queries[1],
    ]
    with pytest.raises(LeakageGuardError, match="non-pre-cutoff"):
        build_b6_training_examples(manifest, by_snap, bad_q)

    # Text collision with held-out query rejected
    dup_q = [dict(queries[0], query_text="locate function b"), queries[1]]
    with pytest.raises(LeakageGuardError, match="collides with held-out"):
        build_b6_training_examples(manifest, by_snap, dup_q)

    # Unconsented seen_repo rejected
    bad_m = {
        **manifest,
        "repositories": [
            {**manifest["repositories"][0], "allow_parametric_training": False},
            manifest["repositories"][1],
        ],
    }
    with pytest.raises(LeakageGuardError, match="disallows parametric training"):
        build_b6_training_examples(bad_m, by_snap, queries)


def test_cpu_fixture_demo_artifact_shows_real_learning() -> None:
    manifest_path = (
        Path(__file__).resolve().parents[2]
        / "artifacts"
        / "checkpoints"
        / "cpu_fixture_demo"
        / "manifest.json"
    )
    if not manifest_path.is_file():
        pytest.skip("CPU fixture demo checkpoint not built yet.")
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert m["is_cpu_fixture_only"] is True
    assert m["architecture"] == "stratum_tiny_char_causal_lm_v1"
    assert m["trained_probe_eval"]["recall_at_1"] > m["untrained_probe_eval"]["recall_at_1"]
    assert m["final_loss"] < m["loss_curve"][0]
