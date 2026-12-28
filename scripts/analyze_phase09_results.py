#!/usr/bin/env python3
"""Independent recomputation, cluster-paired bootstrap CIs, and H1-H4 analysis for Phase 09 v2.

Reads ONLY raw per-query JSONL predictions + frozen human-signed
data/generated/phase09_final_v2/queries.jsonl (plus B8/dynamic timing JSONs).
Never modifies any prediction file or threshold.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_core.evaluation.metrics import QueryOutcome, aggregate_outcomes  # noqa: E402

DATA_DIR = REPO_ROOT / "data" / "generated" / "phase09_final_v2"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase09_dataset_manifest_v2.json"
SIGNED_PATH = REPO_ROOT / "data" / "manifests" / "phase09_human_review_signed_v2.json"
RES_DIR = REPO_ROOT / "experiments" / "results" / "phase09_final_v2"

SEEDS = [13, 42, 1337]
BOOT_SEED = 2026
BOOT_ITERS = 10000
ALPHA = 0.05


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(l) for l in path.open("r", encoding="utf-8") if l.strip()]


def _mean_std(vals: list[float]) -> dict[str, float]:
    if not vals:
        return {"mean": 0.0, "std": 0.0, "n": 0}
    return {
        "mean": round(statistics.mean(vals), 6),
        "std": round(statistics.stdev(vals), 6) if len(vals) > 1 else 0.0,
        "n": len(vals),
    }


def _records_to_outcomes(recs: list[dict[str, Any]], qmap: dict[str, dict[str, Any]], *, threshold: float | None = None) -> list[QueryOutcome]:
    outs: list[QueryOutcome] = []
    for r in recs:
        q = qmap[r["query_id"]]
        abstain = bool(r.get("abstained", False)) or (threshold is not None and float(r["top1_score"]) < threshold)
        pub = () if abstain else tuple(r["candidate_ids"][:10])
        outs.append(
            QueryOutcome(
                query_id=q["query_id"],
                repository_slug=q["repository_slug"],
                split=q["split"],
                category=q["category"],
                origin=q["origin"],
                answerable=bool(q["answerable"]),
                relevant_ids=frozenset(q["relevant_symbol_version_ids"]),
                raw_generated_ids=tuple(r.get("raw_generated_ids", r["candidate_ids"])[:10]),
                raw_invalid_count=int(r.get("raw_invalid_count", 0)),
                published_ids=pub,
                published_version_violations=int(r.get("published_version_violations", 0)),
                abstained=len(pub) == 0,
                latency_ms=float(r["latency_ms"]),
            )
        )
    return outs


def _per_query_r_at_k(recs: list[dict[str, Any]], qmap: dict[str, dict[str, Any]], k: int, *, threshold: float | None = None) -> dict[str, float]:
    out: dict[str, float] = {}
    for r in recs:
        q = qmap[r["query_id"]]
        if not q["answerable"]:
            continue
        abstain = bool(r.get("abstained", False)) or (threshold is not None and float(r["top1_score"]) < threshold)
        pub = [] if abstain else list(r["candidate_ids"][:k])
        rel = set(q["relevant_symbol_version_ids"])
        out[q["query_id"]] = 1.0 if (rel and any(x in rel for x in pub)) else 0.0
    return out


def _cluster_paired_bootstrap(
    scores_a: dict[str, float],
    scores_b: dict[str, float],
    qmap: dict[str, dict[str, Any]],
    *,
    seed: int = BOOT_SEED,
    iters: int = BOOT_ITERS,
) -> dict[str, Any]:
    """Paired cluster bootstrap on (A - B) grouped by semantic_cluster_id."""
    qids = sorted(set(scores_a) & set(scores_b))
    if not qids:
        return {"n_queries": 0, "n_clusters": 0, "delta_mean": None, "ci95": [None, None], "p_two_sided": None}
    by_cl: dict[str, list[float]] = defaultdict(list)
    diffs = []
    for qid in qids:
        d = float(scores_a[qid]) - float(scores_b[qid])
        by_cl[qmap[qid]["semantic_cluster_id"]].append(d)
        diffs.append(d)
    clusters = sorted(by_cl.keys())
    cl_means = [statistics.mean(by_cl[c]) for c in clusters]
    cl_sizes = [len(by_cl[c]) for c in clusters]
    obs_delta = sum(diffs) / len(diffs)

    rng = random.Random(seed)
    boot_vals: list[float] = []
    m = len(clusters)
    for _ in range(iters):
        num = 0.0
        den = 0
        for _j in range(m):
            idx = rng.randrange(m)
            num += cl_means[idx] * cl_sizes[idx]
            den += cl_sizes[idx]
        boot_vals.append(num / max(den, 1))
    boot_vals.sort()
    lo = boot_vals[int(0.025 * iters)]
    hi = boot_vals[int(0.975 * iters)]
    # Two-sided sign-flip / bootstrap null p approximation
    p_le = sum(1 for v in boot_vals if v <= 0.0) / iters
    p_ge = sum(1 for v in boot_vals if v >= 0.0) / iters
    p_two = min(1.0, 2.0 * min(p_le, p_ge))

    # Exact McNemar on binary discordant pairs (if values are 0/1)
    n01 = sum(1 for qid in qids if scores_a[qid] > scores_b[qid])
    n10 = sum(1 for qid in qids if scores_a[qid] < scores_b[qid])
    n_disc = n01 + n10
    mcnemar_p: float | None = None
    if n_disc > 0:
        # Exact binomial two-sided test
        k_min = min(n01, n10)
        cdf = sum(math.comb(n_disc, k) for k in range(k_min + 1)) * (0.5 ** n_disc)
        mcnemar_p = min(1.0, 2.0 * cdf)
    else:
        mcnemar_p = 1.0

    return {
        "n_queries": len(qids),
        "n_clusters": m,
        "delta_mean": round(obs_delta, 6),
        "delta_pp": round(obs_delta * 100.0, 3),
        "ci95": [round(lo, 6), round(hi, 6)],
        "ci95_pp": [round(lo * 100.0, 3), round(hi * 100.0, 3)],
        "bootstrap_p_two_sided": round(p_two, 6),
        "mcnemar_wins_a": n01,
        "mcnemar_wins_b": n10,
        "mcnemar_p_exact": round(mcnemar_p, 6),
    }


def _holm_bonferroni(pvals: dict[str, float]) -> dict[str, dict[str, Any]]:
    ordered = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(ordered)
    out: dict[str, dict[str, Any]] = {}
    running_max = 0.0
    for i, (name, p) in enumerate(ordered):
        adj = min(1.0, p * (m - i))
        running_max = max(running_max, adj)
        out[name] = {"raw_p": round(p, 6), "holm_adjusted_p": round(running_max, 6), "reject_005": running_max < ALPHA}
    return out


def _no_answer_breakdown(recs: list[dict[str, Any]], qmap: dict[str, dict[str, Any]], *, threshold: float | None = None) -> dict[str, Any]:
    by_kind: dict[str, list[bool]] = defaultdict(list)
    for r in recs:
        q = qmap[r["query_id"]]
        if q["answerable"]:
            continue
        abstain = bool(r.get("abstained", False)) or (threshold is not None and float(r["top1_score"]) < threshold)
        by_kind[q["lexical_class"]].append(abstain)
    return {
        k: {"n": len(v), "abstained": sum(v), "recall": round(sum(v) / len(v), 6)}
        for k, v in sorted(by_kind.items())
    }


def _category_breakdown(recs: list[dict[str, Any]], qmap: dict[str, dict[str, Any]], *, threshold: float | None = None) -> dict[str, Any]:
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in recs:
        by_cat[qmap[r["query_id"]]["category"]].append(r)
    out: dict[str, Any] = {}
    for cat, items in sorted(by_cat.items()):
        outs = _records_to_outcomes(items, qmap, threshold=threshold)
        m = aggregate_outcomes(outs)
        out[cat] = {
            "n": len(items),
            "r1": m["recall_at_1"],
            "r5": m["recall_at_5"],
            "mrr10": m["mrr_at_10"],
            "no_answer_recall": m["no_answer_recall"],
            "raw_invalid_rate": m["raw_invalid_identifier_rate"],
        }
    return out


def _paired_retention_loss_pp(recs: list[dict[str, Any]], qmap: dict[str, dict[str, Any]], *, k: int = 5, threshold: float | None = None) -> dict[str, Any]:
    """Compute exact matched s0 -> s2 retention loss (R@k(s0) - R@k(s2)) in percentage points."""
    pairs: dict[str, dict[int, float]] = defaultdict(dict)
    for r in recs:
        q = qmap[r["query_id"]]
        if q["category"] in ("hard_semantic_unchanged_s0", "hard_semantic_unchanged_s2"):
            abstain = bool(r.get("abstained", False)) or (threshold is not None and float(r["top1_score"]) < threshold)
            pub = [] if abstain else list(r["candidate_ids"][:k])
            rel = set(q["relevant_symbol_version_ids"])
            pairs[q["query_family_id"]][q["chain_index"]] = 1.0 if any(x in rel for x in pub) else 0.0
    s0s, s2s = [], []
    losses = {}
    for fid, m in sorted(pairs.items()):
        if 0 in m and 2 in m:
            s0s.append(m[0])
            s2s.append(m[2])
            losses[fid] = (m[0] - m[2]) * 100.0
    if not s0s:
        return {"n_pairs": 0, "r_s0": None, "r_s2": None, "loss_pp": None}
    return {
        "n_pairs": len(s0s),
        "r_s0": round(statistics.mean(s0s), 6),
        "r_s2": round(statistics.mean(s2s), 6),
        "loss_pp": round((statistics.mean(s0s) - statistics.mean(s2s)) * 100.0, 3),
        "per_family_loss_pp": losses,
    }


def _load_run(run_key: str, split: str) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
    jp = RES_DIR / f"{run_key}_{split}.jsonl"
    sp = RES_DIR / f"{run_key}_{split}.summary.json"
    if not jp.exists() or not sp.exists():
        return None
    return _load_jsonl(jp), json.loads(sp.read_text("utf-8"))


def main() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text("utf-8"))
    signed = json.loads(SIGNED_PATH.read_text("utf-8"))
    assert signed["status"] == "human_reviewed_approved"
    queries = _load_jsonl(DATA_DIR / "queries.jsonl")
    qmap = {q["query_id"]: q for q in queries}

    method_specs: list[tuple[str, str, bool]] = [
        ("B1_bm25", "B1_bm25", True),
        ("B2_dense", "B2_dense", True),
        ("B3_hybrid", "B3_hybrid", True),
        ("B4_dsi_strict", "B4_dsi_strict", False),
        ("B4_dsi_lineage", "B4_dsi_lineage", False),
        ("B5_zero_shot", "B5_zero_shot", True),
        ("B6_trained_stair", "B6_trained_stair", False),
        ("B6_raw_beam5_diag", "B6_raw_beam5_diag", False),
        ("B7_naive_no_replay", "B7_naive_no_replay", False),
        ("B7_naive_matched", "B7_naive_matched", False),
        ("P1_full_adaptive", "P1_full_adaptive", False),
        ("A1_no_structure", "A1_no_structure", False),
        ("A2_no_dynamic", "A2_no_dynamic", False),
        ("A3_fixed_router", "A3_fixed_router", False),
        ("A4_no_replay", "A4_no_replay", False),
        ("A5_no_trie_diag", "A5_no_trie_diag", False),
    ]

    report: dict[str, Any] = {
        "dataset_id": manifest["dataset_id"],
        "manifest_sha256": manifest["manifest_sha256"],
        "signed_review_sha256": hashlib.sha256(SIGNED_PATH.read_bytes()).hexdigest(),
        "bootstrap": {"seed": BOOT_SEED, "iterations": BOOT_ITERS, "ci": 0.95, "cluster_unit": "semantic_cluster_id"},
        "methods": {},
        "comparisons_and_hypotheses": {},
        "prior_train_symbol_disjoint": {},
        "economics": {},
    }

    # Cache per-seed records for paired bootstrap on test split
    test_recs_by_method: dict[str, dict[int, tuple[list[dict[str, Any]], float | None]]] = defaultdict(dict)

    for label, prefix, is_det in method_specs:
        seed_list = [42] if is_det else SEEDS
        per_split_agg: dict[str, Any] = {}
        found_seeds: list[int] = []
        for sp in ("val", "test", "test_unseen_repo"):
            r1s, r5s, mrrs, ndcgs, nar_s, inv_s, viol_s, cov_s, lat_p50s, lat_p95s = [], [], [], [], [], [], [], [], [], []
            r1_uncal, r5_uncal, mrr_uncal = [], [], []
            disjoint_r1, disjoint_r5, disjoint_mrr = [], [], []
            ret_losses = []
            last_cat_bd: dict[str, Any] = {}
            last_na_bd: dict[str, Any] = {}
            for s in seed_list:
                rk = prefix if is_det else f"{prefix}_seed{s}"
                loaded = _load_run(rk, sp)
                if loaded is None:
                    continue
                recs, sm = loaded
                if sp == "test":
                    found_seeds.append(s)
                cal = sm.get("calibration") or {}
                thr = cal.get("threshold") if label not in ("P1_full_adaptive", "A3_fixed_router", "A4_no_replay", "B4_dsi_strict", "B4_dsi_lineage", "A5_no_trie_diag", "B6_raw_beam5_diag") else None
                if sp == "test":
                    test_recs_by_method[label][s] = (recs, thr)
                mu = aggregate_outcomes(_records_to_outcomes(recs, qmap, threshold=None))
                mc = aggregate_outcomes(_records_to_outcomes(recs, qmap, threshold=thr))
                r1_uncal.append(float(mu["recall_at_1"] or 0.0))
                r5_uncal.append(float(mu["recall_at_5"] or 0.0))
                mrr_uncal.append(float(mu["mrr_at_10"] or 0.0))
                r1s.append(float(mc["recall_at_1"] or 0.0))
                r5s.append(float(mc["recall_at_5"] or 0.0))
                mrrs.append(float(mc["mrr_at_10"] or 0.0))
                ndcgs.append(float(mc["ndcg_at_10"] or 0.0))
                nar_s.append(float(mc["no_answer_recall"] or 0.0))
                # True per-query top-1 invalid rate (avoids 5x beam-width denominator dilution)
                t1_inv = sum(1 for r in recs if int(r.get("raw_invalid_count", 0)) > 0) / max(1, len(recs))
                inv_s.append(t1_inv)
                viol_s.append(int(mc["published_version_violations"] or 0))
                cov_s.append(float(mc["coverage"] or 0.0))
                lat_p50s.append(float(mc["latency_p50_ms"] or 0.0))
                lat_p95s.append(float(mc["latency_p95_ms"] or 0.0))
                # Prior-train-symbol-disjoint subset
                dj_recs = [r for r in recs if not qmap[r["query_id"]]["in_prior_v3_train_queries"]]
                mdj = aggregate_outcomes(_records_to_outcomes(dj_recs, qmap, threshold=thr))
                disjoint_r1.append(float(mdj["recall_at_1"] or 0.0))
                disjoint_r5.append(float(mdj["recall_at_5"] or 0.0))
                disjoint_mrr.append(float(mdj["mrr_at_10"] or 0.0))
                if sp == "test":
                    rp = _paired_retention_loss_pp(recs, qmap, k=5, threshold=thr)
                    if rp["loss_pp"] is not None:
                        ret_losses.append(rp["loss_pp"])
                    last_cat_bd = _category_breakdown(recs, qmap, threshold=thr)
                    last_na_bd = _no_answer_breakdown(recs, qmap, threshold=thr)
            if not r1s:
                continue
            per_split_agg[sp] = {
                "recall_at_1": _mean_std(r1s),
                "recall_at_5": _mean_std(r5s),
                "mrr_at_10": _mean_std(mrrs),
                "ndcg_at_10": _mean_std(ndcgs),
                "recall_at_1_uncal": _mean_std(r1_uncal),
                "recall_at_5_uncal": _mean_std(r5_uncal),
                "mrr_at_10_uncal": _mean_std(mrr_uncal),
                "no_answer_recall": _mean_std(nar_s),
                "raw_invalid_identifier_rate": _mean_std(inv_s),
                "raw_invalid_rate_definition": "fraction_of_queries_whose_top1_raw_output_is_invalid_for_snapshot",
                "published_version_violations_max": max(viol_s),
                "coverage": _mean_std(cov_s),
                "latency_p50_ms": _mean_std(lat_p50s),
                "latency_p95_ms": _mean_std(lat_p95s),
                "disjoint_r1": _mean_std(disjoint_r1),
                "disjoint_r5": _mean_std(disjoint_r5),
                "disjoint_mrr10": _mean_std(disjoint_mrr),
            }
            if sp == "test":
                per_split_agg[sp]["paired_retention_loss_r5_pp"] = _mean_std(ret_losses)
                per_split_agg[sp]["categories_last_seed"] = last_cat_bd
                per_split_agg[sp]["no_answer_by_class_last_seed"] = last_na_bd
        if per_split_agg:
            report["methods"][label] = {"deterministic": is_det, "seeds_found": sorted(set(found_seeds)), "splits": per_split_agg}

    # Build averaged per-query Recall@5 scores across available seeds for primary paired comparisons
    def _avg_pq(method: str, subset_pred) -> dict[str, float]:
        per_q: dict[str, list[float]] = defaultdict(list)
        for _s, (recs, thr) in test_recs_by_method.get(method, {}).items():
            scores = _per_query_r_at_k(recs, qmap, 5, threshold=thr)
            for qid, val in scores.items():
                if subset_pred(qmap[qid]):
                    per_q[qid].append(val)
        return {qid: statistics.mean(vs) for qid, vs in per_q.items()}

    def _avg_ret_loss_by_fam(method: str) -> dict[str, float]:
        per_f: dict[str, list[float]] = defaultdict(list)
        for _s, (recs, thr) in test_recs_by_method.get(method, {}).items():
            rp = _paired_retention_loss_pp(recs, qmap, k=5, threshold=thr)
            for fid, v in rp.get("per_family_loss_pp", {}).items():
                per_f[fid].append(v)
        return {f: statistics.mean(vs) for f, vs in per_f.items()}

    changed_pred = lambda q: q["category"] in ("hard_semantic_modified", "hard_semantic_added", "hard_semantic_extracted_helper", "hard_semantic_moved_or_renamed")
    all_ans_pred = lambda q: q["answerable"]

    pvals: dict[str, float] = {}
    h_out: dict[str, Any] = {}

    # H1: P1_full_adaptive vs B6_trained_stair on changed_symbols_test (Recall@5 > +10.0 pp AND CI95 low > 0)
    if "P1_full_adaptive" in test_recs_by_method and "B6_trained_stair" in test_recs_by_method:
        h1 = _cluster_paired_bootstrap(_avg_pq("P1_full_adaptive", changed_pred), _avg_pq("B6_trained_stair", changed_pred), qmap)
        h1["frozen_rule"] = "delta_pp > 10.0 AND paired_ci95_low > 0.0"
        h1["supported"] = bool(h1["delta_pp"] is not None and h1["delta_pp"] > 10.0 and h1["ci95"][0] > 0.0)
        h_out["H1_acquisition_P1_vs_B6"] = h1
        pvals["H1_acquisition_P1_vs_B6"] = h1["bootstrap_p_two_sided"]

        # Bonus overall test R@5 comparison
        ov = _cluster_paired_bootstrap(_avg_pq("P1_full_adaptive", all_ans_pred), _avg_pq("B6_trained_stair", all_ans_pred), qmap)
        h_out["overall_test_P1_vs_B6_r5"] = ov
        pvals["overall_test_P1_vs_B6_r5"] = ov["bootstrap_p_two_sided"]

    # H2: P1_full_adaptive vs B7_naive_no_replay on unchanged_symbols_test retention loss
    if "P1_full_adaptive" in test_recs_by_method and "B7_naive_no_replay" in test_recs_by_method:
        lp1 = _avg_ret_loss_by_fam("P1_full_adaptive")
        lb7 = _avg_ret_loss_by_fam("B7_naive_no_replay")
        fams = sorted(set(lp1) & set(lb7))
        if fams:
            p1_m = statistics.mean(lp1[f] for f in fams)
            b7_m = statistics.mean(lb7[f] for f in fams)
            rng = random.Random(BOOT_SEED)
            diffs = [lp1[f] - lb7[f] for f in fams]
            bvals = sorted([statistics.mean(rng.choice(diffs) for _ in fams) for _ in range(BOOT_ITERS)])
            lo, hi = bvals[int(0.025 * BOOT_ITERS)], bvals[int(0.975 * BOOT_ITERS)]
            p_two = min(1.0, 2.0 * min(sum(1 for v in bvals if v <= 0.0) / BOOT_ITERS, sum(1 for v in bvals if v >= 0.0) / BOOT_ITERS))
            h2 = {
                "n_pairs": len(fams),
                "retention_loss_p1_pp": round(p1_m, 3),
                "retention_loss_b7_pp": round(b7_m, 3),
                "delta_p1_minus_b7_pp": round(p1_m - b7_m, 3),
                "ci95_pp": [round(lo, 3), round(hi, 3)],
                "bootstrap_p_two_sided": round(p_two, 6),
                "frozen_rule": "loss_p1 < loss_b7 AND ci95 excludes 0 AND loss_p1 <= 2.0",
                "supported": bool(p1_m < b7_m and (hi < 0.0 or lo > 0.0) and p1_m <= 2.0),
            }
            h_out["H2_retention_P1_vs_B7"] = h2
            pvals["H2_retention_P1_vs_B7"] = h2["bootstrap_p_two_sided"]

    # H3: P1_published_vs_A5_raw version consistency
    if "P1_full_adaptive" in report["methods"] and "A5_no_trie_diag" in report["methods"]:
        p1_viol = report["methods"]["P1_full_adaptive"]["splits"]["test"]["published_version_violations_max"]
        a5_inv = report["methods"]["A5_no_trie_diag"]["splits"]["test"]["raw_invalid_identifier_rate"]["mean"]
        h_out["H3_version_consistency"] = {
            "p1_published_version_violations": p1_viol,
            "a5_raw_invalid_identifier_rate_mean": a5_inv,
            "frozen_rule": "published_version_violations == 0",
            "supported": p1_viol == 0,
        }

    # Ablation paired deltas vs P1_full_adaptive (overall answerable test R@5)
    for abl in ("A1_no_structure", "A2_no_dynamic", "A3_fixed_router", "A4_no_replay"):
        if "P1_full_adaptive" in test_recs_by_method and abl in test_recs_by_method:
            comp = _cluster_paired_bootstrap(_avg_pq("P1_full_adaptive", all_ans_pred), _avg_pq(abl, all_ans_pred), qmap)
            h_out[f"ablation_P1_vs_{abl}_r5"] = comp
            pvals[f"ablation_P1_vs_{abl}_r5"] = comp["bootstrap_p_two_sided"]

    # Also P1 vs B1_bm25 & B3_hybrid for scientific honesty
    for base_m in ("B1_bm25", "B2_dense", "B3_hybrid"):
        if "P1_full_adaptive" in test_recs_by_method and base_m in test_recs_by_method:
            comp = _cluster_paired_bootstrap(_avg_pq("P1_full_adaptive", all_ans_pred), _avg_pq(base_m, all_ans_pred), qmap)
            h_out[f"baseline_P1_vs_{base_m}_r5"] = comp
            pvals[f"baseline_P1_vs_{base_m}_r5"] = comp["bootstrap_p_two_sided"]

    # H4: Update economics (P1 vs B8 cand-03 pluggy)
    b8_path = RES_DIR / "b8_full_rebuild_report.json"
    dyn_t_path = RES_DIR / "dynamic_memory_timings.json"
    if b8_path.exists() and dyn_t_path.exists():
        b8 = json.loads(b8_path.read_text("utf-8"))
        dt = json.loads(dyn_t_path.read_text("utf-8"))
        b8_totals = [v["full_rebuild_total_wall_seconds"] for v in b8["seeds"].values()]
        b8_mean_s = statistics.mean(b8_totals) if b8_totals else 0.0
        pluggy_dyn_s = float(dt["pytest-dev/pluggy"]["s2_ms"]) / 1000.0
        p1_train_s = []
        for s in SEEDS:
            loaded = _load_run(f"P1_full_adaptive_seed{s}", "test")
            if loaded:
                p1_train_s.append(float(loaded[1].get("train_wall_seconds", 0.0)))
        cons_mean_s = statistics.mean(p1_train_s) if p1_train_s else 0.0
        h4 = {
            "b8_pluggy_full_rebuild_seconds_mean": round(b8_mean_s, 3),
            "b8_pluggy_full_rebuild_seconds_per_seed": {k: v["full_rebuild_total_wall_seconds"] for k, v in b8["seeds"].items()},
            "p1_pluggy_dynamic_index_seconds": round(pluggy_dyn_s, 6),
            "p1_all3_seen_repos_consolidation_seconds_mean": round(cons_mean_s, 3),
            "dyn_ratio_of_b8": round(pluggy_dyn_s / b8_mean_s, 6) if b8_mean_s else None,
            "consolidation_ratio_of_b8": round(cons_mean_s / b8_mean_s, 4) if b8_mean_s else None,
            "frozen_rule": "dynamic_index_time < 0.05 * full_retrain_time AND consolidation_time < 0.35 * full_retrain_time",
            "supported": bool(b8_mean_s > 0 and pluggy_dyn_s < 0.05 * b8_mean_s and cons_mean_s < 0.35 * b8_mean_s),
            "note": "Conservative comparison: P1 consolidation_time covers ALL 3 seen repos (click+httpx+pluggy s0->s1 + 120 replay), whereas B8 covers cand-03 pluggy alone.",
        }
        h_out["H4_update_economics"] = h4
        report["economics"] = {"b8": b8, "dynamic_timings": dt}

    report["comparisons_and_hypotheses"] = h_out
    report["holm_bonferroni"] = _holm_bonferroni(pvals)

    out_path = RES_DIR / "phase09_analysis_report.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    print(f"WRITTEN: {out_path}")
    print("\n=== MAIN TEST SUMMARY (n=81; R@1 / R@5 / MRR@10 / NoAnsR / RawInv / Viol) ===")
    for label, m in report["methods"].items():
        ts = m["splits"].get("test")
        if not ts:
            continue
        print(
            f"  {label:20s} {'det' if m['deterministic'] else '3sd'} | "
            f"R@1={ts['recall_at_1']['mean']:.4f}±{ts['recall_at_1']['std']:.4f} | "
            f"R@5={ts['recall_at_5']['mean']:.4f}±{ts['recall_at_5']['std']:.4f} | "
            f"MRR={ts['mrr_at_10']['mean']:.4f} | NAR={ts['no_answer_recall']['mean']:.4f} | "
            f"Inv={ts['raw_invalid_identifier_rate']['mean']:.3f} | Viol={ts['published_version_violations_max']} | "
            f"DisjR5={ts['disjoint_r5']['mean']:.4f}"
        )
    print("\n=== HYPOTHESES ===")
    for k, v in h_out.items():
        if k.startswith("H"):
            print(f"  {k}: supported={v.get('supported')} -> {json.dumps({kk: vv for kk, vv in v.items() if kk != 'per_family_loss_pp'})}")


if __name__ == "__main__":
    main()
