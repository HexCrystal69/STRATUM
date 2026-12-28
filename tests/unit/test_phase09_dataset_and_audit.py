"""Stage A unit & integrity tests for STRATUM Phase 09 final benchmark."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "generated" / "phase09_final_v1"
MANIFEST_DIR = ROOT / "data" / "manifests"


def _sha256_raw(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_lf(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _norm_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if (a or b) else 1.0


def test_preserved_historical_manifests_and_readme_intact() -> None:
    archived_readme = ROOT / "docs" / "specification" / "ORIGINAL_MASTER_README.md"
    assert _sha256_lf(archived_readme) == "b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf"
    assert "docs/specification/ORIGINAL_MASTER_README.md" in (ROOT / "README.md").read_text("utf-8")
    assert json.loads((MANIFEST_DIR / "phase04_dataset_manifest_v1.json").read_text("utf-8"))["manifest_sha256"] == (
        "eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6"
    )
    assert json.loads((MANIFEST_DIR / "phase04_dataset_manifest_v2.json").read_text("utf-8"))["manifest_sha256"] == (
        "2f9c9a23bae0c38d3ca2024990f4ed287327bc708cc6bc33679c28219aea5e3b"
    )
    assert json.loads((MANIFEST_DIR / "phase04_dataset_manifest_v3.json").read_text("utf-8"))["manifest_sha256"] == (
        "ae43e07ce815e62143085439ed6960ca094e7687ac979722539bc06af69dc666"
    )


def test_phase09_manifest_and_file_hashes_match() -> None:
    manifest = json.loads((MANIFEST_DIR / "phase09_dataset_manifest_v1.json").read_text("utf-8"))
    assert manifest["dataset_id"] == "stratum_py_real_final_v1"
    assert manifest["human_review_status"] == "pending_human_review"
    assert manifest["synthetic_fixture_excluded"] is True

    assert _sha256_raw(MANIFEST_DIR / "phase09_absence_evidence_v1.json") == manifest["absence_evidence_sha256"]

    core = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    recomputed = hashlib.sha256(json.dumps(core, sort_keys=True).encode("utf-8")).hexdigest()
    assert recomputed == manifest["manifest_sha256"]

    if not (DATA_DIR / "corpus.jsonl").is_file() or not (DATA_DIR / "queries.jsonl").is_file():
        pytest.skip("Gitignored data/generated/phase09_final_v1 JSONL files not present in CI checkout.")
    assert _sha256_raw(DATA_DIR / "corpus.jsonl") == manifest["corpus_jsonl_sha256"]
    assert _sha256_raw(DATA_DIR / "queries.jsonl") == manifest["queries_jsonl_sha256"]


def test_phase09_zero_leakage_and_pair_isolation() -> None:
    if not (DATA_DIR / "queries.jsonl").is_file():
        pytest.skip("Gitignored data/generated/phase09_final_v1/queries.jsonl not present in CI checkout.")
    queries = [json.loads(line) for line in (DATA_DIR / "queries.jsonl").open("r", encoding="utf-8")]
    assert len(queries) == 133

    fam_splits: dict[str, set[str]] = defaultdict(set)
    val_lins: set[str] = set()
    test_lins: set[str] = set()
    pair_rows: dict[str, list[dict]] = defaultdict(list)

    for q in queries:
        fam_splits[q["query_family_id"]].add(q["split"])
        assert q["review_status"] == "pending_human_review"
        assert q["origin"] == "ai_authored_stage_a"
        if not q["answerable"]:
            assert q["relevant_symbol_version_ids"] == []
            assert q["relevant_addresses"] == []
        else:
            assert len(q["relevant_symbol_version_ids"]) >= 1
        for lid in q["relevant_lineage_ids"]:
            if q["split"] == "val":
                val_lins.add(lid)
            elif q["split"] == "test":
                test_lins.add(lid)
        if "temporal_pair_id" in q:
            pair_rows[q["temporal_pair_id"]].append(q)

    assert all(len(s) == 1 for s in fam_splits.values())
    assert val_lins.isdisjoint(test_lins)

    # Every temporal pair has exactly 2 rows (before/after) inside the same split & family
    assert len(pair_rows) == 31  # 15 unchanged pairs + 16 temporal absence pairs
    for tpid, items in pair_rows.items():
        assert len(items) == 2, tpid
        assert items[0]["split"] == items[1]["split"]
        assert items[0]["query_family_id"] == items[1]["query_family_id"]

    # Cross-split raw token Jaccard < 0.65
    for i in range(len(queries)):
        ti = _norm_tokens(queries[i]["query_text"])
        for j in range(i + 1, len(queries)):
            if queries[i]["split"] != queries[j]["split"]:
                assert _jaccard(ti, _norm_tokens(queries[j]["query_text"])) < 0.65


def test_phase09_absence_evidence_and_review_template_integrity() -> None:
    manifest = json.loads((MANIFEST_DIR / "phase09_dataset_manifest_v1.json").read_text("utf-8"))
    absence = json.loads((MANIFEST_DIR / "phase09_absence_evidence_v1.json").read_text("utf-8"))
    assert len(absence["pairs"]) == 16
    kinds = {p["absence_kind"] for p in absence["pairs"]}
    assert kinds == {"deleted_absent_at_s2", "not_yet_introduced_at_s0"}
    for pair in absence["pairs"]:
        assert pair["absent_snapshot"]["addr_hits"] == []
        assert pair["absent_snapshot"]["body_hits"] == []
        assert pair["present_snapshot"]["excerpt"].strip()

    tpl_path = MANIFEST_DIR / "phase09_human_review_template_v1.json"
    pkt_path = MANIFEST_DIR / "phase09_human_review_packet_v1.md"
    tpl = json.loads(tpl_path.read_text("utf-8"))
    assert tpl["status"] == "pending_human_review"
    assert tpl["reviewer_signoff"] is None
    assert tpl["manifest_sha256"] == manifest["manifest_sha256"]
    assert tpl["review_packet_sha256"] == _sha256_raw(pkt_path)
    assert len(tpl["rows"]) == 28
    assert all(r["decision"] == "PENDING" for r in tpl["rows"])
    assert all(r["reviewer"] == "" for r in tpl["rows"])

    # Every review row query_sha256 matches actual query_text in queries.jsonl
    if not (DATA_DIR / "queries.jsonl").is_file():
        pytest.skip("Gitignored data/generated/phase09_final_v1/queries.jsonl not present in CI checkout.")
    qmap = {
        json.loads(line)["query_id"]: json.loads(line)
        for line in (DATA_DIR / "queries.jsonl").open("r", encoding="utf-8")
    }
    for r in tpl["rows"]:
        q = qmap[r["query_id"]]
        assert r["query_sha256"] == hashlib.sha256(q["query_text"].encode("utf-8")).hexdigest()
        assert r["gold_symbol_version_ids"] == q["relevant_symbol_version_ids"]
