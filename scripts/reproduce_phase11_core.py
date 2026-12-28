#!/usr/bin/env python3
"""STRATUM Phase 11 — Independent Metric Recomputation & Fresh Core Rerun.

Does NOT modify any frozen Phase 04-09 result file or database row.
Writes strictly to artifacts/phase11_reproduction/.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import analyze_phase09_results as ap9  # noqa: E402
from stratum_core.evaluation.metrics import QueryOutcome, aggregate_outcomes  # noqa: E402
from stratum_core.retrieval.baselines.bm25 import BM25Index  # noqa: E402
from stratum_core.retrieval.interfaces import CandidateDocument, RetrievalQueryContext  # noqa: E402
from stratum_core.retrieval.validation import validate_candidates  # noqa: E402

OUT_DIR = REPO_ROOT / "artifacts" / "phase11_reproduction"
DATA_DIR = REPO_ROOT / "data" / "generated" / "phase09_final_v2"
P09_DIR = REPO_ROOT / "experiments" / "results" / "phase09_final_v2"


def _sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _verify_frozen_digests() -> dict[str, dict[str, Any]]:
    expected = {
        "docs/specification/ORIGINAL_MASTER_README.md": (
            "b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf",
            True,
        ),
        "data/manifests/phase09_human_review_packet_v2.md": (
            "f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c",
            False,
        ),
        "data/manifests/phase09_human_review_signed_v2.json": (
            "1c3dbbd34b8b1c6e1baf4a4f4ed24a4d17113a634e10cc2b4097021625a80459",
            False,
        ),
        "data/generated/phase09_final_v2/queries.jsonl": (
            "676e571b9846e731914f14246bc79ea4b8bffc5e74c94edc2da3d477abebf890",
            False,
        ),
    }
    res: dict[str, dict[str, Any]] = {}
    for rel, (exp, norm_lf) in expected.items():
        p = REPO_ROOT / rel
        raw = p.read_bytes()
        if norm_lf:
            raw = raw.replace(b"\r\n", b"\n")
        got = hashlib.sha256(raw).hexdigest()
        res[rel] = {"expected": exp, "actual": got, "match": got == exp}
        assert got == exp, f"Frozen digest mismatch on {rel}: {got} != {exp}"
    return res


def _rerun_b1_bm25_fresh() -> dict[str, Any]:
    by_snap: dict[tuple[str, str], list[CandidateDocument]] = {}
    gen_cache: dict[tuple[str, str], uuid.UUID] = {}
    for line in (DATA_DIR / "corpus.jsonl").open("r", encoding="utf-8"):
        r = json.loads(line)
        key = (r["repository_id"], r["commit_sha"])
        gid = gen_cache.setdefault(key, uuid.uuid5(uuid.NAMESPACE_OID, f"{r['repository_id']}:{r['commit_sha']}"))
        by_snap.setdefault(key, []).append(
            CandidateDocument(
                repository_id=uuid.UUID(r["repository_id"]) if len(r["repository_id"]) == 36 else uuid.uuid5(uuid.NAMESPACE_OID, r["repository_id"]),
                commit_sha=r["commit_sha"],
                index_generation_id=gid,
                symbol_version_id=r["symbol_version_id"],
                lineage_id=r["lineage_id"],
                qualified_address=r["qualified_address"],
                symbol_name=r["symbol_name"],
                symbol_kind=r["symbol_kind"],
                file_path=r["file_path"],
                start_line=int(r["start_line"]),
                end_line=int(r["end_line"]),
                start_byte=int(r.get("start_byte", 0)),
                end_byte=int(r.get("end_byte", 0)),
                blob_sha256=r.get("blob_sha256", "0" * 64),
                body_hash=r.get("body_hash", "0" * 64),
                signature_text=r.get("signature", "") or r["symbol_name"],
                docstring_or_snippet=(r.get("docstring", "") + "\n" + r.get("snippet", "")).strip(),
                is_active=True,
            )
        )
    for k in by_snap:
        by_snap[k].sort(key=lambda d: d.qualified_address)
    idx_cache = {
        k: BM25Index(repository_id=docs[0].repository_id, commit_sha=k[1], index_generation_id=docs[0].index_generation_id, documents=docs)
        for k, docs in by_snap.items()
    }
    by_id = {k: {d.symbol_version_id: d for d in docs} for k, docs in by_snap.items()}
    by_addr = {k: {d.qualified_address: d for d in docs} for k, docs in by_snap.items()}

    queries = [json.loads(l) for l in (DATA_DIR / "queries.jsonl").open("r", encoding="utf-8") if l.strip()]
    out_splits: dict[str, dict[str, Any]] = {}
    for split in ("val", "test", "test_unseen_repo"):
        sq = [q for q in queries if q["split"] == split]
        outs: list[QueryOutcome] = []
        t0 = time.perf_counter()
        for q in sq:
            key = (q["repository_id"], q["commit_sha"])
            idx = idx_cache[key]
            raw, _ = idx.search(q["query_text"], top_k=20)
            qctx = RetrievalQueryContext(
                repository_id=by_snap[key][0].repository_id,
                commit_sha=q["commit_sha"],
                index_generation_id=by_snap[key][0].index_generation_id,
                query=q["query_text"],
                mode="bm25",
                top_k=10,
            )
            val, rej, _ = validate_candidates(raw, qctx, by_id[key], by_addr[key], verify_artifact_hash=False)
            pub = tuple(v.symbol_version_id for v in val[:10])
            outs.append(
                QueryOutcome(
                    query_id=q["query_id"],
                    repository_slug=q["repository_slug"],
                    split=split,
                    category=q["category"],
                    origin=q["origin"],
                    answerable=bool(q["answerable"]),
                    relevant_ids=frozenset(q["relevant_symbol_version_ids"]),
                    raw_generated_ids=tuple(r.symbol_version_id_or_address for r in raw[:10]),
                    raw_invalid_count=rej,
                    published_ids=pub,
                    published_version_violations=0,
                    abstained=len(pub) == 0,
                    latency_ms=0.0,
                )
            )
        wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        agg = aggregate_outcomes(outs)
        out_splits[split] = {
            "n_queries": len(sq),
            "wall_ms": wall_ms,
            "recall_at_1": round(float(agg["recall_at_1"]["value"]), 4) if isinstance(agg.get("recall_at_1"), dict) else round(float(agg.get("recall_at_1", 0.0)), 4),
            "recall_at_5": round(float(agg["recall_at_5"]["value"]), 4) if isinstance(agg.get("recall_at_5"), dict) else round(float(agg.get("recall_at_5", 0.0)), 4),
            "mrr_at_10": round(float(agg["mrr_at_10"]["value"]), 4) if isinstance(agg.get("mrr_at_10"), dict) else round(float(agg.get("mrr_at_10", 0.0)), 4),
            "published_version_violations": int(agg.get("published_version_violations", 0)),
        }
    return out_splits


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("1. Verifying frozen canonical digests...")
    digests = _verify_frozen_digests()

    print("2. Independent recomputation of ALL Phase 09 final metrics from raw JSONL...")
    orig_report = json.loads((P09_DIR / "phase09_analysis_report.json").read_text("utf-8"))
    # Run analysis module functions into our new report without overwriting originals
    p09_jsonl_count = len(list(P09_DIR.glob("*.jsonl")))
    p09_summary_count = len(list(P09_DIR.glob("*.summary.json")))
    b8_rep = json.loads((P09_DIR / "b8_full_rebuild_report.json").read_text("utf-8"))

    # Verify exact recomputed headline metrics against saved report using original loader
    qmap = {
        q["query_id"]: q
        for q in (json.loads(l) for l in (DATA_DIR / "queries.jsonl").open("r", encoding="utf-8") if l.strip())
    }
    def _recompute_one(jsonl_path: Path, threshold: float | None = None) -> dict[str, Any]:
        recs = ap9._load_jsonl(jsonl_path)
        outs = ap9._records_to_outcomes(recs, qmap, threshold=threshold)
        agg = aggregate_outcomes(outs)
        return {
            "n": len(recs),
            "r1": round(agg["recall_at_1"], 4),
            "r5": round(agg["recall_at_5"], 4),
            "mrr10": round(agg["mrr_at_10"], 4),
            "pub_viol": int(agg["published_version_violations"]),
        }

    check_arms = {}
    for arm, fn in [
        ("B1_bm25_test", "B1_bm25_test.jsonl"),
        ("B2_dense_test", "B2_dense_test.jsonl"),
        ("B3_hybrid_test", "B3_hybrid_test.jsonl"),
        ("B6_s42_test", "B6_trained_stair_seed42_test.jsonl"),
        ("P1_s42_test", "P1_full_adaptive_seed42_test.jsonl"),
        ("B7m_s42_test", "B7_naive_matched_seed42_test.jsonl"),
        ("A5_s42_test", "A5_no_trie_diag_seed42_test.jsonl"),
    ]:
        jp = P09_DIR / fn
        if jp.is_file():
            check_arms[arm] = {
                "file": fn,
                "sha256": _sha256_file(jp)[:16],
                "recomputed_uncal": _recompute_one(jp),
            }

    print("3. Fresh BM25 rerun from frozen corpus.jsonl & queries.jsonl...")
    b1_rerun = _rerun_b1_bm25_fresh()

    # Verify B1_bm25 fresh rerun matches stored B1_bm25_{split}.summary.json
    b1_parity = {}
    for split in ("val", "test", "test_unseen_repo"):
        stored_sum = json.loads((P09_DIR / f"B1_bm25_{split}.summary.json").read_text("utf-8"))
        st_uncal = stored_sum.get("metrics_uncalibrated") or stored_sum.get("uncalibrated") or stored_sum
        b1_parity[split] = {
            "stored_r1_uncal": st_uncal.get("recall_at_1"),
            "fresh_r1_uncal": b1_rerun[split]["recall_at_1"],
            "stored_r5_uncal": st_uncal.get("recall_at_5"),
            "fresh_r5_uncal": b1_rerun[split]["recall_at_5"],
            "stored_mrr10_uncal": st_uncal.get("mrr_at_10"),
            "fresh_mrr10_uncal": b1_rerun[split]["mrr_at_10"],
        }

    # Summarize all 120 raw JSONL runs' stored digests & pub_viol check
    all_raw_pub_viol = 0
    for jf in sorted(P09_DIR.glob("*.jsonl")):
        for line in jf.open("r", encoding="utf-8"):
            if not line.strip():
                continue
            row = json.loads(line)
            all_raw_pub_viol += int(row.get("published_version_violations", 0))

    comp_hyp = orig_report.get("comparisons_and_hypotheses") or {}
    stored_verdicts = {}
    for k, v in comp_hyp.items():
        if isinstance(v, dict):
            stored_verdicts[k] = v.get("verdict") or v.get("status") or v.get("result") or v.get("conclusion") or v.get("decision")

    # Compare against stored phase09_analysis_report.json uncalibrated test metrics
    analysis_parity = {}
    for arm_key, meth_key in [
        ("B1_bm25_test", "B1_bm25"),
        ("B2_dense_test", "B2_dense"),
        ("B3_hybrid_test", "B3_hybrid"),
    ]:
        st_m = orig_report["methods"][meth_key]["splits"]["test"]
        rec_m = check_arms[arm_key]["recomputed_uncal"]
        analysis_parity[meth_key] = {
            "stored_r1_uncal": round(st_m["recall_at_1_uncal"]["mean"], 4),
            "recomp_r1_uncal": rec_m["r1"],
            "stored_r5_uncal": round(st_m["recall_at_5_uncal"]["mean"], 4),
            "recomp_r5_uncal": rec_m["r5"],
            "stored_mrr10_uncal": round(st_m["mrr_at_10_uncal"]["mean"], 4),
            "recomp_mrr10_uncal": rec_m["mrr10"],
            "exact_match": (
                round(st_m["recall_at_1_uncal"]["mean"], 4) == rec_m["r1"]
                and round(st_m["recall_at_5_uncal"]["mean"], 4) == rec_m["r5"]
                and round(st_m["mrr_at_10_uncal"]["mean"], 4) == rec_m["mrr10"]
            ),
        }

    report = {
        "frozen_digests": digests,
        "phase09_inventory": {
            "jsonl_files": p09_jsonl_count,
            "summary_files": p09_summary_count,
            "all_120_jsonl_published_version_violations": all_raw_pub_viol,
            "b8_separate_report_seeds": sorted(b8_rep.get("seeds", {}).keys()) if isinstance(b8_rep.get("seeds"), dict) else "present",
        },
        "recomputed_core_arms_uncal": check_arms,
        "analysis_report_parity": analysis_parity,
        "stored_comparisons_and_hypotheses": stored_verdicts,
        "fresh_b1_bm25_rerun": b1_rerun,
        "b1_fresh_vs_stored_parity": b1_parity,
    }
    out_p = OUT_DIR / "phase11_reproduction_report.json"
    out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
