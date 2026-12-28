"""Stage A v2 adjudication integrity & preservation tests."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
V1_DIR = ROOT / "data" / "generated" / "phase09_final_v1"
V2_DIR = ROOT / "data" / "generated" / "phase09_final_v2"
MANIFEST_DIR = ROOT / "data" / "manifests"


def _raw(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_v1_preserved_completely_untouched() -> None:
    assert _raw(MANIFEST_DIR / "phase09_human_review_packet_v1.md") == "8b768be3e0b35a37289259e2362cb28a3d892d7e67373d9383c9747434e5fe42"
    assert _raw(MANIFEST_DIR / "phase09_human_review_template_v1.json") == "bcab8f55fddcd712da8cb1b5614b3fe478cbb5aded332d278572230770914538"
    assert _raw(MANIFEST_DIR / "phase09_dataset_manifest_v1.json") == "42abfc591f76deae7cd219a2b7c8557b8bc466fe9cf42c21ec58a9b75b579204"
    if not (V1_DIR / "queries.jsonl").is_file() or not (V1_DIR / "corpus.jsonl").is_file():
        pytest.skip("Gitignored data/generated/phase09_final_v1 JSONL files not present in CI checkout.")
    assert _raw(V1_DIR / "queries.jsonl") == "ff1d6338cda58be145de613a8df7a5ff69c756a5fb295877b5e462f4cca854d6"
    assert _raw(V1_DIR / "corpus.jsonl") == "3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032"


def test_v2_manifest_hashes_and_adjudication_rules() -> None:
    m2 = json.loads((MANIFEST_DIR / "phase09_dataset_manifest_v2.json").read_text("utf-8"))
    core = {k: v for k, v in m2.items() if k != "manifest_sha256"}
    assert hashlib.sha256(json.dumps(core, sort_keys=True).encode("utf-8")).hexdigest() == m2["manifest_sha256"]
    assert m2["human_review_status"] == "pending_human_review"
    assert _raw(MANIFEST_DIR / "phase09_absence_evidence_v2.json") == m2["absence_evidence_sha256"]
    assert _raw(MANIFEST_DIR / "phase09_v1_to_v2_adjudication_diff.json") == m2["adjudication_diff_sha256"]
    if not (V2_DIR / "corpus.jsonl").is_file() or not (V2_DIR / "queries.jsonl").is_file():
        pytest.skip("Gitignored data/generated/phase09_final_v2 JSONL files not present in CI checkout.")
    assert _raw(V2_DIR / "corpus.jsonl") == m2["corpus_jsonl_sha256"]
    assert _raw(V2_DIR / "queries.jsonl") == m2["queries_jsonl_sha256"]

    queries = [json.loads(line) for line in (V2_DIR / "queries.jsonl").open("r", encoding="utf-8")]
    assert len(queries) == 131
    assert m2["unique_family_count_all_splits"] == 101
    assert m2["heldout_family_count"] == 81
    assert m2["heldout_independent_cluster_count"] == 80

    # Excluded Row 4 family completely absent (both s0 and s2)
    assert all(q["query_family_id"] != "f9_a969ffbd0d569d" for q in queries)
    assert all(q["query_id"] != "q9_74b7ee59e6b12b" for q in queries)

    # Extracted helpers reclassified honestly
    qmap = {q["query_id"]: q for q in queries}
    assert qmap["q9_1df4a5a93310e4"]["category"] == "hard_semantic_extracted_helper"
    assert qmap["q9_55a574b856577b"]["category"] == "hard_semantic_extracted_helper"

    # Cross-repo equivalent utilities share semantic_cluster_id
    assert qmap["q9_186394c1eb603f"]["semantic_cluster_id"] == "sc_str_to_bytes_norm"
    assert qmap["q9_0ee2f4d149beab"]["semantic_cluster_id"] == "sc_str_to_bytes_norm"

    # Every temporal pair remains intact (exactly 2 rows, same split & family)
    pairs: dict[str, list[dict]] = defaultdict(list)
    for q in queries:
        if "temporal_pair_id" in q:
            pairs[q["temporal_pair_id"]].append(q)
    assert len(pairs) == 30  # 15 unchanged + 15 temporal absence
    assert all(len(v) == 2 and v[0]["split"] == v[1]["split"] and v[0]["query_family_id"] == v[1]["query_family_id"] for v in pairs.values())


def test_v2_review_template_integrity_and_unsigned() -> None:
    m2 = json.loads((MANIFEST_DIR / "phase09_dataset_manifest_v2.json").read_text("utf-8"))
    tpl = json.loads((MANIFEST_DIR / "phase09_human_review_template_v2.json").read_text("utf-8"))
    pkt_path = MANIFEST_DIR / "phase09_human_review_packet_v2.md"
    assert tpl["status"] == "pending_human_review"
    assert tpl["reviewer_signoff"] is None
    assert tpl["manifest_sha256"] == m2["manifest_sha256"]
    assert tpl["review_packet_sha256"] == _raw(pkt_path)
    assert len(tpl["rows"]) == 27
    assert all(r["decision"] == "PENDING" and r["reviewer"] == "" for r in tpl["rows"])
    assert len(tpl["excluded_v1_rows"]) == 1
    assert tpl["excluded_v1_rows"][0]["v1_row"] == 4
