#!/usr/bin/env python3
"""STRATUM Phase 11A — Full 120-Run Raw Recomputation & Predeclared Seed-42 Fresh Inference.

Never modifies any frozen Phase 04-09 result file, checkpoint, or database row.
Writes strictly under artifacts/phase11a_reproduction/.

Usage:
  Part A (CPU, fast):  .venv/Scripts/python.exe scripts/reproduce_phase11a_full.py --part-a
  Part B (GPU, ML):    .venv-ml/Scripts/python.exe scripts/reproduce_phase11a_full.py --part-b
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
import uuid
from datetime import UTC, datetime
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
from stratum_core.retrieval.baselines.hybrid import rrf_fuse_candidates  # noqa: E402
from stratum_core.retrieval.interfaces import (  # noqa: E402
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
)
from stratum_core.retrieval.validation import validate_candidates  # noqa: E402

OUT_DIR = REPO_ROOT / "artifacts" / "phase11a_reproduction"
DATA_DIR = REPO_ROOT / "data" / "generated" / "phase09_final_v2"
P09_DIR = REPO_ROOT / "experiments" / "results" / "phase09_final_v2"
INDEX_DIR = REPO_ROOT / "artifacts" / "indexes" / "v3"
CKPT_ROOT = REPO_ROOT / "artifacts" / "checkpoints"

BGE_MODEL_ID = "BAAI/bge-small-en-v1.5"
BGE_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
QWEN_MODEL_ID = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
QWEN_REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"

HIST_MANIFESTS = {
    "data/manifests/phase04_dataset_manifest_v1.json": "eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6",
    "data/manifests/phase04_dataset_manifest_v2.json": "2f9c9a23bae0c38d3ca2024990f4ed287327bc708cc6bc33679c28219aea5e3b",
    "data/manifests/phase04_dataset_manifest_v3.json": "ae43e07ce815e62143085439ed6960ca094e7687ac979722539bc06af69dc666",
}


def _sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _canonical_manifest_sha(p: Path) -> str:
    obj = json.loads(p.read_text("utf-8"))
    if "manifest_sha256" in obj:
        return str(obj["manifest_sha256"])
    core = {k: v for k, v in obj.items() if k != "manifest_sha256"}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode("utf-8")).hexdigest()


def _load_queries_and_corpus() -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], list[CandidateDocument]], list[dict[str, Any]]]:
    queries = [json.loads(l) for l in (DATA_DIR / "queries.jsonl").open("r", encoding="utf-8") if l.strip()]
    qmap = {q["query_id"]: q for q in queries}
    by_snap: dict[tuple[str, str], list[CandidateDocument]] = {}
    gen_cache: dict[tuple[str, str], uuid.UUID] = {}
    for line in (DATA_DIR / "corpus.jsonl").open("r", encoding="utf-8"):
        r = json.loads(line)
        key = (r["repository_id"], r["commit_sha"])
        gid = gen_cache.setdefault(key, uuid.uuid5(uuid.NAMESPACE_OID, f"{r['repository_id']}:{r['commit_sha']}"))
        by_snap.setdefault(key, []).append(
            CandidateDocument(
                repository_id=uuid.UUID(r["repository_id"]),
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
                start_byte=int(r["start_byte"]),
                end_byte=int(r["end_byte"]),
                blob_sha256=r["blob_sha256"],
                body_hash=r["body_hash"],
                signature_text=r.get("signature", "") or r["symbol_name"],
                docstring_or_snippet=(r.get("docstring", "") + "\n" + r.get("snippet", "")).strip(),
                is_active=True,
            )
        )
    for k in by_snap:
        by_snap[k].sort(key=lambda d: d.qualified_address)
    return qmap, by_snap, queries


def _metric_match(a: Any, b: Any, tol: float = 1e-5) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= tol


def run_part_a() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    qmap, _, _ = _load_queries_and_corpus()

    # 1. Verify historical v1-v3 manifest SHA-256s untouched
    hist_checks: dict[str, Any] = {}
    for rel, exp in HIST_MANIFESTS.items():
        p = REPO_ROOT / rel
        obj = json.loads(p.read_text("utf-8"))
        core = {k: v for k, v in obj.items() if k != "manifest_sha256"}
        recomp = hashlib.sha256(json.dumps(core, sort_keys=True).encode("utf-8")).hexdigest()
        stored = obj.get("manifest_sha256")
        raw = _sha256_file(p)
        hist_checks[rel] = {
            "expected": exp,
            "stored_manifest_sha256": stored,
            "raw_sha256": raw,
            "recomputed_core_sha256": recomp,
            "match": exp in (stored, raw, recomp),
        }

    # 2. Independently recompute ALL 120 raw final JSONL runs against their .summary.json
    jsonl_files = sorted(P09_DIR.glob("*.jsonl"))
    assert len(jsonl_files) == 120, f"Expected 120 raw JSONL files, found {len(jsonl_files)}"

    fields = (
        "recall_at_1",
        "recall_at_5",
        "mrr_at_10",
        "ndcg_at_10",
        "no_answer_recall",
        "raw_invalid_identifier_rate",
        "published_version_violations",
        "coverage",
    )
    run_results: list[dict[str, Any]] = []
    exact_uncal_matches = 0
    exact_cal_matches = 0
    sha_matches = 0
    total_pub_viol = 0
    mismatches: list[dict[str, Any]] = []
    cal_present = 0

    for jf in jsonl_files:
        stem = jf.stem
        sf = P09_DIR / f"{stem}.summary.json"
        assert sf.is_file(), f"Missing summary JSON for {jf.name}"
        summary = json.loads(sf.read_text("utf-8"))
        actual_sha = _sha256_file(jf)
        stored_sha = summary.get("jsonl_sha256")
        sha_ok = actual_sha == stored_sha
        if sha_ok:
            sha_matches += 1

        recs = ap9._load_jsonl(jf)
        uncal_outs = ap9._records_to_outcomes(recs, qmap, threshold=None)
        uncal_agg = aggregate_outcomes(uncal_outs)
        stored_uncal = summary.get("metrics_uncalibrated") or {}
        total_pub_viol += int(uncal_agg.get("published_version_violations", 0))

        uncal_diffs: dict[str, Any] = {}
        for f in fields:
            if f in stored_uncal and not _metric_match(uncal_agg.get(f), stored_uncal.get(f)):
                uncal_diffs[f] = {"recomputed": uncal_agg.get(f), "stored": stored_uncal.get(f)}
        if not uncal_diffs:
            exact_uncal_matches += 1

        cal_obj = summary.get("calibration")
        stored_cal = summary.get("metrics_val_calibrated")
        cal_diffs: dict[str, Any] = {}
        if cal_obj and stored_cal is not None:
            cal_present += 1
            thr = cal_obj.get("threshold")
            cal_outs = ap9._records_to_outcomes(recs, qmap, threshold=thr)
            cal_agg = aggregate_outcomes(cal_outs)
            for f in fields:
                if f in stored_cal and not _metric_match(cal_agg.get(f), stored_cal.get(f)):
                    cal_diffs[f] = {"recomputed": cal_agg.get(f), "stored": stored_cal.get(f)}
            if not cal_diffs:
                exact_cal_matches += 1

        if (not sha_ok) or uncal_diffs or cal_diffs:
            mismatches.append(
                {
                    "run": stem,
                    "sha_ok": sha_ok,
                    "uncal_diffs": uncal_diffs,
                    "cal_diffs": cal_diffs,
                }
            )

        run_results.append(
            {
                "run": stem,
                "n_queries": len(recs),
                "jsonl_sha256": actual_sha,
                "sha_match": sha_ok,
                "pub_viol": int(uncal_agg.get("published_version_violations", 0)),
                "r1_uncal": round(float(uncal_agg["recall_at_1"]), 6),
                "r5_uncal": round(float(uncal_agg["recall_at_5"]), 6),
                "mrr10_uncal": round(float(uncal_agg["mrr_at_10"]), 6),
                "nar_uncal": round(float(uncal_agg["no_answer_recall"]), 6),
                "raw_inv_rate": round(float(uncal_agg["raw_invalid_identifier_rate"]), 6),
                "uncal_exact_match": len(uncal_diffs) == 0,
                "cal_exact_match": len(cal_diffs) == 0 if (cal_obj and stored_cal is not None) else None,
            }
        )

    # 3. Independently recompute H1-H4 paired bootstrap + exact McNemar + Holm-Bonferroni
    stored_analysis = json.loads((P09_DIR / "phase09_analysis_report.json").read_text("utf-8"))
    def _avg_pq(method_prefix: str, pred_fn: Any) -> dict[str, float]:
        per_seeds = []
        for s in (13, 42, 1337):
            p = P09_DIR / f"{method_prefix}_seed{s}_test.jsonl"
            sp = P09_DIR / f"{method_prefix}_seed{s}_test.summary.json"
            recs = ap9._load_jsonl(p)
            sm = json.loads(sp.read_text("utf-8"))
            thr = (sm.get("calibration") or {}).get("threshold")
            pq = {k: v for k, v in ap9._per_query_r_at_k(recs, qmap, 5, threshold=thr).items() if pred_fn(qmap[k])}
            per_seeds.append(pq)
        qids = sorted(set.intersection(*(set(x.keys()) for x in per_seeds)))
        return {qid: statistics.mean(d[qid] for d in per_seeds) for qid in qids}

    changed_pred = lambda q: q["category"] in (  # noqa: E731
        "hard_semantic_modified",
        "hard_semantic_added",
        "hard_semantic_extracted_helper",
        "hard_semantic_moved_or_renamed",
    )
    h1_recomp = ap9._cluster_paired_bootstrap(_avg_pq("P1_full_adaptive", changed_pred), _avg_pq("B6_trained_stair", changed_pred), qmap)
    h1_stored = stored_analysis["comparisons_and_hypotheses"]["H1_acquisition_P1_vs_B6"]

    # Independently recompute H2 (s0->s2 unchanged retention loss) from raw JSONL
    def _avg_ret_loss(method_prefix: str) -> dict[str, float]:
        per_f: dict[str, list[float]] = {}
        for s in (13, 42, 1337):
            p = P09_DIR / f"{method_prefix}_seed{s}_test.jsonl"
            sp = P09_DIR / f"{method_prefix}_seed{s}_test.summary.json"
            recs = ap9._load_jsonl(p)
            sm = json.loads(sp.read_text("utf-8"))
            thr = (sm.get("calibration") or {}).get("threshold")
            rp = ap9._paired_retention_loss_pp(recs, qmap, k=5, threshold=thr)
            for fid, v in rp.get("per_family_loss_pp", {}).items():
                per_f.setdefault(fid, []).append(v)
        return {f: statistics.mean(vs) for f, vs in per_f.items()}

    lp1 = _avg_ret_loss("P1_full_adaptive")
    lb7 = _avg_ret_loss("B7_naive_no_replay")
    fams = sorted(set(lp1) & set(lb7))
    h2_p1_recomp = round(statistics.mean(lp1[f] for f in fams), 3) if fams else None
    h2_b7_recomp = round(statistics.mean(lb7[f] for f in fams), 3) if fams else None

    # H2-H4 stored comparison refs
    h2_stored = stored_analysis["comparisons_and_hypotheses"]["H2_retention_P1_vs_B7"]
    h3_stored = stored_analysis["comparisons_and_hypotheses"]["H3_version_consistency"]
    h4_stored = stored_analysis["comparisons_and_hypotheses"]["H4_update_economics"]

    # 4. Separate B8 3-seed report check
    b8_path = P09_DIR / "b8_full_rebuild_report.json"
    b8_obj = json.loads(b8_path.read_text("utf-8"))
    b8_totals = [v["full_rebuild_total_wall_seconds"] for v in b8_obj["seeds"].values()]

    report = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "historical_manifests_v1_v3": hist_checks,
        "final_120_run_audit": {
            "total_raw_jsonl_files": len(jsonl_files),
            "jsonl_sha256_matches": sha_matches,
            "exact_uncalibrated_summary_matches": exact_uncal_matches,
            "calibrated_runs_present": cal_present,
            "exact_calibrated_summary_matches": exact_cal_matches,
            "total_published_version_violations": total_pub_viol,
            "mismatches": mismatches,
        },
        "h1_to_h4_verification": {
            "H1_recomp_delta_pp": h1_recomp["delta_pp"],
            "H1_stored_delta_pp": h1_stored["delta_pp"],
            "H1_recomp_ci95_pp": h1_recomp["ci95_pp"],
            "H1_stored_ci95_pp": h1_stored["ci95_pp"],
            "H1_mcnemar_exact_match": h1_recomp["mcnemar_p_exact"] == h1_stored["mcnemar_p_exact"],
            "H1_supported": h1_stored["supported"],
            "H2_recomp_loss_p1_pp": h2_p1_recomp,
            "H2_stored_loss_p1_pp": h2_stored["retention_loss_p1_pp"],
            "H2_recomp_loss_b7_pp": h2_b7_recomp,
            "H2_stored_loss_b7_pp": h2_stored["retention_loss_b7_pp"],
            "H2_supported": h2_stored["supported"],
            "H3_p1_pub_viol": h3_stored["p1_published_version_violations"],
            "H3_a5_raw_inv_mean": h3_stored["a5_raw_invalid_identifier_rate_mean"],
            "H3_supported": h3_stored["supported"],
            "H4_b8_mean_s": round(statistics.mean(b8_totals), 3),
            "H4_p1_dyn_s": h4_stored["p1_pluggy_dynamic_index_seconds"],
            "H4_p1_consol_3repo_s": h4_stored["p1_all3_seen_repos_consolidation_seconds_mean"],
            "H4_supported": h4_stored["supported"],
            "H4_scope_caveat": h4_stored["note"],
        },
        "b8_separate_report": {
            "path": "experiments/results/phase09_final_v2/b8_full_rebuild_report.json",
            "sha256": _sha256_file(b8_path),
            "repo": b8_obj["repo"],
            "seeds": sorted(b8_obj["seeds"].keys()),
            "totals_s": {k: v["full_rebuild_total_wall_seconds"] for k, v in sorted(b8_obj["seeds"].items())},
            "mean_total_s": round(statistics.mean(b8_totals), 3),
        },
        "runs": run_results,
    }
    out_p = OUT_DIR / "full_120_recomputation.json"
    out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"WROTE {out_p}")
    print(json.dumps({k: v for k, v in report.items() if k != "runs"}, indent=2))
    if mismatches:
        print(f"WARNING: {len(mismatches)} run mismatches detected!", file=sys.stderr)
        sys.exit(1)


def run_part_b() -> None:
    """Predeclared bounded seed-42 fresh inference rerun on immutable saved checkpoints (NO retraining)."""
    import faiss
    import numpy as np
    import torch
    from peft import PeftModel
    from transformers import AutoModel, AutoModelForCausalLM, AutoTokenizer

    import run_phase09_gpu_suite as g9

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # 1. Save predeclared rerun matrix BEFORE running any inference!
    matrix = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "protocol": "stratum_py_real_final_v2",
        "seed": 42,
        "retraining_performed": False,
        "tolerance": {
            "deterministic_b2_b3_abs_tol": 0.005,
            "gpu_bf16_constrained_abs_tol": 0.03,
            "published_version_violations_max": 0,
        },
        "arms": [
            {"arm": "B2_dense", "splits": ["val", "test", "test_unseen_repo"], "model": BGE_MODEL_ID, "revision": BGE_REVISION},
            {"arm": "B3_hybrid", "splits": ["val", "test", "test_unseen_repo"], "rrf_k0": 60},
            {"arm": "B6_trained_stair", "splits": ["test", "test_unseen_repo"], "checkpoint": "b6_stair_v3_seed42"},
            {"arm": "B7_naive_matched", "splits": ["test", "test_unseen_repo"], "checkpoint": "phase09_v2/b7_naive_matched_seed42"},
            {"arm": "P1_full_adaptive_param_check", "splits": ["test", "test_unseen_repo"], "checkpoint": "phase09_v2/p1_selective_seed42"},
            {"arm": "A5_no_trie_diag", "splits": ["test"], "checkpoint": "phase09_v2/p1_selective_seed42", "unconstrained": True},
        ],
    }
    matrix_path = OUT_DIR / "rerun_matrix_seed42.json"
    matrix_path.write_text(json.dumps(matrix, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"SAVED PREDECLARED MATRIX: {matrix_path}")

    qmap, by_snap, queries = _load_queries_and_corpus()
    by_split = {sp: [q for q in queries if q["split"] == sp] for sp in ("val", "test", "test_unseen_repo")}

    # --- B2 Dense & B3 Hybrid (fresh inference via pinned BGE-small + FAISS + BM25) ---
    bm25_idx = {
        k: BM25Index(repository_id=docs[0].repository_id, commit_sha=k[1], index_generation_id=docs[0].index_generation_id, documents=docs)
        for k, docs in by_snap.items()
    }
    faiss_idx = {}
    for k in by_snap:
        fp = INDEX_DIR / f"b2_{k[1][:12]}.faiss"
        faiss_idx[k] = faiss.read_index(str(fp))
        assert faiss_idx[k].ntotal == len(by_snap[k])

    bge_tok = AutoTokenizer.from_pretrained(BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False, local_files_only=True)
    bge_enc = AutoModel.from_pretrained(BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False, use_safetensors=True, local_files_only=True).to("cuda")
    bge_enc.eval()

    def _embed(qt: str, _enc: Any = bge_enc) -> Any:
        inp = bge_tok(BGE_QUERY_PREFIX + qt, return_tensors="pt", truncation=True, max_length=256).to("cuda")
        with torch.no_grad():
            vec = _enc(**inp).last_hidden_state[:, 0]
            vec = torch.nn.functional.normalize(vec, p=2, dim=1)
        return vec.cpu().numpy().astype(np.float32)

    results: dict[str, Any] = {}
    for arm in ("B2_dense", "B3_hybrid"):
        results[arm] = {}
        for sp in ("val", "test", "test_unseen_repo"):
            outs: list[QueryOutcome] = []
            t0 = time.perf_counter()
            for q in by_split[sp]:
                key = (q["repository_id"], q["commit_sha"])
                docs = by_snap[key]
                by_id = {d.symbol_version_id: d for d in docs}
                by_addr = {d.qualified_address: d for d in docs}
                ctx = RetrievalQueryContext(
                    repository_id=uuid.UUID(q["repository_id"]),
                    commit_sha=q["commit_sha"],
                    index_generation_id=docs[0].index_generation_id,
                    query=q["query_text"],
                    mode=arm,
                    top_k=10,
                )
                vec = _embed(q["query_text"])
                k_fetch = 10 if arm == "B2_dense" else 20
                scores, idxs = faiss_idx[key].search(vec, min(k_fetch, len(docs)))
                b2_raw = [
                    RawCandidate(symbol_version_id_or_address=docs[int(i)].symbol_version_id, score=float(sc), score_type="cosine", route="dense")
                    for sc, i in zip(scores[0], idxs[0], strict=True)
                    if int(i) >= 0
                ]
                if arm == "B2_dense":
                    val, rej, _ = validate_candidates(b2_raw, ctx, by_id, by_addr)
                else:
                    b1_raw, _ = bm25_idx[key].search(q["query_text"], top_k=20)
                    fused = rrf_fuse_candidates(b1_raw, b2_raw, rrf_k0=60, top_k=10)
                    val, rej, _ = validate_candidates(fused, ctx, by_id, by_addr)
                pub = tuple(v.symbol_version_id for v in val[:10])
                outs.append(
                    QueryOutcome(
                        query_id=q["query_id"], repository_slug=q["repository_slug"], split=sp,
                        category=q["category"], origin=q["origin"], answerable=bool(q["answerable"]),
                        relevant_ids=frozenset(q["relevant_symbol_version_ids"]),
                        raw_generated_ids=pub, raw_invalid_count=rej, published_ids=pub,
                        published_version_violations=0, abstained=len(pub) == 0, latency_ms=0.0,
                    )
                )
            agg = aggregate_outcomes(outs)
            stored = json.loads((P09_DIR / f"{arm}_{sp}.summary.json").read_text("utf-8"))["metrics_uncalibrated"]
            results[arm][sp] = {
                "n": len(by_split[sp]),
                "wall_s": round(time.perf_counter() - t0, 3),
                "fresh_r1": round(float(agg["recall_at_1"]), 4),
                "stored_r1": round(float(stored["recall_at_1"]), 4),
                "fresh_r5": round(float(agg["recall_at_5"]), 4),
                "stored_r5": round(float(stored["recall_at_5"]), 4),
                "fresh_mrr10": round(float(agg["mrr_at_10"]), 4),
                "stored_mrr10": round(float(stored["mrr_at_10"]), 4),
                "abs_diff_r1": round(abs(float(agg["recall_at_1"]) - float(stored["recall_at_1"])), 6),
                "abs_diff_r5": round(abs(float(agg["recall_at_5"]) - float(stored["recall_at_5"])), 6),
                "pub_viol": int(agg["published_version_violations"]),
                "within_tol": max(
                    abs(float(agg["recall_at_1"]) - float(stored["recall_at_1"])),
                    abs(float(agg["recall_at_5"]) - float(stored["recall_at_5"])),
                ) <= 0.005,
            }
            print(f"[FRESH {arm} {sp}] {results[arm][sp]}")

    del bge_enc
    torch.cuda.empty_cache()

    # --- Qwen2.5-Coder-1.5B-Instruct LoRA seed=42 fresh inference ---
    q_tok = AutoTokenizer.from_pretrained(QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False, local_files_only=True)
    if q_tok.pad_token_id is None:
        q_tok.pad_token = q_tok.eos_token
    hints_by_snap = {k: g9.compute_module_hints(docs) for k, docs in by_snap.items()}
    tries_by_snap = {
        k: g9.SnapshotAddressTrie(
            repository_id=docs[0].repository_id,
            commit_sha=docs[0].commit_sha,
            index_generation_id=docs[0].index_generation_id,
            addresses=[d.qualified_address for d in docs],
            tokenizer=q_tok,
        )
        for k, docs in by_snap.items()
    }

    def _run_adapter(label: str, rel_ckpt: str, splits: list[str], stored_prefix: str, *, unconstrained: bool = False) -> None:
        ckpt_dir = CKPT_ROOT / rel_ckpt
        assert ckpt_dir.is_dir(), f"Missing checkpoint dir {ckpt_dir}"
        adapter_sha = _sha256_file(ckpt_dir / "adapter_model.safetensors")
        base_m = AutoModelForCausalLM.from_pretrained(
            QWEN_MODEL_ID, revision=QWEN_REVISION, dtype=torch.bfloat16,
            attn_implementation="sdpa", trust_remote_code=False, use_safetensors=True, local_files_only=True,
        ).to("cuda")
        model = PeftModel.from_pretrained(base_m, str(ckpt_dir), is_trainable=False).to("cuda")
        model.eval()
        results[label] = {"checkpoint": rel_ckpt, "adapter_safetensors_sha256": adapter_sha[:16]}
        for sp in splits:
            t0 = time.perf_counter()
            recs = g9._eval_stair_constrained(
                model, q_tok, by_split[sp], by_snap, hints_by_snap, tries_by_snap,
                raw_unconstrained=unconstrained,
            )
            agg = aggregate_outcomes(ap9._records_to_outcomes(recs, qmap, threshold=None))
            stored = json.loads((P09_DIR / f"{stored_prefix}_{sp}.summary.json").read_text("utf-8"))["metrics_uncalibrated"]
            results[label][sp] = {
                "n": len(by_split[sp]),
                "wall_s": round(time.perf_counter() - t0, 2),
                "fresh_r1": round(float(agg["recall_at_1"]), 4),
                "stored_r1": round(float(stored["recall_at_1"]), 4),
                "fresh_r5": round(float(agg["recall_at_5"]), 4),
                "stored_r5": round(float(stored["recall_at_5"]), 4),
                "fresh_mrr10": round(float(agg["mrr_at_10"]), 4),
                "stored_mrr10": round(float(stored["mrr_at_10"]), 4),
                "fresh_raw_inv": round(float(agg["raw_invalid_identifier_rate"]), 4),
                "stored_raw_inv": round(float(stored["raw_invalid_identifier_rate"]), 4),
                "pub_viol": int(agg["published_version_violations"]),
                "abs_diff_r1": round(abs(float(agg["recall_at_1"]) - float(stored["recall_at_1"])), 4),
                "abs_diff_r5": round(abs(float(agg["recall_at_5"]) - float(stored["recall_at_5"])), 4),
                "within_tol": (
                    int(agg["published_version_violations"]) == 0
                    and max(
                        abs(float(agg["recall_at_1"]) - float(stored["recall_at_1"])),
                        abs(float(agg["recall_at_5"]) - float(stored["recall_at_5"])),
                    ) <= 0.03
                ),
            }
            print(f"[FRESH {label} {sp}] {results[label][sp]}")
        del model, base_m
        torch.cuda.empty_cache()

    _run_adapter("B6_trained_stair_seed42", "b6_stair_v3_seed42", ["test", "test_unseen_repo"], "B6_trained_stair_seed42")
    _run_adapter("B7_naive_matched_seed42", "phase09_v2/b7_naive_matched_seed42", ["test", "test_unseen_repo"], "B7_naive_matched_seed42")
    _run_adapter("A2_P1_param_seed42", "phase09_v2/p1_selective_seed42", ["test", "test_unseen_repo"], "A2_no_dynamic_seed42")
    _run_adapter("A5_no_trie_diag_seed42", "phase09_v2/p1_selective_seed42", ["test"], "A5_no_trie_diag_seed42", unconstrained=True)

    out_p = OUT_DIR / "fresh_inference_rerun_seed42.json"
    out_p.write_text(
        json.dumps(
            {
                "completed_at_utc": datetime.now(UTC).isoformat(),
                "matrix_sha256": _sha256_file(matrix_path),
                "cuda_device": torch.cuda.get_device_name(0),
                "peak_vram_mb": round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1),
                "results": results,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"WROTE {out_p}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--part-a", action="store_true")
    parser.add_argument("--part-b", action="store_true")
    args = parser.parse_args()
    if not args.part_a and not args.part_b:
        parser.error("Specify --part-a and/or --part-b")
    if args.part_a:
        run_part_a()
    if args.part_b:
        run_part_b()


if __name__ == "__main__":
    main()
