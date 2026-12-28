#!/usr/bin/env python3
"""Build immutable Phase 09 Stage A revised benchmark: stratum_py_real_final_v2.

Preserves phase09_final_v1 (queries, corpus, manifest, absence evidence, packet,
template) 100% untouched. Applies only pre-outcome source-grounded adjudication
fixes recorded in data/manifests/phase09_v1_to_v2_adjudication_diff.json:

1. Exclude Row 4 family (f9_a969ffbd0d569d, Option._check_name_is_normalized,
   both s0 & s2 rows) due to confirmed prior feature/wording overlap with
   phase04_v1 (q_a6bac35ed0d66cf9) and phase04_v3 (q3_be1993db317afa61).
2. Reclassify Rows 12 & 13 (Option._pick_type, Option._validate) from
   hard_semantic_added to hard_semantic_extracted_helper (s0 Option.__init__
   already contained deprecated+prompt and count+is_flag logic).
3. Link Rows 5 & 26 (httpx::to_bytes, itsdangerous::want_bytes) via shared
   semantic_cluster_id="sc_str_to_bytes_norm" so paired cluster bootstrap does
   not double-count analogous cross-repo normalization utilities.
4. Annotate every query with in_prior_v3_train_queries (bool) and
   prior_v3_train_splits for transparent paraphrase/retention reporting.
5. Enrich Row 18 (get_text_stream) absence note with distinct _compat.py
   stream helpers (not a unified dispatcher replacement).
6. Emit phase09_human_review_packet_v2.md (27 active rows separated into
   Flagged/Adjudicated vs Clean Prima Facie) and matching PENDING template v2.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
V1_DIR = ROOT / "data" / "generated" / "phase09_final_v1"
V2_DIR = ROOT / "data" / "generated" / "phase09_final_v2"
MANIFEST_DIR = ROOT / "data" / "manifests"

EXPECTED_V1_QUERIES_SHA = "ff1d6338cda58be145de613a8df7a5ff69c756a5fb295877b5e462f4cca854d6"
EXPECTED_V1_CORPUS_SHA = "3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032"
EXPECTED_V1_MANIFEST_INT_SHA = "c50909549dbb13d1d589b0bf57e1f841dbaee6d7bc1ca78350b40ff0f890fb11"
EXPECTED_V1_PACKET_SHA = "8b768be3e0b35a37289259e2362cb28a3d892d7e67373d9383c9747434e5fe42"
EXPECTED_V1_TEMPLATE_SHA = "bcab8f55fddcd712da8cb1b5614b3fe478cbb5aded332d278572230770914538"
EXPECTED_README_LF_SHA = "b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf"

EXCLUDED_FAMILY_ID = "f9_a969ffbd0d569d"  # Row 4 Option._check_name_is_normalized (both s0 & s2)
EXTRACTED_HELPER_QIDS = {
    "q9_1df4a5a93310e4": "Option._pick_type extracted from s0 Option.__init__ (count/is_flag logic existed in s0).",
    "q9_55a574b856577b": "Option._validate extracted from s0 Option.__init__ (deprecated+prompt check existed in s0).",
}
SHARED_SEMANTIC_CLUSTER_FAMILIES = {
    "f9_c3a642efcf130f": "sc_str_to_bytes_norm",  # Row 5 httpx/_utils.py::to_bytes (both s0 & s2, test)
    "f9_0ee2f4d149beab": "sc_str_to_bytes_norm",  # Row 26 itsdangerous/encoding.py::want_bytes (test_unseen_repo)
}
FLAGGED_REVIEW_QIDS = {
    "q9_0921ad10e1625d": "Explicit private protocol name in query; separated as temporal_explicit_api (0 Protocol hits in _termui_impl s2).",
    "q9_72903a136e1211": "Confirmed genuinely absent in s0 (0 URL.raw / RawURL hits); introduced in s1, present in s2.",
    "q9_1df4a5a93310e4": "Reclassified hard_semantic_added -> hard_semantic_extracted_helper (logic existed inside s0 Option.__init__).",
    "q9_55a574b856577b": "Reclassified hard_semantic_added -> hard_semantic_extracted_helper (logic existed inside s0 Option.__init__).",
    "q9_5bc7ff438e87cc": "Verified s0 literally declares `class SSLContext(ssl.SSLContext):`; removed in s2 (`create_ssl_context` factory replaces with stdlib contract).",
    "q9_18476e009402ea": "Explicit private class name in query; separated as temporal_explicit_api (src/click/parser.py removed in s2).",
    "q9_8479e938bcf9e5": "Explicit API name in query; separated as temporal_explicit_api. Related _compat helpers exist (get_text_stdin/stdout/stderr, _make_text_stream) but no unified get_text_stream(name, encoding, errors).",
    "q9_483a2b7008171f": "Pure behavioral temporal absence: s0 _pipepager mentions LESS=-R in docstring only; zero raw-control-chars/less_env parser in s0.",
    "q9_c320d71379768e": "Pure behavioral temporal absence: s0 version_option accepts fixed version/package/message, no callback-generated output string.",
    "q9_cceb50d0ef9e08": "Pure behavioral temporal absence: s0 shell_completion only has Bash/Fish/Zsh; zero powershell/pwsh hits.",
    "q9_186394c1eb603f": "Paired cross-repo cluster `sc_str_to_bytes_norm` with Row 26 (itsdangerous::want_bytes) for clustered bootstrap.",
    "q9_0ee2f4d149beab": "Paired cross-repo cluster `sc_str_to_bytes_norm` with Row 5 (httpx::to_bytes) for clustered bootstrap.",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_raw(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def sha256_lf(path: Path) -> str:
    return sha256_bytes(path.read_bytes().replace(b"\r\n", b"\n"))


def bounded_excerpt(row: dict[str, Any], max_lines: int = 10, max_chars: int = 500) -> str:
    text = "\n".join((row.get("snippet") or "").splitlines()[:max_lines]).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 3].rstrip() + "..."
    return text


def main() -> None:
    # 0. Verify all v1 artifacts intact before reading
    assert sha256_lf(ROOT / "README.md") == EXPECTED_README_LF_SHA
    assert sha256_raw(V1_DIR / "queries.jsonl") == EXPECTED_V1_QUERIES_SHA
    assert sha256_raw(V1_DIR / "corpus.jsonl") == EXPECTED_V1_CORPUS_SHA
    assert sha256_raw(MANIFEST_DIR / "phase09_human_review_packet_v1.md") == EXPECTED_V1_PACKET_SHA
    assert sha256_raw(MANIFEST_DIR / "phase09_human_review_template_v1.json") == EXPECTED_V1_TEMPLATE_SHA
    m1 = json.loads((MANIFEST_DIR / "phase09_dataset_manifest_v1.json").read_text("utf-8"))
    assert m1["manifest_sha256"] == EXPECTED_V1_MANIFEST_INT_SHA

    # Build prior v1-v3 symbol provenance index
    prior_by_addr: dict[tuple[str, str], set[str]] = defaultdict(set)
    for ver in ("phase04_v1", "phase04_v2", "phase04_v3"):
        for line in (ROOT / "data" / "generated" / ver / "queries.jsonl").open("r", encoding="utf-8"):
            pq = json.loads(line)
            for a in pq["relevant_addresses"]:
                prior_by_addr[(pq["repository_slug"], a)].add(f"{ver}:{pq['split']}")

    v1_queries = [json.loads(line) for line in (V1_DIR / "queries.jsonl").open("r", encoding="utf-8")]
    v1_corpus = [json.loads(line) for line in (V1_DIR / "corpus.jsonl").open("r", encoding="utf-8")]
    corpus_idx = {(r["repository_slug"], r["chain_index"], r["qualified_address"]): r for r in v1_corpus}
    v1_tpl = json.loads((MANIFEST_DIR / "phase09_human_review_template_v1.json").read_text("utf-8"))
    v1_abs = json.loads((MANIFEST_DIR / "phase09_absence_evidence_v1.json").read_text("utf-8"))

    # Transform queries -> v2 (preserving exact query_id, query_family_id, query_text, and sha256 on kept rows)
    v2_queries: list[dict[str, Any]] = []
    excluded_rows: list[dict[str, Any]] = []
    reclassified_rows: list[dict[str, Any]] = []
    clustered_rows: list[dict[str, Any]] = []

    for q in v1_queries:
        if q["query_family_id"] == EXCLUDED_FAMILY_ID:
            excluded_rows.append({
                "query_id": q["query_id"],
                "query_family_id": q["query_family_id"],
                "split": q["split"],
                "category": q["category"],
                "query_text": q["query_text"],
                "reason": "Excluded whole temporal pair: Option._check_name_is_normalized overlapped phase04_v1 q_a6bac35ed0d66cf9 and phase04_v3 q3_be1993db317afa61 (identical feature & near-identical wording).",
            })
            continue

        q2 = dict(q)
        # Reclassify extracted helpers honestly
        if q2["query_id"] in EXTRACTED_HELPER_QIDS:
            old_cat = q2["category"]
            q2["category"] = "hard_semantic_extracted_helper"
            q2["slice_type"] = "changed_acquisition_extracted"
            reclassified_rows.append({
                "query_id": q2["query_id"],
                "old_category": old_cat,
                "new_category": q2["category"],
                "reason": EXTRACTED_HELPER_QIDS[q2["query_id"]],
            })

        # Assign cross-repo semantic_cluster_id by FAMILY (keeps retention pairs intact!)
        scid = SHARED_SEMANTIC_CLUSTER_FAMILIES.get(q2["query_family_id"], q2["query_family_id"])
        q2["semantic_cluster_id"] = scid
        if q2["query_family_id"] in SHARED_SEMANTIC_CLUSTER_FAMILIES:
            clustered_rows.append({
                "query_id": q2["query_id"],
                "split": q2["split"],
                "repository_slug": q2["repository_slug"],
                "query_family_id": q2["query_family_id"],
                "semantic_cluster_id": scid,
            })

        # Annotate prior v1-v3 train/non-train symbol overlap transparently
        prior_hits: set[str] = set()
        for a in q2["relevant_addresses"]:
            prior_hits.update(prior_by_addr.get((q2["repository_slug"], a), set()))
        q2["prior_v1_v3_symbol_splits"] = sorted(prior_hits)
        q2["in_prior_v3_train_queries"] = any(h.endswith(":train") for h in prior_hits)
        v2_queries.append(q2)

    # Update absence evidence v2 (drop excluded pair, enrich Row 18 note)
    v2_abs_pairs: list[dict[str, Any]] = []
    for p in v1_abs["pairs"]:
        if p["temporal_pair_id"] == "tp9_a969ffbd0d569d":
            continue
        p2 = dict(p)
        if p2["present_snapshot"]["qualified_address"] == "src/click/utils.py::get_text_stream":
            p2["note"] = (
                "Removed from src/click/utils.py by s2; related _compat.py helpers exist "
                "(get_text_stdin, get_text_stdout, get_text_stderr, _make_text_stream) but no "
                "unified get_text_stream(name, encoding, errors) dispatcher remains. "
                "Classified strictly as temporal_explicit_api."
            )
            p2["related_non_equivalent_helpers"] = [
                "src/click/_compat.py::get_text_stdin",
                "src/click/_compat.py::get_text_stdout",
                "src/click/_compat.py::get_text_stderr",
                "src/click/_compat.py::_make_text_stream",
            ]
        v2_abs_pairs.append(p2)

    # Write v2 dataset directory
    V2_DIR.mkdir(parents=True, exist_ok=True)
    corpus_v2_path = V2_DIR / "corpus.jsonl"
    shutil.copyfile(V1_DIR / "corpus.jsonl", corpus_v2_path)
    assert sha256_raw(corpus_v2_path) == EXPECTED_V1_CORPUS_SHA

    v2_queries.sort(key=lambda r: (r["split"], r["category"], r["repository_slug"], r["chain_index"], r["query_id"]))
    q_bytes = ("\n".join(json.dumps(q, ensure_ascii=False) for q in v2_queries) + "\n").encode("utf-8")
    (V2_DIR / "queries.jsonl").write_bytes(q_bytes)
    v2_queries_sha = sha256_bytes(q_bytes)

    abs_v2_obj = {
        "dataset_id": "stratum_py_real_final_v2",
        "preserved_v1_absence_evidence_sha256": sha256_raw(MANIFEST_DIR / "phase09_absence_evidence_v1.json"),
        "excluded_pair_ids": ["tp9_a969ffbd0d569d"],
        "pairs": v2_abs_pairs,
    }
    abs_v2_bytes = (json.dumps(abs_v2_obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    abs_v2_path = MANIFEST_DIR / "phase09_absence_evidence_v2.json"
    abs_v2_path.write_bytes(abs_v2_bytes)
    abs_v2_sha = sha256_bytes(abs_v2_bytes)

    # Compute exact counts
    heldout_fams = {q["query_family_id"] for q in v2_queries if q["split"] in ("test", "test_unseen_repo")}
    heldout_clusters = {q["semantic_cluster_id"] for q in v2_queries if q["split"] in ("test", "test_unseen_repo")}
    all_fams = {q["query_family_id"] for q in v2_queries}
    all_clusters = {q["semantic_cluster_id"] for q in v2_queries}

    diff_obj = {
        "from_dataset_id": "stratum_py_real_final_v1",
        "from_manifest_sha256": EXPECTED_V1_MANIFEST_INT_SHA,
        "to_dataset_id": "stratum_py_real_final_v2",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "pre_outcome_adjudication": True,
        "stage_b_executed_before_diff": False,
        "excluded_rows": excluded_rows,
        "reclassified_rows": reclassified_rows,
        "cross_repo_semantic_clusters": clustered_rows,
        "prior_v3_train_symbol_overlap_row_count": sum(1 for q in v2_queries if q["in_prior_v3_train_queries"]),
        "prior_v3_train_symbol_overlap_by_split": dict(Counter(q["split"] for q in v2_queries if q["in_prior_v3_train_queries"])),
    }
    diff_bytes = (json.dumps(diff_obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    diff_path = MANIFEST_DIR / "phase09_v1_to_v2_adjudication_diff.json"
    diff_path.write_bytes(diff_bytes)
    diff_sha = sha256_bytes(diff_bytes)

    # Build v2 manifest
    m2_core: dict[str, Any] = {
        "schema_version": "stratum_dataset_final_v2",
        "dataset_id": "stratum_py_real_final_v2",
        "preserved_v1_manifest_sha256": EXPECTED_V1_MANIFEST_INT_SHA,
        "preserved_v1_queries_sha256": EXPECTED_V1_QUERIES_SHA,
        "evaluation_label": "final_hard_semantic_and_temporal_absence_v2",
        "authorship_origin": "ai_authored_stage_a_pending_human_sample_review",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "protocol_id": m1["protocol_id"],
        "protocol_sha256": m1["protocol_sha256"],
        "addendum_id": m1["addendum_id"],
        "addendum_sha256": m1["addendum_sha256"],
        "readme_lf_sha256": EXPECTED_README_LF_SHA,
        "preserved_manifests": m1["preserved_manifests"],
        "canonical_line_endings": "LF",
        "synthetic_fixture_excluded": True,
        "human_review_status": "pending_human_review",
        "corpus_jsonl_sha256": EXPECTED_V1_CORPUS_SHA,
        "queries_jsonl_sha256": v2_queries_sha,
        "absence_evidence_sha256": abs_v2_sha,
        "adjudication_diff_sha256": diff_sha,
        "corpus_candidate_count": len(v1_corpus),
        "query_count": len(v2_queries),
        "unique_family_count_all_splits": len(all_fams),
        "unique_cluster_count_all_splits": len(all_clusters),
        "heldout_family_count": len(heldout_fams),
        "heldout_independent_cluster_count": len(heldout_clusters),
        "temporal_absence_pair_count": len(v2_abs_pairs),
        "split_counts": dict(Counter(q["split"] for q in v2_queries)),
        "split_family_counts": {sp: len({q["query_family_id"] for q in v2_queries if q["split"] == sp}) for sp in ("val", "test", "test_unseen_repo")},
        "split_answerable_counts": dict(Counter(q["split"] for q in v2_queries if q["answerable"])),
        "split_no_answer_counts": dict(Counter(q["split"] for q in v2_queries if not q["answerable"])),
        "category_counts": dict(Counter(q["category"] for q in v2_queries)),
        "lexical_class_counts": dict(Counter(q["lexical_class"] for q in v2_queries)),
        "prior_v3_train_symbol_overlap_counts": dict(Counter(q["split"] for q in v2_queries if q["in_prior_v3_train_queries"])),
        "review_packet_path": "data/manifests/phase09_human_review_packet_v2.md",
        "review_template_path": "data/manifests/phase09_human_review_template_v2.json",
        "absence_evidence_path": "data/manifests/phase09_absence_evidence_v2.json",
        "adjudication_diff_path": "data/manifests/phase09_v1_to_v2_adjudication_diff.json",
        "review_packet_active_row_count": 27,
        "review_packet_excluded_row_count": 1,
    }
    m2_int = sha256_bytes(json.dumps(m2_core, sort_keys=True).encode("utf-8"))
    m2_core["manifest_sha256"] = m2_int
    m2_bytes = (json.dumps(m2_core, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    m2_path = MANIFEST_DIR / "phase09_dataset_manifest_v2.json"
    m2_path.write_bytes(m2_bytes)
    m2_raw = sha256_bytes(m2_bytes)

    # Build v2 review packet (27 active rows, preserving original v1 row numbers, separated Flagged vs Clean)
    qmap = {q["query_id"]: q for q in v2_queries}
    abs_by_pair = {p["temporal_pair_id"]: p for p in v2_abs_pairs}
    v1_rows_by_id = {r["query_id"]: r for r in v1_tpl["rows"]}

    md = [
        "# STRATUM Phase 09 Stage A — Revised Human Review Packet v2 (`stratum_py_real_final_v2`)",
        "",
        f"- **Dataset ID:** `stratum_py_real_final_v2` (`131` queries, `101` families across all splits; **`81` held-out families / `80` independent cross-repo semantic clusters**; `4,230` candidate versions)",
        f"- **Manifest v2 internal SHA-256:** `{m2_int}` (raw: `{m2_raw}`)",
        f"- **Queries v2 SHA-256:** `{v2_queries_sha}`",
        f"- **Corpus SHA-256 (unchanged):** `{EXPECTED_V1_CORPUS_SHA}`",
        f"- **Absence Evidence v2 SHA-256:** `{abs_v2_sha}` (`15` verified pairs: `8` deleted + `7` not-yet-introduced)",
        f"- **Preserved v1 Packet / Template:** `{EXPECTED_V1_PACKET_SHA}` / `{EXPECTED_V1_TEMPLATE_SHA}` (untouched)",
        "- **Authorship Disclosure:** All queries are **AI-authored behavioral paraphrases** (`origin: ai_authored_stage_a`). Human review by **Prayas Kar** is **PENDING**. Stage B has **NOT** run.",
        "",
        "## Excluded Row From v1 (Preserved in v1, Removed as Whole Family in v2)",
        "",
        "- **v1 Row 4 (`q9_74b7ee59e6b12b`, family `f9_a969ffbd0d569d`, `val`, both `s0` & `s2` excluded):** `Option._check_name_is_normalized` overlapped `phase04_v1 [test] q_a6bac35ed0d66cf9` and `phase04_v3 [test] q3_be1993db317afa61`.",
        "",
        "## Part A — Flagged / Adjudicated Rows (12 Active Rows)",
        "",
    ]

    tpl_rows: list[dict[str, Any]] = []

    def emit_row(r1: dict[str, Any], section_note: str | None) -> None:
        q = qmap[r1["query_id"]]
        qsha = sha256_bytes(q["query_text"].encode("utf-8"))
        assert qsha == r1["query_sha256"], f"Unexpected text change on {q['query_id']}"
        rec = "ACCEPT"
        md.append(f"### v1 Row {r1['row']} — `{q['query_id']}` ({q['split']} / `{q['category']}`)")
        md.append(f"- **Family:** `{q['query_family_id']}` | **Cluster:** `{q['semantic_cluster_id']}` | **Repo (`s{q['chain_index']}`):** `{q['repository_slug']}` | **Commit:** `{q['commit_sha']}`")
        md.append(f"- **Query:** {q['query_text']}")
        if q["answerable"]:
            addr = q["relevant_addresses"][0]
            crow = corpus_idx[(q["repository_slug"], q["chain_index"], addr)]
            md.append(f"- **Gold:** `{addr}` (`{q['relevant_symbol_version_ids'][0]}`, `L{crow['start_line']}-L{crow['end_line']}`) | **in_prior_v3_train:** `{q['in_prior_v3_train_queries']}`")
            md.append("```python")
            md.append(bounded_excerpt(crow, max_lines=8, max_chars=420))
            md.append("```")
        else:
            md.append("- **Gold:** `[]` (no-answer at target snapshot)")
            tpid = q.get("temporal_pair_id")
            if tpid and tpid in abs_by_pair:
                ev = abs_by_pair[tpid]
                ps = ev["present_snapshot"]
                md.append(f"- **Absence Proof (`{ev['absence_kind']}`, `{ev['verification_status']}`):** `addr_hits=[]`, `body_hits=[]` at `s{ev['absent_snapshot']['chain_index']}` (`{ev['absent_snapshot']['commit_sha'][:10]}`); counterpart `s{ps['chain_index']}` `{ps['qualified_address']}` (`{ps['line_span']}`). {ev['note']}")
        if section_note:
            md.append(f"- **AI Adjudication Note (not human approval):** {section_note}")
        md.append(f"- **AI Recommendation:** `{rec}` | **Human Decision:** `PENDING`")
        md.append("")
        tpl_rows.append({
            "v1_row": r1["row"],
            "query_id": q["query_id"],
            "query_family_id": q["query_family_id"],
            "semantic_cluster_id": q["semantic_cluster_id"],
            "split": q["split"],
            "category": q["category"],
            "lexical_class": q["lexical_class"],
            "repository_slug": q["repository_slug"],
            "commit_sha": q["commit_sha"],
            "chain_index": q["chain_index"],
            "answerable": q["answerable"],
            "gold_symbol_version_ids": q["relevant_symbol_version_ids"],
            "gold_addresses": q["relevant_addresses"],
            "in_prior_v3_train_queries": q["in_prior_v3_train_queries"],
            "query_sha256": qsha,
            "ai_recommendation": rec,
            "flagged_in_adjudication": section_note is not None,
            "decision": "PENDING",
            "corrected_symbol_version_ids": None,
            "notes": "",
            "reviewer": "",
            "reviewed_date": "",
        })

    for r1 in v1_tpl["rows"]:
        if r1["query_id"] == "q9_74b7ee59e6b12b":
            continue
        if r1["query_id"] in FLAGGED_REVIEW_QIDS:
            emit_row(r1, FLAGGED_REVIEW_QIDS[r1["query_id"]])

    md.append("## Part B — Clean Prima Facie Rows (15 Active Rows)")
    md.append("")
    for r1 in v1_tpl["rows"]:
        if r1["query_id"] == "q9_74b7ee59e6b12b" or r1["query_id"] in FLAGGED_REVIEW_QIDS:
            continue
        emit_row(r1, None)

    assert len(tpl_rows) == 27
    pkt_v2_bytes = ("\n".join(md)).encode("utf-8")
    pkt_v2_path = MANIFEST_DIR / "phase09_human_review_packet_v2.md"
    pkt_v2_path.write_bytes(pkt_v2_bytes)
    pkt_v2_sha = sha256_bytes(pkt_v2_bytes)

    tpl_v2_obj = {
        "dataset_id": "stratum_py_real_final_v2",
        "manifest_sha256": m2_int,
        "manifest_raw_sha256": m2_raw,
        "review_packet_sha256": pkt_v2_sha,
        "queries_jsonl_sha256": v2_queries_sha,
        "absence_evidence_sha256": abs_v2_sha,
        "adjudication_diff_sha256": diff_sha,
        "preserved_v1_packet_sha256": EXPECTED_V1_PACKET_SHA,
        "preserved_v1_template_sha256": EXPECTED_V1_TEMPLATE_SHA,
        "excluded_v1_rows": [{"v1_row": 4, "query_id": "q9_74b7ee59e6b12b", "family_id": EXCLUDED_FAMILY_ID}],
        "status": "pending_human_review",
        "reviewer_signoff": None,
        "rows": tpl_rows,
    }
    tpl_v2_bytes = (json.dumps(tpl_v2_obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    tpl_v2_path = MANIFEST_DIR / "phase09_human_review_template_v2.json"
    tpl_v2_path.write_bytes(tpl_v2_bytes)
    tpl_v2_sha = sha256_bytes(tpl_v2_bytes)

    print(f"V2 QUERIES: {len(v2_queries)} sha={v2_queries_sha}")
    print(f"V2 MANIFEST: internal={m2_int} raw={m2_raw}")
    print(f"V2 ABSENCE: {len(v2_abs_pairs)} pairs sha={abs_v2_sha}")
    print(f"V2 DIFF: sha={diff_sha}")
    print(f"V2 PACKET: 27 active rows (+1 excluded) raw_sha={pkt_v2_sha}")
    print(f"V2 TEMPLATE: 27 active rows raw_sha={tpl_v2_sha}")
    print(f"COUNTS: fams={len(all_fams)} heldout_fams={len(heldout_fams)} heldout_clusters={len(heldout_clusters)}")
    print(f"SPLITS: {json.dumps(m2_core['split_counts'], sort_keys=True)} | FAMILIES: {json.dumps(m2_core['split_family_counts'], sort_keys=True)}")
    print(f"PRIOR_V3_TRAIN_OVERLAP: {json.dumps(m2_core['prior_v3_train_symbol_overlap_counts'], sort_keys=True)}")


if __name__ == "__main__":
    main()
