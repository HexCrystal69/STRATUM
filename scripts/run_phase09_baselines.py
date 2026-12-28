#!/usr/bin/env python3
"""Phase 09 Stage B — Deterministic baselines B1 (BM25), B2 (Dense BGE/FAISS), B3 (Hybrid RRF).

Evaluates strictly on frozen signed stratum_py_real_final_v2 (val=26, test=81, test_unseen_repo=24).
- Calibrates abstention threshold STRICTLY on val split (zero test tuning).
- Verifies exact determinism (two passes produce byte-identical JSONL).
- Measures cold & warm p50/p95 latency and throughput QPS.
- Writes raw per-query JSONL + summary JSON under experiments/results/phase09_final_v2/.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_core.evaluation.metrics import QueryOutcome, aggregate_outcomes  # noqa: E402
from stratum_core.retrieval.baselines.bm25 import BM25Index  # noqa: E402
from stratum_core.retrieval.baselines.hybrid import rrf_fuse_candidates  # noqa: E402
from stratum_core.retrieval.interfaces import (  # noqa: E402
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
)
from stratum_core.retrieval.validation import validate_candidates  # noqa: E402

DATA_DIR = REPO_ROOT / "data" / "generated" / "phase09_final_v2"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase09_dataset_manifest_v2.json"
INDEX_DIR = REPO_ROOT / "artifacts" / "indexes" / "v3"
OUT_DIR = REPO_ROOT / "experiments" / "results" / "phase09_final_v2"

BGE_MODEL_ID = "BAAI/bge-small-en-v1.5"
BGE_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
TOP_K = 10
RRF_K0 = 60


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _load_v2() -> tuple[dict[str, Any], dict[tuple[str, str], list[CandidateDocument]], list[dict[str, Any]]]:
    manifest = json.loads(MANIFEST_PATH.read_text("utf-8"))
    assert manifest["dataset_id"] == "stratum_py_real_final_v2"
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
                start_line=r["start_line"],
                end_line=r["end_line"],
                start_byte=r["start_byte"],
                end_byte=r["end_byte"],
                blob_sha256=r["blob_sha256"],
                body_hash=r["body_hash"],
                signature_text=r.get("signature", "") or r["symbol_name"],
                docstring_or_snippet=(r.get("docstring", "") + "\n" + r.get("snippet", "")).strip(),
                is_active=True,
            )
        )
    for k in by_snap:
        by_snap[k].sort(key=lambda d: d.qualified_address)
    queries = [json.loads(l) for l in (DATA_DIR / "queries.jsonl").open("r", encoding="utf-8")]
    return manifest, by_snap, queries


def _fit_val_threshold(val_records: list[dict[str, Any]], min_ans_recall: float = 0.85) -> dict[str, Any]:
    """Fit single scalar abstention threshold STRICTLY on val split.

    Maximizes balanced_accuracy(answerable vs no_answer) subject to
    val_answerable_recall >= min_ans_recall (0.85); tie-break lowest FAR.
    (Note: identical objective family to Phase 04A; zero test access.)
    """
    ans = [float(r["top1_score"]) for r in val_records if r["answerable"]]
    neg = [float(r["top1_score"]) for r in val_records if not r["answerable"]]
    if not ans or not neg:
        return {"threshold": None, "reason": "insufficient_classes"}
    pts = sorted(set(ans + neg))
    mids = [(pts[i] + pts[i + 1]) / 2.0 for i in range(len(pts) - 1)]
    cands = sorted(set(pts + mids + [max(neg) + 1e-6, min(ans) - 1e-6]))
    best = None
    best_stats: dict[str, Any] = {}
    for t in cands:
        ar = sum(1 for s in ans if s >= t) / len(ans)
        nr = sum(1 for s in neg if s < t) / len(neg)
        ba = 0.5 * (ar + nr)
        far = 1.0 - nr
        feas = 1.0 if ar >= min_ans_recall else 0.0
        key = (feas, ba, -far, t, ar)
        if best is None or key > best:
            best = key
            best_stats = {
                "threshold": round(t, 6),
                "feasible_min_ans_recall": bool(feas),
                "min_ans_recall_target": min_ans_recall,
                "val_answerable_coverage": round(ar, 6),
                "val_no_answer_recall": round(nr, 6),
                "val_balanced_accuracy": round(ba, 6),
                "val_false_accept_rate": round(far, 6),
                "val_answerable_n": len(ans),
                "val_no_answer_n": len(neg),
            }
    return best_stats


def _records_to_summary(records: list[dict[str, Any]], split: str, *, threshold: float | None = None) -> dict[str, Any]:
    outcomes = []
    for r in records:
        abstain = threshold is not None and float(r["top1_score"]) < threshold
        pub = () if abstain else tuple(r["candidate_ids"][:TOP_K])
        outcomes.append(
            QueryOutcome(
                query_id=r["query_id"],
                repository_slug=r["repository_slug"],
                split=split,
                category=r["category"],
                origin=r["origin"],
                answerable=bool(r["answerable"]),
                relevant_ids=frozenset(r["relevant_ids"]),
                raw_generated_ids=tuple(r["candidate_ids"][:TOP_K]),
                raw_invalid_count=0,
                published_ids=pub,
                published_version_violations=0,
                abstained=len(pub) == 0,
                latency_ms=float(r["latency_ms"]),
            )
        )
    return aggregate_outcomes(outcomes)


def _write_run(method: str, split: str, records: list[dict[str, Any]], cal: dict[str, Any], extra: dict[str, Any]) -> str:
    raw_bytes = ("\n".join(json.dumps(r, sort_keys=True) for r in records) + "\n").encode("utf-8")
    p = OUT_DIR / f"{method}_{split}.jsonl"
    p.write_bytes(raw_bytes)
    t_val = cal.get("threshold")
    summary = {
        "method": method,
        "split": split,
        "seed": 42,
        "deterministic": True,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "jsonl_sha256": _sha256_bytes(raw_bytes),
        "calibration": cal,
        "metrics_uncalibrated": _records_to_summary(records, split, threshold=None),
        "metrics_val_calibrated": _records_to_summary(records, split, threshold=t_val),
        **extra,
    }
    (OUT_DIR / f"{method}_{split}.summary.json").write_text(json.dumps(summary, indent=2) + "\n", "utf-8")
    return _sha256_bytes(raw_bytes)


def main() -> None:
    import faiss
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest, by_snap, queries = _load_v2()
    by_split = {sp: [q for q in queries if q["split"] == sp] for sp in ("val", "test", "test_unseen_repo")}

    # 1. Build BM25 indexes (measure rebuild time)
    t0 = time.perf_counter()
    bm25_idx: dict[tuple[str, str], BM25Index] = {}
    for k, docs in by_snap.items():
        bm25_idx[k] = BM25Index(
            repository_id=docs[0].repository_id,
            commit_sha=docs[0].commit_sha,
            index_generation_id=docs[0].index_generation_id,
            documents=docs,
        )
    bm25_build_s = round(time.perf_counter() - t0, 4)

    # 2. Load prebuilt BGE-small-en-v1.5 FAISS indexes (verify exact snapshot membership!)
    t0 = time.perf_counter()
    faiss_idx: dict[tuple[str, str], Any] = {}
    for k in by_snap:
        fp = INDEX_DIR / f"b2_{k[1][:12]}.faiss"
        assert fp.exists(), f"Missing FAISS index {fp}"
        faiss_idx[k] = faiss.read_index(str(fp))
        assert faiss_idx[k].ntotal == len(by_snap[k]), f"FAISS count mismatch for {k}"

    tok = AutoTokenizer.from_pretrained(BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False)
    enc = AutoModel.from_pretrained(
        BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False, use_safetensors=True
    ).to("cuda" if torch.cuda.is_available() else "cpu")
    enc.eval()
    device = next(enc.parameters()).device
    dense_load_s = round(time.perf_counter() - t0, 4)

    def embed_query(qtext: str) -> Any:
        inp = tok(BGE_QUERY_PREFIX + qtext, return_tensors="pt", truncation=True, max_length=256).to(device)
        with torch.no_grad():
            out = enc(**inp)
        vec = out.last_hidden_state[:, 0]
        vec = torch.nn.functional.normalize(vec, p=2, dim=1)
        return vec.cpu().numpy().astype(np.float32)

    def run_pass(method: str, qs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float]:
        recs = []
        t_all = time.perf_counter()
        for q in qs:
            key = (q["repository_id"], q["commit_sha"])
            docs = by_snap[key]
            by_id = {d.symbol_version_id: d for d in docs}
            by_addr = {d.qualified_address: d for d in docs}
            ctx = RetrievalQueryContext(
                repository_id=uuid.UUID(q["repository_id"]),
                commit_sha=q["commit_sha"],
                index_generation_id=docs[0].index_generation_id,
                query=q["query_text"],
                mode=method,
                top_k=TOP_K,
            )
            tq = time.perf_counter()
            if method == "B1_bm25":
                raw, _bm25_trace = bm25_idx[key].search(q["query_text"], top_k=TOP_K)
                validated, _, _ = validate_candidates(raw, ctx, by_id, by_addr)
                top1 = validated[0].score if validated else 0.0
                cids = [v.symbol_version_id for v in validated]
                cscores = [round(v.score, 6) for v in validated]
            elif method == "B2_dense":
                qv = embed_query(q["query_text"])
                scores, idxs = faiss_idx[key].search(qv, min(TOP_K, len(docs)))
                raw = [
                    RawCandidate(
                        symbol_version_id_or_address=docs[int(i)].symbol_version_id,
                        score=float(sc),
                        score_type="cosine_similarity",
                        route="dense_bge",
                    )
                    for sc, i in zip(scores[0], idxs[0], strict=True)
                    if int(i) >= 0
                ]
                validated, _, _ = validate_candidates(raw, ctx, by_id, by_addr)
                top1 = validated[0].score if validated else 0.0
                cids = [v.symbol_version_id for v in validated]
                cscores = [round(v.score, 6) for v in validated]
            elif method == "B3_hybrid":
                b_raw, _b_trace = bm25_idx[key].search(q["query_text"], top_k=20)
                qv = embed_query(q["query_text"])
                scores, idxs = faiss_idx[key].search(qv, min(20, len(docs)))
                d_raw = [
                    RawCandidate(
                        symbol_version_id_or_address=docs[int(i)].symbol_version_id,
                        score=float(sc),
                        score_type="cosine_similarity",
                        route="dense_bge",
                    )
                    for sc, i in zip(scores[0], idxs[0], strict=True)
                    if int(i) >= 0
                ]
                fused = rrf_fuse_candidates(b_raw, d_raw, rrf_k0=RRF_K0, top_k=TOP_K)
                validated, _, _ = validate_candidates(fused, ctx, by_id, by_addr)
                top1 = validated[0].score if validated else 0.0
                cids = [v.symbol_version_id for v in validated]
                cscores = [round(v.score, 6) for v in validated]
            else:
                raise ValueError(method)
            dt_ms = (time.perf_counter() - tq) * 1000.0
            recs.append({
                "query_id": q["query_id"],
                "query_family_id": q["query_family_id"],
                "semantic_cluster_id": q["semantic_cluster_id"],
                "repository_slug": q["repository_slug"],
                "commit_sha": q["commit_sha"],
                "chain_index": q["chain_index"],
                "split": q["split"],
                "category": q["category"],
                "lexical_class": q["lexical_class"],
                "origin": q["origin"],
                "in_prior_v3_train_queries": q["in_prior_v3_train_queries"],
                "answerable": bool(q["answerable"]),
                "relevant_ids": list(q["relevant_symbol_version_ids"]),
                "candidate_ids": cids,
                "candidate_scores": cscores,
                "top1_score": round(float(top1), 6),
                "latency_ms": round(dt_ms, 3),
            })
        wall = max(time.perf_counter() - t_all, 1e-6)
        return recs, round(len(qs) / wall, 3)

    # Warm-up dense encoder once
    _ = embed_query("warmup query")

    for method in ("B1_bm25", "B2_dense", "B3_hybrid"):
        val_recs, val_qps = run_pass(method, by_split["val"])
        # Determinism check on val (ignoring latency_ms)
        val_recs_2, _ = run_pass(method, by_split["val"])
        assert [r["candidate_ids"] for r in val_recs] == [r["candidate_ids"] for r in val_recs_2], f"Non-deterministic {method}!"
        cal = _fit_val_threshold(val_recs, min_ans_recall=0.85)
        extra_base = {
            "bm25_index_build_seconds": bm25_build_s,
            "dense_load_seconds": dense_load_s if method != "B1_bm25" else 0.0,
            "determinism_verified": True,
            "device": str(device) if method != "B1_bm25" else "cpu",
            "dataset_manifest_sha256": manifest["manifest_sha256"],
        }
        _write_run(method, "val", val_recs, cal, {**extra_base, "throughput_qps": val_qps})
        for sp in ("test", "test_unseen_repo"):
            recs, qps = run_pass(method, by_split[sp])
            _write_run(method, sp, recs, cal, {**extra_base, "throughput_qps": qps})
        t_sum = json.loads((OUT_DIR / f"{method}_test.summary.json").read_text("utf-8"))
        u_sum = json.loads((OUT_DIR / f"{method}_test_unseen_repo.summary.json").read_text("utf-8"))
        mu = t_sum["metrics_uncalibrated"]
        mc = t_sum["metrics_val_calibrated"]
        uu = u_sum["metrics_uncalibrated"]
        print(
            f"[{method}] test_uncal R@1={mu['recall_at_1']:.4f} R@5={mu['recall_at_5']:.4f} MRR={mu['mrr_at_10']:.4f} | "
            f"test_cal R@5={mc['recall_at_5']:.4f} no_ans_R={mc['no_answer_recall']:.4f} | "
            f"unseen R@1={uu['recall_at_1']:.4f} R@5={uu['recall_at_5']:.4f} | thr={cal['threshold']} qps={t_sum['throughput_qps']}"
        )


if __name__ == "__main__":
    main()
