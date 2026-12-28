"""STRATUM Phase 04A — Reproducible v2 Evaluation Runner (B1–B5, val-only calibration, 3-seed B4).

Preserves ALL v1 files & 15 DB runs completely untouched.
Writes strictly to experiments/results/phase04_baselines_v3/.

Key scientific additions vs. v1 runner:
  - Determinism verification for B1 (bm25), B2 (dense), B3 (hybrid).
  - Pre-declared val-only abstention threshold calibration (objective from addendum p04a).
  - Both uncalibrated and val-calibrated abstention metrics reported honestly.
  - B5 context-cap exposure audit (in_top120 vs out_top120; zero label-aware pruning).
  - B4 stochastic seeds [13, 42, 1337] (per frozen stratum_eval_v1.yaml) with:
      * variant A: 'dsi_strict_v1_compat' (seed 42; commit-specific symbol_version_id)
      * variant B: 'dsi_lineage_indexed' (ALL 3 seeds [13, 42, 1337]; indexes ALL active
        symbols of pre-cutoff train commit snapshots via opaque DOC_XXXXX IDs, zero val/test
        queries, resolved strictly via authorized stable lineage -> target snapshot active ID!)
  - Per-seed train-anchor diagnostic & raw invalid-ID category breakdown.
  - Slice breakdowns: seen_lineage_heldout_symbol, post_cutoff_new_symbol, unseen_repo,
    no_answer_out_of_scope, no_answer_absent_in_snapshot, plus low_overlap_hard.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import re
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

from stratum_core.evaluation.metrics import (  # noqa: E402
    QueryOutcome,
    aggregate_outcomes,
)
from stratum_core.evaluation.splits import canonical_sha256  # noqa: E402
from stratum_core.retrieval.baselines.bm25 import BM25Index  # noqa: E402
from stratum_core.retrieval.baselines.hybrid import rrf_fuse_candidates  # noqa: E402
from stratum_core.retrieval.interfaces import (  # noqa: E402
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
)
from stratum_core.retrieval.validation import validate_candidates  # noqa: E402

DATA_DIR = REPO_ROOT / "data" / "generated" / "phase04_v3"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase04_dataset_manifest_v3.json"
RESULTS_DIR = REPO_ROOT / "experiments" / "results" / "phase04_baselines_v3"
INDEX_DIR = REPO_ROOT / "artifacts" / "indexes" / "v3"
CKPT_ROOT = REPO_ROOT / "artifacts" / "checkpoints" / "v3"
MODEL_MANIFEST_DIR = REPO_ROOT / "models" / "manifests"

BGE_MODEL_ID = "BAAI/bge-small-en-v1.5"
BGE_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

QWEN_MODEL_ID = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
QWEN_REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"

_DOC_RE = re.compile(r"^DOC_\d{5}$")


def _load_v3() -> tuple[
    dict[str, Any], dict[tuple[str, str], list[CandidateDocument]], list[dict[str, Any]]
]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_snap: dict[tuple[str, str], list[CandidateDocument]] = {}
    gen_cache: dict[tuple[str, str], uuid.UUID] = {}
    for line in (DATA_DIR / "corpus.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        key = (r["repository_id"], r["commit_sha"])
        gid = gen_cache.setdefault(
            key, uuid.uuid5(uuid.NAMESPACE_OID, f"{r['repository_id']}:{r['commit_sha']}")
        )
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
                docstring_or_snippet=(
                    r.get("docstring", "") + "\n" + r.get("snippet", "")
                ).strip(),
                is_active=True,
            )
        )
    for k in by_snap:
        by_snap[k].sort(key=lambda d: d.qualified_address)
    queries = [
        json.loads(ln)
        for ln in (DATA_DIR / "queries.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    return manifest, by_snap, queries


def _fit_val_threshold(
    val_records: list[dict[str, Any]], min_ans_recall: float = 0.90
) -> dict[str, Any]:
    """Fit single scalar abstention threshold STRICTLY on val split.

    Objective (pre-declared in stratum_eval_v1_addendum_p04a.yaml):
      maximize balanced_accuracy(answerable vs no_answer)
      subject to val answerable_recall >= min_ans_recall (0.90);
      tie-break by lowest false_accept_rate on val no_answer.
    """
    ans_scores = [float(r["top1_score"]) for r in val_records if r["answerable"]]
    neg_scores = [float(r["top1_score"]) for r in val_records if not r["answerable"]]
    if not ans_scores or not neg_scores:
        return {"threshold": None, "reason": "insufficient_val_classes"}

    cand_thresholds = sorted(set(ans_scores + neg_scores))
    # Also evaluate midpoints & slightly above max neg
    mids = [
        (cand_thresholds[i] + cand_thresholds[i + 1]) / 2.0
        for i in range(len(cand_thresholds) - 1)
    ]
    all_t = sorted(set(cand_thresholds + mids + [max(neg_scores) + 1e-6, min(ans_scores) - 1e-6]))

    best: tuple[float, float, float, float, float] | None = None
    best_stats: dict[str, Any] = {}
    for t in all_t:
        tp_ans = sum(1 for s in ans_scores if s >= t)
        tn_neg = sum(1 for s in neg_scores if s < t)
        ans_rec = tp_ans / len(ans_scores)
        neg_rec = tn_neg / len(neg_scores)
        bal_acc = 0.5 * (ans_rec + neg_rec)
        far = 1.0 - neg_rec
        feasible = 1.0 if ans_rec >= min_ans_recall else 0.0
        # Prefer feasible, then bal_acc, then lower false-accept rate, then higher threshold
        key = (feasible, bal_acc, -far, t, ans_rec)
        if best is None or key > best:
            best = key
            best_stats = {
                "threshold": round(t, 6),
                "feasible_min_ans_recall_090": bool(feasible),
                "val_answerable_coverage": round(ans_rec, 6),
                "val_no_answer_recall": round(neg_rec, 6),
                "val_balanced_accuracy": round(bal_acc, 6),
                "val_false_accept_rate": round(far, 6),
                "val_answerable_n": len(ans_scores),
                "val_no_answer_n": len(neg_scores),
            }
    return best_stats


def _apply_threshold(records: list[dict[str, Any]], threshold: float | None) -> list[dict[str, Any]]:
    if threshold is None:
        return records
    out: list[dict[str, Any]] = []
    for r in records:
        if float(r["top1_score"]) < threshold:
            out.append({**r, "published_ids": [], "abstained": True})
        else:
            out.append(r)
    return out


def _summarize(
    stem: str,
    mode: str,
    variant: str,
    model_id: str | None,
    model_rev: str | None,
    split: str,
    seed: int,
    records: list[dict[str, Any]],
    index_s: float,
    train_s: float,
    hw: dict[str, Any],
    manifest: dict[str, Any],
    limitations: str,
    extra_config: dict[str, Any] | None = None,
    calibration: dict[str, Any] | None = None,
) -> dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    pq_path = RESULTS_DIR / f"{stem}.jsonl"
    pq_text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in records)
    pq_path.write_text(pq_text, encoding="utf-8", newline="\n")
    pq_sha = hashlib.sha256(pq_text.encode("utf-8")).hexdigest()

    def _agg(recs: list[dict[str, Any]]) -> dict[str, Any]:
        outcomes = [
            QueryOutcome(
                query_id=r["query_id"],
                repository_slug=r["repository_slug"],
                split=r["split"],
                category=r["category"],
                origin=r["origin"],
                answerable=bool(r["answerable"]),
                relevant_ids=frozenset(r["relevant_ids"]),
                raw_generated_ids=tuple(r.get("raw_generated_ids", [])),
                raw_invalid_count=int(r.get("raw_invalid_count", 0)),
                published_ids=tuple(r.get("published_ids", [])),
                published_version_violations=int(r.get("published_version_violations", 0)),
                abstained=bool(r.get("abstained", False)),
                latency_ms=float(r.get("latency_ms", 0.0)),
            )
            for r in recs
        ]
        return aggregate_outcomes(outcomes)

    overall = _agg(records)
    by_slice: dict[str, Any] = {}
    for sl in sorted({r["slice_type"] for r in records}):
        by_slice[sl] = _agg([r for r in records if r["slice_type"] == sl])
    by_lex: dict[str, Any] = {}
    for lc in sorted({r["lexical_class"] for r in records}):
        by_lex[lc] = _agg([r for r in records if r["lexical_class"] == lc])
    by_cat: dict[str, Any] = {}
    for ct in sorted({r["category"] for r in records}):
        by_cat[ct] = _agg([r for r in records if r["category"] == ct])

    summary = {
        "stem": stem,
        "dataset_id": manifest["dataset_id"],
        "evaluation_label": manifest["evaluation_label"],
        "mode": mode,
        "variant": variant,
        "model_id": model_id,
        "model_revision": model_rev,
        "split": split,
        "seed": seed,
        "status": "succeeded",
        "protocol_id": manifest["protocol_id"],
        "protocol_sha256": manifest["protocol_sha256"],
        "addendum_sha256": manifest["addendum_sha256"],
        "dataset_manifest_sha256": manifest["manifest_sha256"],
        "per_query_jsonl": str(pq_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "per_query_sha256": pq_sha,
        "index_wall_seconds": round(index_s, 4),
        "train_wall_seconds": round(train_s, 4),
        "hardware": hw,
        "config": extra_config or {},
        "calibration": calibration,
        "limitations_note": limitations,
        "overall": overall,
        "by_slice_type": by_slice,
        "by_lexical_class": by_lex,
        "by_category": by_cat,
        "created_at_utc": datetime.now(UTC).isoformat(),
    }
    (RESULTS_DIR / f"{stem}.summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"[v3-eval] {stem:42s} R@1={overall['recall_at_1']} R@5={overall['recall_at_5']} "
        f"MRR={overall['mrr_at_10']} nDCG={overall['ndcg_at_10']} "
        f"raw_inv={overall['raw_invalid_identifier_rate']} viol={overall['published_version_violations']} "
        f"cov={overall['coverage']} noans_r={overall['no_answer_recall']} "
        f"p50={overall['latency_p50_ms']}ms"
    )
    return summary


def _hardware() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "cuda_available": False,
    }
    try:
        import torch

        info["torch_version"] = torch.__version__
        info["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            info["gpu_name"] = torch.cuda.get_device_name(0)
            info["gpu_total_mb"] = round(
                torch.cuda.get_device_properties(0).total_memory / (1024 * 1024), 1
            )
    except Exception as exc:
        info["torch_error"] = type(exc).__name__
    return info


def run_b1_b2_b3(
    manifest: dict[str, Any],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    queries: list[dict[str, Any]],
    hw: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import faiss
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer

    summaries: list[dict[str, Any]] = []
    splits = ["val", "test", "test_unseen_repo"]

    # B1 BM25 build
    t0 = time.perf_counter()
    bm25_idx: dict[tuple[str, str], BM25Index] = {}
    for (rid, csha), docs in by_snap.items():
        bm25_idx[(rid, csha)] = BM25Index(
            repository_id=uuid.UUID(rid),
            commit_sha=csha,
            index_generation_id=docs[0].index_generation_id,
            documents=docs,
        )
    bm25_idx_s = time.perf_counter() - t0

    # B2 Dense build
    device = "cuda" if torch.cuda.is_available() else "cpu"
    tok = AutoTokenizer.from_pretrained(BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False)
    enc = AutoModel.from_pretrained(
        BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False, use_safetensors=True
    ).to(device)
    enc.eval()

    def _embed(texts: list[str], batch_size: int = 64, encoder: Any = enc) -> np.ndarray:
        vecs: list[np.ndarray] = []
        with torch.no_grad():
            for i in range(0, len(texts), batch_size):
                inp = tok(
                    texts[i : i + batch_size],
                    padding=True,
                    truncation=True,
                    max_length=256,
                    return_tensors="pt",
                ).to(device)
                emb = encoder(**inp).last_hidden_state[:, 0]
                emb = torch.nn.functional.normalize(emb, p=2, dim=1)
                vecs.append(emb.detach().cpu().numpy().astype("float32"))
        return np.vstack(vecs) if vecs else np.zeros((0, 384), dtype="float32")

    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    t1 = time.perf_counter()
    faiss_map: dict[tuple[str, str], tuple[Any, list[CandidateDocument]]] = {}
    index_manifest_entries: list[dict[str, Any]] = []
    for (rid, csha), docs in by_snap.items():
        emb = _embed([d.embedding_text() for d in docs])
        fi = faiss.IndexFlatIP(384)
        fi.add(emb)
        faiss_map[(rid, csha)] = (fi, docs)
        idx_path = INDEX_DIR / f"b2_{csha[:12]}.faiss"
        faiss.write_index(fi, str(idx_path))
        index_manifest_entries.append(
            {
                "repository_id": rid,
                "commit_sha": csha,
                "symbol_count": len(docs),
                "faiss_path": str(idx_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "faiss_sha256": hashlib.sha256(idx_path.read_bytes()).hexdigest(),
            }
        )
    dense_idx_s = time.perf_counter() - t1
    (INDEX_DIR / "index_manifest.json").write_text(
        json.dumps(
            {
                "model_id": BGE_MODEL_ID,
                "revision_sha": BGE_REVISION,
                "dimension": 384,
                "index_wall_seconds": round(dense_idx_s, 4),
                "snapshots": index_manifest_entries,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    def _run_split(mode: str, sp: str) -> list[dict[str, Any]]:
        recs: list[dict[str, Any]] = []
        for q in [x for x in queries if x["split"] == sp]:
            key = (q["repository_id"], q["commit_sha"])
            docs = by_snap[key]
            by_id = {d.symbol_version_id: d for d in docs}
            by_addr = {d.qualified_address: d for d in docs}
            qctx = RetrievalQueryContext(
                repository_id=uuid.UUID(q["repository_id"]),
                commit_sha=q["commit_sha"],
                index_generation_id=docs[0].index_generation_id,
                query=q["query_text"],
                mode=mode,  # type: ignore[arg-type]
                top_k=10,
            )
            t_s = time.perf_counter()
            if mode == "bm25":
                raw, _ = bm25_idx[key].search(q["query_text"], top_k=20)
            elif mode == "dense":
                fi, ordered = faiss_map[key]
                qv = _embed([BGE_QUERY_PREFIX + q["query_text"]], batch_size=1)
                scs, idxs = fi.search(qv, min(20, len(ordered)))
                raw = [
                    RawCandidate(
                        symbol_version_id_or_address=ordered[int(j)].symbol_version_id,
                        score=float(sc),
                        score_type="cosine_ip_uncalibrated",
                        route="dense_faiss",
                    )
                    for sc, j in zip(scs[0], idxs[0], strict=True)
                    if int(j) >= 0
                ]
            else:
                rb, _ = bm25_idx[key].search(q["query_text"], top_k=20)
                fi, ordered = faiss_map[key]
                qv = _embed([BGE_QUERY_PREFIX + q["query_text"]], batch_size=1)
                scs, idxs = fi.search(qv, min(20, len(ordered)))
                rd = [
                    RawCandidate(
                        symbol_version_id_or_address=ordered[int(j)].symbol_version_id,
                        score=float(sc),
                        score_type="cosine_ip_uncalibrated",
                        route="dense_faiss",
                    )
                    for sc, j in zip(scs[0], idxs[0], strict=True)
                    if int(j) >= 0
                ]
                raw = rrf_fuse_candidates(rb, rd, rrf_k0=60, w_bm25=1.0, w_dense=1.0, top_k=20)
            val, _, reasons = validate_candidates(raw, qctx, by_id, by_addr)
            dt_ms = (time.perf_counter() - t_s) * 1000.0
            top1_sc = float(val[0].score) if val else 0.0
            recs.append(
                {
                    "query_id": q["query_id"],
                    "repository_slug": q["repository_slug"],
                    "split": sp,
                    "category": q["category"],
                    "slice_type": q["slice_type"],
                    "lexical_class": q["lexical_class"],
                    "origin": q["origin"],
                    "answerable": q["answerable"],
                    "relevant_ids": q["relevant_symbol_version_ids"],
                    "published_ids": [v.symbol_version_id for v in val],
                    "top1_score": round(top1_sc, 6),
                    "published_version_violations": sum(
                        1 for v in val if v.symbol_version_id not in by_id
                    ),
                    "raw_invalid_count": reasons.get("NOT_IN_SNAPSHOT", 0),
                    "abstained": len(val) == 0,
                    "latency_ms": round(dt_ms, 4),
                }
            )
        return recs

    det_proof: dict[str, Any] = {}
    for mode, mid, mrev, idx_t in (
        ("bm25", None, None, bm25_idx_s),
        ("dense", BGE_MODEL_ID, BGE_REVISION, dense_idx_s),
        ("hybrid", BGE_MODEL_ID, BGE_REVISION, bm25_idx_s + dense_idx_s),
    ):
        val_raw = _run_split(mode, "val")
        # Determinism check: re-run val & assert identical ranked IDs and scores
        val_repeat = _run_split(mode, "val")
        h1 = canonical_sha256([(r["query_id"], r["published_ids"], r["top1_score"]) for r in val_raw])
        h2 = canonical_sha256([(r["query_id"], r["published_ids"], r["top1_score"]) for r in val_repeat])
        det_proof[mode] = {"identical_repeat": h1 == h2, "val_ranking_sha256": h1}

        cal = _fit_val_threshold(val_raw, min_ans_recall=0.90)
        thr = cal.get("threshold")
        for sp in splits:
            raw_recs = val_raw if sp == "val" else _run_split(mode, sp)
            # Save uncalibrated AND val-calibrated runs cleanly
            summaries.append(
                _summarize(
                    f"{mode}_uncal_{sp}_v3",
                    mode,
                    "uncalibrated",
                    mid,
                    mrev,
                    sp,
                    42,
                    raw_recs,
                    idx_t,
                    0.0,
                    hw,
                    manifest,
                    f"Uncalibrated {mode} baseline on v3 (coverage=1.0, zero abstention threshold).",
                    {"deterministic_proof": det_proof[mode]},
                    calibration=None,
                )
            )
            cal_recs = _apply_threshold(raw_recs, thr)
            summaries.append(
                _summarize(
                    f"{mode}_valcal_{sp}_v3",
                    mode,
                    "val_calibrated",
                    mid,
                    mrev,
                    sp,
                    42,
                    cal_recs,
                    idx_t,
                    0.0,
                    hw,
                    manifest,
                    (
                        f"Val-calibrated {mode} baseline (threshold={thr} fitted STRICTLY on val; "
                        f"val_bal_acc={cal.get('val_balanced_accuracy')})."
                    ),
                    {"threshold": thr, "deterministic_proof": det_proof[mode]},
                    calibration=cal,
                )
            )

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return summaries, det_proof


def run_b5(
    manifest: dict[str, Any],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    queries: list[dict[str, Any]],
    hw: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    summaries: list[dict[str, Any]] = []
    tok = AutoTokenizer.from_pretrained(QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False)
    if tok.pad_token_id is None:
        tok.pad_token_id = tok.eos_token_id
    model = AutoModelForCausalLM.from_pretrained(
        QWEN_MODEL_ID,
        revision=QWEN_REVISION,
        dtype=torch.bfloat16,
        trust_remote_code=False,
        use_safetensors=True,
        use_kernels=False,
    ).to("cuda")
    model.use_kernels = False
    if hasattr(model, "reset_kernels"):
        model.reset_kernels()
    model.eval()
    torch.cuda.reset_peak_memory_stats()

    cap = 120
    cap_exposure: dict[str, Any] = {}
    for sp in ("val", "test", "test_unseen_repo"):
        recs: list[dict[str, Any]] = []
        in_hit = in_tot = out_hit = out_tot = 0
        for q in [x for x in queries if x["split"] == sp]:
            key = (q["repository_id"], q["commit_sha"])
            docs = by_snap[key]
            by_id = {d.symbol_version_id: d for d in docs}
            by_addr = {d.qualified_address: d for d in docs}
            outline_docs = docs[:cap]
            outline_set = {d.symbol_version_id for d in outline_docs}
            outline = "\n".join(d.qualified_address for d in outline_docs)
            prompt = (
                "You are a code symbol retriever. Given the repository symbol list and a query, "
                "output up to 5 exact matching symbol addresses, one per line, nothing else.\n\n"
                f"SYMBOLS ({len(outline_docs)}/{len(docs)}):\n{outline}\n\n"
                f"QUERY: {q['query_text']}\nMATCHES:\n"
            )
            t0 = time.perf_counter()
            inp = tok(prompt, return_tensors="pt", truncation=True, max_length=2048).to("cuda")
            with torch.no_grad():
                out = model.generate(
                    **inp, max_new_tokens=96, do_sample=False, pad_token_id=tok.eos_token_id
                )
            txt = tok.decode(out[0][inp["input_ids"].shape[1] :], skip_special_tokens=True)
            lines = [
                ln.strip().lstrip("-*0123456789. ") for ln in txt.splitlines() if ln.strip()
            ][:5]
            raw = [
                RawCandidate(
                    symbol_version_id_or_address=ln,
                    score=round(1.0 / (i + 1), 6),
                    score_type="zero_shot_rank_inverse",
                    route="zero_shot_structural",
                )
                for i, ln in enumerate(lines)
            ]
            qctx = RetrievalQueryContext(
                repository_id=uuid.UUID(q["repository_id"]),
                commit_sha=q["commit_sha"],
                index_generation_id=docs[0].index_generation_id,
                query=q["query_text"],
                mode="zero_shot_structural",
                top_k=10,
            )
            val, _, reasons = validate_candidates(raw, qctx, by_id, by_addr)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            in_cap = (
                bool(set(q["relevant_symbol_version_ids"]) & outline_set)
                if q["answerable"]
                else None
            )
            if q["answerable"]:
                hit5 = bool({v.symbol_version_id for v in val[:5]} & set(q["relevant_symbol_version_ids"]))
                if in_cap:
                    in_tot += 1
                    in_hit += int(hit5)
                else:
                    out_tot += 1
                    out_hit += int(hit5)
            recs.append(
                {
                    "query_id": q["query_id"],
                    "repository_slug": q["repository_slug"],
                    "split": sp,
                    "category": q["category"],
                    "slice_type": q["slice_type"],
                    "lexical_class": q["lexical_class"],
                    "origin": q["origin"],
                    "answerable": q["answerable"],
                    "relevant_ids": q["relevant_symbol_version_ids"],
                    "target_in_top120": in_cap,
                    "raw_generated_ids": lines,
                    "raw_invalid_count": reasons.get("NOT_IN_SNAPSHOT", 0),
                    "published_ids": [v.symbol_version_id for v in val],
                    "published_version_violations": sum(
                        1 for v in val if v.symbol_version_id not in by_id
                    ),
                    "abstained": len(val) == 0,
                    "latency_ms": round(dt_ms, 4),
                }
            )
        peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
        cap_exposure[sp] = {
            "in_top120_n": in_tot,
            "in_top120_recall_at_5": round(in_hit / in_tot, 6) if in_tot else None,
            "out_top120_n": out_tot,
            "out_top120_recall_at_5": round(out_hit / out_tot, 6) if out_tot else None,
        }
        summaries.append(
            _summarize(
                f"zero_shot_structural_{sp}_v3",
                "zero_shot_structural",
                "greedy_cap120",
                QWEN_MODEL_ID,
                QWEN_REVISION,
                sp,
                42,
                recs,
                0.0,
                0.0,
                {**hw, "peak_gpu_vram_mb": peak_mb},
                manifest,
                (
                    f"Greedy zero-shot Qwen2.5-Coder-1.5B-Instruct (max_ctx_symbols={cap}, "
                    f"no label-aware pruning). in_top120={in_tot}, out_top120={out_tot}."
                ),
                {"max_ctx_symbols": cap, "greedy": True, "cap_exposure": cap_exposure[sp]},
            )
        )
    del model
    torch.cuda.empty_cache()
    return summaries, cap_exposure


def run_b4_variant(
    manifest: dict[str, Any],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    queries: list[dict[str, Any]],
    hw: dict[str, Any],
    variant: str,
    seeds: list[int],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Train & evaluate B4 DSI across seeds with batched BF16 LoRA (use_kernels=False).

    - variant='dsi_strict_v1_compat': opaque IDs for train-query symbol_version_ids ONLY.
    - variant='dsi_lineage_indexed': opaque IDs for ALL active symbols in pre-cutoff train
      commits (indexing doc->ID only, zero val/test queries!), resolved via authorized
      stable lineage -> exact target-snapshot active symbol_version_id!
    """
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    train_qs = [q for q in queries if q["split"] == "train" and q["answerable"]]
    # Pre-cutoff train commit keys for seen repos ONLY (never test_unseen_repo!)
    train_commit_keys = {
        (rm["repository_id"], rm["snapshots"][0]["commit_sha"])
        for rm in manifest["repositories"]
        if rm["role"] == "seen_repo"
    }

    corpus_by_sv: dict[str, CandidateDocument] = {}
    for docs in by_snap.values():
        for d in docs:
            corpus_by_sv[d.symbol_version_id] = d

    opaque_to_sv: dict[str, str] = {}
    opaque_to_lineage: dict[str, tuple[str, str]] = {}  # oid -> (repo_id, lineage_id)
    sv_to_opaque: dict[str, str] = {}
    lin_to_opaque: dict[tuple[str, str], str] = {}
    counter = 0

    if variant == "dsi_strict_v1_compat":
        for q in train_qs:
            sv = q["relevant_symbol_version_ids"][0]
            if sv not in sv_to_opaque:
                counter += 1
                oid = f"DOC_{counter:05d}"
                doc = corpus_by_sv[sv]
                sv_to_opaque[sv] = oid
                opaque_to_sv[oid] = sv
                opaque_to_lineage[oid] = (str(doc.repository_id), doc.lineage_id)
                lin_to_opaque[(str(doc.repository_id), doc.lineage_id)] = oid
    else:
        for key in sorted(train_commit_keys):
            for doc in by_snap[key]:
                lk = (str(doc.repository_id), doc.lineage_id)
                if lk not in lin_to_opaque:
                    counter += 1
                    oid = f"DOC_{counter:05d}"
                    lin_to_opaque[lk] = oid
                    sv_to_opaque[doc.symbol_version_id] = oid
                    opaque_to_sv[oid] = doc.symbol_version_id
                    opaque_to_lineage[oid] = lk

    tok = AutoTokenizer.from_pretrained(QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False)
    if tok.pad_token_id is None:
        tok.pad_token_id = tok.eos_token_id
    tok.padding_side = "left"

    summaries: list[dict[str, Any]] = []
    agg_info: dict[str, Any] = {"variant": variant, "opaque_doc_count": counter, "seeds": {}}

    for seed in seeds:
        print(f"\n[B4:{variant}] seed={seed} opaque_docs={counter}")
        random.seed(seed)
        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)
        torch.cuda.reset_peak_memory_stats()

        base = AutoModelForCausalLM.from_pretrained(
            QWEN_MODEL_ID,
            revision=QWEN_REVISION,
            dtype=torch.bfloat16,
            trust_remote_code=False,
            use_safetensors=True,
            use_kernels=False,
        ).to("cuda")
        base.use_kernels = False
        if hasattr(base, "reset_kernels"):
            base.reset_kernels()

        lora_cfg = LoraConfig(
            r=16,
            lora_alpha=32,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
        )
        model = get_peft_model(base, lora_cfg)
        model.train()
        opt = torch.optim.AdamW(model.parameters(), lr=3e-4)

        # Build training pairs (strictly pre-cutoff train data — ZERO val/test queries!)
        pairs: list[tuple[str, str]] = []
        if variant == "dsi_strict_v1_compat":
            for q in train_qs:
                oid = sv_to_opaque[q["relevant_symbol_version_ids"][0]]
                pairs.append((f"QUERY: {q['query_text']}\nDOC_ID:", f" {oid}{tok.eos_token}"))
                doc = corpus_by_sv[q["relevant_symbol_version_ids"][0]]
                pairs.append(
                    (f"CODE:\n{doc.docstring_or_snippet[:240]}\nDOC_ID:", f" {oid}{tok.eos_token}")
                )
            epochs = 4
        else:
            # Indexing pass on ALL active train-commit symbols (code -> DOC_ID) + 3x train queries
            for key in sorted(train_commit_keys):
                for doc in by_snap[key]:
                    oid = lin_to_opaque[(str(doc.repository_id), doc.lineage_id)]
                    pairs.append(
                        (
                            f"CODE:\n{doc.docstring_or_snippet[:200]}\nDOC_ID:",
                            f" {oid}{tok.eos_token}",
                        )
                    )
            for _ in range(3):
                for q in train_qs:
                    oid = sv_to_opaque[q["relevant_symbol_version_ids"][0]]
                    pairs.append((f"QUERY: {q['query_text']}\nDOC_ID:", f" {oid}{tok.eos_token}"))
            epochs = 2

        # Batched masked-target training with safe VRAM budget for Windows WDDM
        batch_size = 4
        t_tr = time.perf_counter()
        losses: list[float] = []
        for ep in range(epochs):
            random.shuffle(pairs)
            tot_l = 0.0
            steps = 0
            for i in range(0, len(pairs), batch_size):
                chunk = pairs[i : i + batch_size]
                p_ids_list = [tok(p, add_special_tokens=False)["input_ids"][-192:] for p, _ in chunk]
                t_ids_list = [tok(t, add_special_tokens=False)["input_ids"] for _, t in chunk]
                seqs = [p + t for p, t in zip(p_ids_list, t_ids_list, strict=True)]
                lbls = [
                    [-100] * len(p) + t for p, t in zip(p_ids_list, t_ids_list, strict=True)
                ]
                max_len = max(len(s) for s in seqs)
                pad_id = tok.pad_token_id
                inp_t = torch.tensor(
                    [[pad_id] * (max_len - len(s)) + s for s in seqs], device="cuda"
                )
                att_t = torch.tensor(
                    [[0] * (max_len - len(s)) + [1] * len(s) for s in seqs], device="cuda"
                )
                lbl_t = torch.tensor(
                    [[-100] * (max_len - len(lb)) + lb for lb in lbls], device="cuda"
                )
                loss = model(input_ids=inp_t, attention_mask=att_t, labels=lbl_t).loss
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                opt.zero_grad()
                tot_l += float(loss.item())
                steps += 1
            avg_l = round(tot_l / max(1, steps), 4)
            losses.append(avg_l)
            print(f"  [B4:{variant} s={seed}] ep {ep+1}/{epochs} loss={avg_l}")
        train_s = time.perf_counter() - t_tr

        ckpt_dir = CKPT_ROOT / f"{variant}_seed{seed}"
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(ckpt_dir), safe_serialization=True)
        # Persist opaque mapping JSON for live ML serving & reproducibility!
        map_path = ckpt_dir / "opaque_id_map.json"
        map_path.write_text(
            json.dumps(
                {
                    "variant": variant,
                    "opaque_to_sv": opaque_to_sv,
                    "opaque_to_lineage": {k: list(v) for k, v in opaque_to_lineage.items()},
                },
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        adapter_sha = hashlib.sha256((ckpt_dir / "adapter_model.safetensors").read_bytes()).hexdigest()
        peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
        model.eval()

        def _batch_gen(q_list: list[dict[str, Any]], m: Any = model) -> tuple[list[str], list[float]]:
            preds: list[str] = []
            lats: list[float] = []
            gen_bs = 16
            for i in range(0, len(q_list), gen_bs):
                sub = q_list[i : i + gen_bs]
                prompts = [f"QUERY: {q['query_text']}\nDOC_ID:" for q in sub]
                t0 = time.perf_counter()
                inp = tok(
                    prompts, return_tensors="pt", padding=True, truncation=True, max_length=256
                ).to("cuda")
                with torch.no_grad():
                    out = m.generate(
                        **inp,
                        max_new_tokens=16,
                        do_sample=False,
                        pad_token_id=tok.eos_token_id,
                    )
                dt_each = ((time.perf_counter() - t0) * 1000.0) / len(sub)
                in_len = inp["input_ids"].shape[1]
                for row_out in out:
                    txt = tok.decode(row_out[in_len:], skip_special_tokens=True).strip()
                    preds.append(txt.split()[0] if txt else "")
                    lats.append(dt_each)
            return preds, lats

        # Train-anchor sanity diagnostic
        tr_preds, _ = _batch_gen(train_qs)
        tr_exact = sum(
            1
            for q, pr in zip(train_qs, tr_preds, strict=True)
            if pr == sv_to_opaque[q["relevant_symbol_version_ids"][0]]
        )
        tr_valid = sum(1 for pr in tr_preds if pr in opaque_to_sv)
        tr_diag = {
            "train_n": len(train_qs),
            "exact_gold_id_match": tr_exact,
            "exact_gold_id_acc": round(tr_exact / len(train_qs), 4),
            "valid_known_opaque_id_n": tr_valid,
            "malformed_n": sum(1 for pr in tr_preds if pr and not _DOC_RE.match(pr)),
        }
        print(f"  [B4:{variant} s={seed}] TRAIN_ANCHOR={tr_diag}")

        seed_sums: dict[str, Any] = {}
        for sp in ("val", "test", "test_unseen_repo"):
            sp_qs = [x for x in queries if x["split"] == sp]
            preds, lats = _batch_gen(sp_qs)
            recs: list[dict[str, Any]] = []
            inv_cats = {
                "empty": 0,
                "malformed": 0,
                "unlearned_doc_id": 0,
                "known_opaque_wrong_snapshot_or_repo": 0,
                "resolved_in_target_snapshot": 0,
            }
            for q, pr, dt_ms in zip(sp_qs, preds, lats, strict=True):
                key = (q["repository_id"], q["commit_sha"])
                docs = by_snap[key]
                by_id = {d.symbol_version_id: d for d in docs}
                by_addr = {d.qualified_address: d for d in docs}
                by_lin = {d.lineage_id: d.symbol_version_id for d in docs}

                resolved_cand: str | None = None
                if not pr:
                    inv_cats["empty"] += 1
                elif not _DOC_RE.match(pr):
                    inv_cats["malformed"] += 1
                elif pr not in opaque_to_sv:
                    inv_cats["unlearned_doc_id"] += 1
                else:
                    if variant == "dsi_strict_v1_compat":
                        cand_sv = opaque_to_sv[pr]
                        if cand_sv in by_id:
                            resolved_cand = cand_sv
                            inv_cats["resolved_in_target_snapshot"] += 1
                        else:
                            resolved_cand = cand_sv
                            inv_cats["known_opaque_wrong_snapshot_or_repo"] += 1
                    else:
                        pred_repo_id, pred_lin = opaque_to_lineage[pr]
                        if pred_repo_id == q["repository_id"] and pred_lin in by_lin:
                            resolved_cand = by_lin[pred_lin]
                            inv_cats["resolved_in_target_snapshot"] += 1
                        else:
                            resolved_cand = opaque_to_sv[pr]
                            inv_cats["known_opaque_wrong_snapshot_or_repo"] += 1

                raw = (
                    [
                        RawCandidate(
                            symbol_version_id_or_address=resolved_cand,
                            score=1.0,
                            score_type="dsi_greedy_opaque_id",
                            route=f"dsi_{variant}",
                            is_opaque_id=True,
                        )
                    ]
                    if resolved_cand
                    else []
                )
                qctx = RetrievalQueryContext(
                    repository_id=uuid.UUID(q["repository_id"]),
                    commit_sha=q["commit_sha"],
                    index_generation_id=docs[0].index_generation_id,
                    query=q["query_text"],
                    mode="dsi",
                    top_k=10,
                )
                val, _, reasons = validate_candidates(raw, qctx, by_id, by_addr)
                recs.append(
                    {
                        "query_id": q["query_id"],
                        "repository_slug": q["repository_slug"],
                        "split": sp,
                        "category": q["category"],
                        "slice_type": q["slice_type"],
                        "lexical_class": q["lexical_class"],
                        "origin": q["origin"],
                        "answerable": q["answerable"],
                        "relevant_ids": q["relevant_symbol_version_ids"],
                        "raw_generated_ids": [pr] if pr else [],
                        "raw_invalid_count": reasons.get("NOT_IN_SNAPSHOT", 0),
                        "published_ids": [v.symbol_version_id for v in val],
                        "published_version_violations": sum(
                            1 for v in val if v.symbol_version_id not in by_id
                        ),
                        "abstained": len(val) == 0,
                        "latency_ms": round(dt_ms, 4),
                    }
                )
            sm = _summarize(
                f"{variant}_{sp}_seed{seed}_v3",
                "dsi",
                variant,
                QWEN_MODEL_ID,
                QWEN_REVISION,
                sp,
                seed,
                recs,
                0.0,
                train_s,
                {**hw, "peak_gpu_vram_mb": peak_mb},
                manifest,
                (
                    f"B4 variant={variant} seed={seed} on v3. "
                    f"train_anchor_exact_acc={tr_diag['exact_gold_id_acc']}; inv_cats={inv_cats}."
                ),
                {
                    "lora_rank": 16,
                    "epochs": epochs,
                    "batch_size": batch_size,
                    "opaque_doc_count": counter,
                    "train_pairs": len(pairs),
                    "epoch_losses": losses,
                    "adapter_safetensors_sha256": adapter_sha,
                    "train_anchor": tr_diag,
                    "invalid_id_categories": inv_cats,
                },
            )
            summaries.append(sm)
            seed_sums[sp] = {
                "recall_at_1": sm["overall"]["recall_at_1"],
                "mrr_at_10": sm["overall"]["mrr_at_10"],
                "raw_invalid_rate": sm["overall"]["raw_invalid_identifier_rate"],
                "seen_lineage_r1": sm["by_slice_type"]
                .get("seen_lineage_heldout_symbol", {})
                .get("recall_at_1"),
            }

        agg_info["seeds"][str(seed)] = {
            "epoch_losses": losses,
            "train_wall_seconds": round(train_s, 3),
            "peak_gpu_vram_mb": peak_mb,
            "adapter_safetensors_sha256": adapter_sha,
            "train_anchor": tr_diag,
            "splits": seed_sums,
        }
        del model, base, opt
        torch.cuda.empty_cache()

    # Cross-seed aggregate mean & std
    for sp in ("val", "test", "test_unseen_repo"):
        vals_r1 = [
            float(agg_info["seeds"][str(s)]["splits"][sp]["recall_at_1"] or 0.0) for s in seeds
        ]
        vals_inv = [
            float(agg_info["seeds"][str(s)]["splits"][sp]["raw_invalid_rate"] or 0.0) for s in seeds
        ]
        agg_info.setdefault("aggregate", {})[sp] = {
            "recall_at_1_mean": round(statistics.mean(vals_r1), 6),
            "recall_at_1_std": round(statistics.stdev(vals_r1), 6) if len(vals_r1) > 1 else 0.0,
            "raw_invalid_rate_mean": round(statistics.mean(vals_inv), 6),
        }

    MODEL_MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    (MODEL_MANIFEST_DIR / f"b4_v3_{variant}.json").write_text(
        json.dumps(agg_info, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summaries, agg_info


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-non-llm", action="store_true")
    ap.add_argument("--skip-b5", action="store_true")
    ap.add_argument("--skip-b4-strict", action="store_true")
    ap.add_argument("--skip-b4-lineage", action="store_true")
    args = ap.parse_args()

    manifest, by_snap, queries = _load_v3()
    hw = _hardware()
    print(f"[v3-runner] dataset={manifest['dataset_id']} sha={manifest['manifest_sha256'][:16]}...")
    print(f"[v3-runner] hardware={json.dumps(hw)}")

    all_sums: list[dict[str, Any]] = []
    det_proof: dict[str, Any] = {}
    cap_exp: dict[str, Any] = {}
    b4_reports: dict[str, Any] = {}

    if not args.skip_non_llm:
        s1, det_proof = run_b1_b2_b3(manifest, by_snap, queries, hw)
        all_sums.extend(s1)
    if not args.skip_b5:
        s5, cap_exp = run_b5(manifest, by_snap, queries, hw)
        all_sums.extend(s5)
    if not args.skip_b4_strict:
        s4a, rep_a = run_b4_variant(
            manifest, by_snap, queries, hw, "dsi_strict_v1_compat", seeds=[13, 42, 1337]
        )
        all_sums.extend(s4a)
        b4_reports["dsi_strict_v1_compat"] = rep_a
    if not args.skip_b4_lineage:
        s4b, rep_b = run_b4_variant(
            manifest, by_snap, queries, hw, "dsi_lineage_indexed", seeds=[13, 42, 1337]
        )
        all_sums.extend(s4b)
        b4_reports["dsi_lineage_indexed"] = rep_b

    # Merge any existing v2 summary files
    merged: dict[str, dict[str, Any]] = {}
    for p in sorted(RESULTS_DIR.glob("*.summary.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        merged[d["stem"]] = d
    for d in all_sums:
        merged[d["stem"]] = d
    runs = [merged[k] for k in sorted(merged)]
    payload = {
        "dataset_id": manifest["dataset_id"],
        "evaluation_label": manifest["evaluation_label"],
        "dataset_manifest_sha256": manifest["manifest_sha256"],
        "protocol_id": manifest["protocol_id"],
        "addendum_sha256": manifest["addendum_sha256"],
        "created_at_utc": datetime.now(UTC).isoformat(),
        "run_count": len(runs),
        "determinism_proof": det_proof,
        "b5_context_cap_exposure": cap_exp,
        "b4_multi_seed_summary": b4_reports,
        "runs": runs,
    }
    payload["index_sha256"] = canonical_sha256(payload)
    (RESULTS_DIR / "index_summary.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"[v3-runner] COMPLETE: {len(runs)} runs indexed; index_sha256={payload['index_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
