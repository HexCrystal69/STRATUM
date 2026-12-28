"""Reproducible Phase 04 Baseline Evaluation Runner (B1–B5) under .venv-ml.

Executes real baselines on the frozen stratum_py_real_v1 dataset manifest:
- B1 (bm25): pure-Python Okapi BM25 over snapshot-scoped active symbols
- B2 (dense): BAAI/bge-small-en-v1.5 (MIT, pinned rev) + FAISS IndexFlatIP (384-dim)
- B3 (hybrid): deterministic RRF (k0=60) over B1 + B2 legs
- B4 (dsi): fine-tuned unstructured opaque-ID LoRA (Qwen2.5-Coder-1.5B-Instruct, Apache-2.0)
  on pre-cutoff train split ONLY; static post-cutoff (new symbols honestly remain unknown)
- B5 (zero_shot_structural): pinned Qwen2.5-Coder-1.5B-Instruct WITHOUT fine-tuning,
  given bounded deterministic structural address outline (no gold labels)

Writes immutable per-query JSONL + summary JSON + SHA-256 checksums under
experiments/results/phase04_baselines_v1/ and independently recomputes metrics from JSONL.
"""

import argparse
import hashlib
import json
import os
import platform
import random
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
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

DATA_DIR = REPO_ROOT / "data" / "generated" / "phase04_v1"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase04_dataset_manifest_v1.json"
RESULTS_DIR = REPO_ROOT / "experiments" / "results" / "phase04_baselines_v1"
ARTIFACTS_INDEX_DIR = REPO_ROOT / "artifacts" / "indexes"
MODEL_MANIFEST_DIR = REPO_ROOT / "models" / "manifests"

BGE_MODEL_ID = "BAAI/bge-small-en-v1.5"
BGE_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

QWEN_MODEL_ID = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
QWEN_REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"


def _load_dataset() -> tuple[dict[str, Any], dict[tuple[str, str], list[CandidateDocument]], list[dict[str, Any]]]:
    import uuid

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_snap: dict[tuple[str, str], list[CandidateDocument]] = {}
    gen_uuid_cache: dict[tuple[str, str], uuid.UUID] = {}
    with (DATA_DIR / "corpus.jsonl").open("r", encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            key = (r["repository_id"], r["commit_sha"])
            gid = gen_uuid_cache.setdefault(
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
                    signature_text=r["symbol_name"],
                    docstring_or_snippet=(r.get("docstring", "") + "\n" + r.get("snippet", "")).strip(),
                    is_active=True,
                )
            )
    queries = [
        json.loads(line)
        for line in (DATA_DIR / "queries.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return manifest, by_snap, queries


def _evaluate_predictions(
    mode: str,
    model_id: str | None,
    model_rev: str | None,
    split: str,
    seed: int,
    per_query_records: list[dict[str, Any]],
    index_time_s: float,
    train_time_s: float,
    hardware_info: dict[str, Any],
    manifest: dict[str, Any],
    limitations: str,
    extra_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist per-query JSONL, independently recompute aggregate metrics, and save summary."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{mode}_{split}_seed{seed}"
    pq_path = RESULTS_DIR / f"{stem}.jsonl"
    pq_text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in per_query_records)
    pq_path.write_text(pq_text, encoding="utf-8")
    pq_sha = hashlib.sha256(pq_text.encode("utf-8")).hexdigest()

    # Independent recomputation straight from saved JSONL artifact
    outcomes: list[QueryOutcome] = []
    for line in pq_path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        outcomes.append(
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
        )

    overall = aggregate_outcomes(outcomes)
    by_category: dict[str, Any] = {}
    for cat in sorted({o.category for o in outcomes}):
        by_category[cat] = aggregate_outcomes([o for o in outcomes if o.category == cat])
    by_lexical: dict[str, Any] = {}
    for r in per_query_records:
        lc = r.get("lexical_class", "unknown")
        by_lexical.setdefault(lc, []).append(r["query_id"])
    lex_metrics = {
        lc: aggregate_outcomes([o for o in outcomes if o.query_id in set(qids)])
        for lc, qids in sorted(by_lexical.items())
    }

    summary = {
        "mode": mode,
        "model_id": model_id,
        "model_revision": model_rev,
        "split": split,
        "seed": seed,
        "status": "succeeded",
        "protocol_id": manifest["protocol_id"],
        "protocol_sha256": manifest["protocol_sha256"],
        "dataset_manifest_sha256": manifest["manifest_sha256"],
        "per_query_jsonl": str(pq_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "per_query_sha256": pq_sha,
        "index_wall_seconds": round(index_time_s, 4),
        "train_wall_seconds": round(train_time_s, 4),
        "hardware": hardware_info,
        "config": extra_config or {},
        "limitations_note": limitations,
        "overall": overall,
        "by_category": by_category,
        "by_lexical_class": lex_metrics,
        "created_at_utc": datetime.now(UTC).isoformat(),
    }
    sum_path = RESULTS_DIR / f"{stem}.summary.json"
    sum_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"[eval] {stem}: R@1={overall['recall_at_1']} R@5={overall['recall_at_5']} "
        f"MRR@10={overall['mrr_at_10']} nDCG@10={overall['ndcg_at_10']} "
        f"viol={overall['published_version_violations']} "
        f"raw_inv={overall['raw_invalid_identifier_rate']} "
        f"p50={overall['latency_p50_ms']}ms"
    )
    return summary


def _hardware_info() -> dict[str, Any]:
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
            props = torch.cuda.get_device_properties(0)
            info["gpu_total_mb"] = round(props.total_memory / (1024 * 1024), 1)
    except Exception as exc:
        info["gpu_probe_error"] = type(exc).__name__
    return info


def run_b1_b2_b3(
    manifest: dict[str, Any],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    queries: list[dict[str, Any]],
    hw: dict[str, Any],
    splits: list[str],
    skip_dense: bool = False,
) -> list[dict[str, Any]]:
    import uuid

    summaries: list[dict[str, Any]] = []
    # Build B1 BM25 indexes
    t_bm_start = time.perf_counter()
    bm25_indexes: dict[tuple[str, str], BM25Index] = {}
    for (rid, csha), docs in by_snap.items():
        bm25_indexes[(rid, csha)] = BM25Index(
            repository_id=uuid.UUID(rid),
            commit_sha=csha,
            index_generation_id=docs[0].index_generation_id,
            documents=docs,
        )
    bm25_index_s = time.perf_counter() - t_bm_start

    # Evaluate B1
    bm25_cache: dict[str, list[RawCandidate]] = {}
    for sp in splits:
        sp_qs = [q for q in queries if q["split"] == sp]
        recs: list[dict[str, Any]] = []
        for q in sp_qs:
            key = (q["repository_id"], q["commit_sha"])
            idx = bm25_indexes[key]
            docs = by_snap[key]
            t0 = time.perf_counter()
            raw, _trace = idx.search(q["query_text"], top_k=20)
            qctx = RetrievalQueryContext(
                repository_id=uuid.UUID(q["repository_id"]),
                commit_sha=q["commit_sha"],
                index_generation_id=docs[0].index_generation_id,
                query=q["query_text"],
                mode="bm25",
                top_k=10,
            )
            val, _rej, reasons = validate_candidates(
                raw,
                qctx,
                {d.symbol_version_id: d for d in docs},
                {d.qualified_address: d for d in docs},
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            bm25_cache[q["query_id"]] = raw
            recs.append(
                {
                    "query_id": q["query_id"],
                    "repository_slug": q["repository_slug"],
                    "split": sp,
                    "category": q["category"],
                    "lexical_class": q["lexical_class"],
                    "origin": q["origin"],
                    "answerable": q["answerable"],
                    "relevant_ids": q["relevant_symbol_version_ids"],
                    "published_ids": [v.symbol_version_id for v in val],
                    "published_version_violations": sum(
                        1 for v in val if v.symbol_version_id not in {d.symbol_version_id for d in docs}
                    ),
                    "raw_invalid_count": reasons.get("NOT_IN_SNAPSHOT", 0),
                    "abstained": len(val) == 0,
                    "latency_ms": round(dt_ms, 4),
                }
            )
        summaries.append(
            _evaluate_predictions(
                "bm25",
                None,
                None,
                sp,
                42,
                recs,
                bm25_index_s,
                0.0,
                hw,
                manifest,
                "Pure-Python Okapi BM25 lexical baseline (k1=1.5, b=0.75); no semantic calibration.",
                {"k1": 1.5, "b": 0.75, "tokenizer": "code_snake_camel_v1"},
            )
        )

    if skip_dense:
        return summaries

    # B2 — Real BAAI/bge-small-en-v1.5 (MIT, pinned rev) + FAISS IndexFlatIP (384-dim)
    import faiss
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[B2] Loading {BGE_MODEL_ID}@{BGE_REVISION[:10]} on {device}...")
    tok = AutoTokenizer.from_pretrained(
        BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False
    )
    enc = AutoModel.from_pretrained(
        BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False, use_safetensors=True
    ).to(device)
    enc.eval()

    def _embed(texts: list[str], batch_size: int = 64, _enc: Any = enc) -> np.ndarray:
        vecs: list[np.ndarray] = []
        with torch.no_grad():
            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                inputs = tok(
                    batch, padding=True, truncation=True, max_length=256, return_tensors="pt"
                ).to(device)
                out = _enc(**inputs)
                # CLS pooling + L2 normalize per official BGE card
                emb = out.last_hidden_state[:, 0]
                emb = torch.nn.functional.normalize(emb, p=2, dim=1)
                vecs.append(emb.detach().cpu().numpy().astype("float32"))
        return np.vstack(vecs) if vecs else np.zeros((0, 384), dtype="float32")

    t_dense_start = time.perf_counter()
    ARTIFACTS_INDEX_DIR.mkdir(parents=True, exist_ok=True)
    faiss_indexes: dict[tuple[str, str], tuple[Any, list[CandidateDocument]]] = {}
    for (rid, csha), docs in by_snap.items():
        ordered = sorted(docs, key=lambda d: d.qualified_address)
        emb = _embed([d.embedding_text() for d in ordered])
        fi = faiss.IndexFlatIP(384)
        fi.add(emb)
        faiss_indexes[(rid, csha)] = (fi, ordered)
        # Save one pinned index manifest for pluggy anchor / artifacts audit
        idx_file = ARTIFACTS_INDEX_DIR / f"b2_{csha[:12]}.faiss"
        faiss.write_index(fi, str(idx_file))
    dense_index_s = time.perf_counter() - t_dense_start

    # Save BGE model manifest
    MODEL_MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    (MODEL_MANIFEST_DIR / "bge_small_en_v1_5.json").write_text(
        json.dumps(
            {
                "model_id": BGE_MODEL_ID,
                "revision_sha": BGE_REVISION,
                "license": "MIT",
                "dimension": 384,
                "pooling": "cls_l2_normalized",
                "query_prefix": BGE_QUERY_PREFIX,
                "index_type": "faiss.IndexFlatIP",
                "trust_remote_code": False,
                "use_safetensors": True,
                "index_wall_seconds": round(dense_index_s, 4),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    dense_cache: dict[str, list[RawCandidate]] = {}
    for sp in splits:
        sp_qs = [q for q in queries if q["split"] == sp]
        recs_b2: list[dict[str, Any]] = []
        recs_b3: list[dict[str, Any]] = []
        for q in sp_qs:
            key = (q["repository_id"], q["commit_sha"])
            fi, ordered = faiss_indexes[key]
            docs = by_snap[key]
            by_id = {d.symbol_version_id: d for d in docs}
            by_addr = {d.qualified_address: d for d in docs}

            t0 = time.perf_counter()
            qv = _embed([BGE_QUERY_PREFIX + q["query_text"]], batch_size=1)
            scores, idxs = fi.search(qv, min(20, len(ordered)))
            raw_b2 = [
                RawCandidate(
                    symbol_version_id_or_address=ordered[int(j)].symbol_version_id,
                    score=float(sc),
                    score_type="cosine_ip_uncalibrated",
                    route="dense_faiss",
                )
                for sc, j in zip(scores[0], idxs[0], strict=True)
                if int(j) >= 0
            ]
            qctx = RetrievalQueryContext(
                repository_id=uuid.UUID(q["repository_id"]),
                commit_sha=q["commit_sha"],
                index_generation_id=docs[0].index_generation_id,
                query=q["query_text"],
                mode="dense",
                top_k=10,
            )
            val_b2, _rej, reasons = validate_candidates(raw_b2, qctx, by_id, by_addr)
            dt_b2 = (time.perf_counter() - t0) * 1000.0
            dense_cache[q["query_id"]] = raw_b2

            recs_b2.append(
                {
                    "query_id": q["query_id"],
                    "repository_slug": q["repository_slug"],
                    "split": sp,
                    "category": q["category"],
                    "lexical_class": q["lexical_class"],
                    "origin": q["origin"],
                    "answerable": q["answerable"],
                    "relevant_ids": q["relevant_symbol_version_ids"],
                    "published_ids": [v.symbol_version_id for v in val_b2],
                    "published_version_violations": sum(
                        1 for v in val_b2 if v.symbol_version_id not in by_id
                    ),
                    "raw_invalid_count": reasons.get("NOT_IN_SNAPSHOT", 0),
                    "abstained": len(val_b2) == 0,
                    "latency_ms": round(dt_b2, 4),
                }
            )

            # B3 Hybrid RRF (k0=60, w=1.0 each, no score scale mixing)
            t1 = time.perf_counter()
            raw_b3 = rrf_fuse_candidates(
                bm25_cache[q["query_id"]], raw_b2, rrf_k0=60, w_bm25=1.0, w_dense=1.0, top_k=20
            )
            val_b3, _rej3, reasons3 = validate_candidates(raw_b3, qctx, by_id, by_addr)
            dt_b3 = dt_b2 + (time.perf_counter() - t1) * 1000.0
            recs_b3.append(
                {
                    "query_id": q["query_id"],
                    "repository_slug": q["repository_slug"],
                    "split": sp,
                    "category": q["category"],
                    "lexical_class": q["lexical_class"],
                    "origin": q["origin"],
                    "answerable": q["answerable"],
                    "relevant_ids": q["relevant_symbol_version_ids"],
                    "published_ids": [v.symbol_version_id for v in val_b3],
                    "published_version_violations": sum(
                        1 for v in val_b3 if v.symbol_version_id not in by_id
                    ),
                    "raw_invalid_count": reasons3.get("NOT_IN_SNAPSHOT", 0),
                    "abstained": len(val_b3) == 0,
                    "latency_ms": round(dt_b3, 4),
                }
            )

        summaries.append(
            _evaluate_predictions(
                "dense",
                BGE_MODEL_ID,
                BGE_REVISION,
                sp,
                42,
                recs_b2,
                dense_index_s,
                0.0,
                hw,
                manifest,
                "Dense cosine/IP FAISS baseline (no abstention threshold fitted yet; raw coverage=1.0).",
                {"dimension": 384, "max_length": 256, "device": device},
            )
        )
        summaries.append(
            _evaluate_predictions(
                "hybrid",
                BGE_MODEL_ID,
                BGE_REVISION,
                sp,
                42,
                recs_b3,
                bm25_index_s + dense_index_s,
                0.0,
                hw,
                manifest,
                "Deterministic RRF (k0=60, w_bm25=1.0, w_dense=1.0) over B1+B2.",
                {"rrf_k0": 60, "w_bm25": 1.0, "w_dense": 1.0},
            )
        )

    del enc
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return summaries


def run_b4_and_b5(
    manifest: dict[str, Any],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    queries: list[dict[str, Any]],
    hw: dict[str, Any],
    splits: list[str],
    seed: int = 42,
    skip_b5: bool = False,
) -> list[dict[str, Any]]:
    import uuid

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    summaries: list[dict[str, Any]] = []
    if not torch.cuda.is_available():
        print("[B4/B5] CUDA unavailable; skipping GPU Qwen 1.5B runs.")
        return summaries

    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.cuda.reset_peak_memory_stats()

    print(f"[B4/B5] Loading {QWEN_MODEL_ID}@{QWEN_REVISION[:10]} in BF16 on CUDA...")
    tok = AutoTokenizer.from_pretrained(
        QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False
    )
    if tok.pad_token_id is None:
        tok.pad_token_id = tok.eos_token_id

    base_model = AutoModelForCausalLM.from_pretrained(
        QWEN_MODEL_ID,
        revision=QWEN_REVISION,
        dtype=torch.bfloat16,
        trust_remote_code=False,
        use_safetensors=True,
        use_kernels=False,
    ).to("cuda")
    base_model.use_kernels = False
    if hasattr(base_model, "reset_kernels"):
        base_model.reset_kernels()
    base_model.eval()

    # ---------- B5: Zero-Shot Structure-Conditioned (NO fine-tuning!) ----------
    for sp in ([] if skip_b5 else splits):
        print(f"[B5] Running zero-shot structure-conditioned inference on {sp}...")
        sp_qs = [q for q in queries if q["split"] == sp]
        recs_b5: list[dict[str, Any]] = []
        for q in sp_qs:
            key = (q["repository_id"], q["commit_sha"])
            docs = sorted(by_snap[key], key=lambda d: d.qualified_address)
            by_id = {d.symbol_version_id: d for d in docs}
            by_addr = {d.qualified_address: d for d in docs}

            # Bounded deterministic structural inventory (first 120 addresses; disclosed honestly)
            max_ctx_syms = 120
            outline_docs = docs[:max_ctx_syms]
            outline = "\n".join(d.qualified_address for d in outline_docs)
            prompt = (
                "You are a code symbol retriever. Given the repository symbol list and a query, "
                "output up to 5 exact matching symbol addresses, one per line, nothing else.\n\n"
                f"SYMBOLS ({len(outline_docs)}/{len(docs)}):\n{outline}\n\n"
                f"QUERY: {q['query_text']}\nMATCHES:\n"
            )
            t0 = time.perf_counter()
            inputs = tok(prompt, return_tensors="pt", truncation=True, max_length=2048).to("cuda")
            with torch.no_grad():
                gen_out = base_model.generate(
                    **inputs,
                    max_new_tokens=96,
                    do_sample=False,
                    pad_token_id=tok.eos_token_id,
                )
            gen_tokens = gen_out[0][inputs["input_ids"].shape[1] :]
            gen_text = tok.decode(gen_tokens, skip_special_tokens=True)
            lines = [ln.strip().lstrip("-*0123456789. ") for ln in gen_text.splitlines() if ln.strip()][:5]
            raw_b5 = [
                RawCandidate(
                    symbol_version_id_or_address=ln,
                    score=round(1.0 / (r_i + 1), 6),
                    score_type="zero_shot_rank_inverse",
                    route="zero_shot_structural",
                )
                for r_i, ln in enumerate(lines)
            ]
            qctx = RetrievalQueryContext(
                repository_id=uuid.UUID(q["repository_id"]),
                commit_sha=q["commit_sha"],
                index_generation_id=docs[0].index_generation_id,
                query=q["query_text"],
                mode="zero_shot_structural",
                top_k=10,
            )
            val_b5, _rej, reasons = validate_candidates(raw_b5, qctx, by_id, by_addr)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            recs_b5.append(
                {
                    "query_id": q["query_id"],
                    "repository_slug": q["repository_slug"],
                    "split": sp,
                    "category": q["category"],
                    "lexical_class": q["lexical_class"],
                    "origin": q["origin"],
                    "answerable": q["answerable"],
                    "relevant_ids": q["relevant_symbol_version_ids"],
                    "raw_generated_ids": lines,
                    "raw_invalid_count": reasons.get("NOT_IN_SNAPSHOT", 0),
                    "published_ids": [v.symbol_version_id for v in val_b5],
                    "published_version_violations": sum(
                        1 for v in val_b5 if v.symbol_version_id not in by_id
                    ),
                    "abstained": len(val_b5) == 0,
                    "latency_ms": round(dt_ms, 4),
                }
            )
        peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
        summaries.append(
            _evaluate_predictions(
                "zero_shot_structural",
                QWEN_MODEL_ID,
                QWEN_REVISION,
                sp,
                seed,
                recs_b5,
                0.0,
                0.0,
                {**hw, "peak_gpu_vram_mb": peak_mb},
                manifest,
                "Zero-shot base Qwen2.5-Coder-1.5B-Instruct (no fine-tuning). Outline truncated at first 120 sorted addresses.",
                {"max_ctx_symbols": 120, "max_new_tokens": 96, "greedy": True},
            )
        )

    # ---------- B4: DSI-Style Unstructured Opaque-ID Fine-Tuned LoRA ----------
    print("[B4] Training DSI-style opaque-ID LoRA baseline strictly on pre-cutoff train split...")
    train_qs = [q for q in queries if q["split"] == "train" and q["answerable"]]
    # Assign opaque integer IDs ONLY to pre-cutoff train corpus symbols (unseen future IDs remain unknown!)
    opaque_to_sv: dict[str, str] = {}
    sv_to_opaque: dict[str, str] = {}
    doc_counter = 0
    for q in train_qs:
        sv = q["relevant_symbol_version_ids"][0]
        if sv not in sv_to_opaque:
            doc_counter += 1
            oid = f"DOC_{doc_counter:05d}"
            sv_to_opaque[sv] = oid
            opaque_to_sv[oid] = sv

    lora_cfg = LoraConfig(
        r=16,
        lora_alpha=32,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
    )
    dsi_model = get_peft_model(base_model, lora_cfg)
    dsi_model.train()
    opt = torch.optim.AdamW(dsi_model.parameters(), lr=2e-4)

    # Build masked target-only training pairs (indexing + retrieval, NO path/ToC conditioning!)
    train_pairs: list[tuple[str, str]] = []
    corpus_by_sv: dict[str, CandidateDocument] = {}
    for docs in by_snap.values():
        for d in docs:
            corpus_by_sv[d.symbol_version_id] = d
    for q in train_qs:
        sv = q["relevant_symbol_version_ids"][0]
        oid = sv_to_opaque[sv]
        train_pairs.append((f"QUERY: {q['query_text']}\nDOC_ID:", f" {oid}{tok.eos_token}"))
        doc_obj = corpus_by_sv.get(sv)
        if doc_obj is not None:
            train_pairs.append(
                (
                    f"CODE:\n{doc_obj.docstring_or_snippet[:300]}\nDOC_ID:",
                    f" {oid}{tok.eos_token}",
                )
            )

    t_train_start = time.perf_counter()
    losses: list[float] = []
    epochs = 4
    for ep in range(epochs):
        random.shuffle(train_pairs)
        ep_loss = 0.0
        for p_txt, t_txt in train_pairs:
            p_ids = tok(p_txt, add_special_tokens=False)["input_ids"]
            t_ids = tok(t_txt, add_special_tokens=False)["input_ids"]
            inp = torch.tensor([p_ids + t_ids], device="cuda")
            lbl = torch.tensor([[-100] * len(p_ids) + t_ids], device="cuda")
            out = dsi_model(input_ids=inp, labels=lbl)
            loss = out.loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(dsi_model.parameters(), 1.0)
            opt.step()
            opt.zero_grad()
            ep_loss += float(loss.item())
        avg_l = round(ep_loss / max(1, len(train_pairs)), 4)
        losses.append(avg_l)
        print(f"  [B4] epoch {ep + 1}/{epochs} avg_loss={avg_l}")
    train_wall_s = time.perf_counter() - t_train_start

    # Save LoRA adapter safely (safetensors only!)
    ckpt_dir = REPO_ROOT / "artifacts" / "checkpoints" / f"b4_dsi_seed{seed}"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    dsi_model.save_pretrained(str(ckpt_dir), safe_serialization=True)
    adapter_file = ckpt_dir / "adapter_model.safetensors"
    adapter_sha = hashlib.sha256(adapter_file.read_bytes()).hexdigest()
    (MODEL_MANIFEST_DIR / f"b4_dsi_seed{seed}.json").write_text(
        json.dumps(
            {
                "mode": "dsi",
                "base_model_id": QWEN_MODEL_ID,
                "base_revision_sha": QWEN_REVISION,
                "license": "Apache-2.0",
                "finetuning": "bf16_lora_r16",
                "seed": seed,
                "train_pairs": len(train_pairs),
                "opaque_doc_count": len(sv_to_opaque),
                "epochs": epochs,
                "epoch_losses": losses,
                "train_wall_seconds": round(train_wall_s, 3),
                "adapter_safetensors_sha256": adapter_sha,
                "trust_remote_code": False,
                "peak_gpu_vram_mb": round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    dsi_model.eval()
    for sp in splits:
        sp_qs = [q for q in queries if q["split"] == sp]
        recs_b4: list[dict[str, Any]] = []
        for q in sp_qs:
            key = (q["repository_id"], q["commit_sha"])
            docs = by_snap[key]
            by_id = {d.symbol_version_id: d for d in docs}
            by_addr = {d.qualified_address: d for d in docs}
            prompt = f"QUERY: {q['query_text']}\nDOC_ID:"
            t0 = time.perf_counter()
            inputs = tok(prompt, return_tensors="pt", truncation=True, max_length=512).to("cuda")
            with torch.no_grad():
                gen_out = dsi_model.generate(
                    **inputs,
                    max_new_tokens=16,
                    do_sample=False,
                    pad_token_id=tok.eos_token_id,
                )
            gen_txt = tok.decode(
                gen_out[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True
            ).strip().split()[0] if gen_out.shape[1] > inputs["input_ids"].shape[1] else ""
            mapped_sv = opaque_to_sv.get(gen_txt, gen_txt)
            raw_b4 = (
                [
                    RawCandidate(
                        symbol_version_id_or_address=mapped_sv,
                        score=1.0,
                        score_type="dsi_greedy_opaque_id",
                        route="dsi_parametric",
                        is_opaque_id=True,
                    )
                ]
                if gen_txt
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
            val_b4, _rej, reasons = validate_candidates(raw_b4, qctx, by_id, by_addr)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            recs_b4.append(
                {
                    "query_id": q["query_id"],
                    "repository_slug": q["repository_slug"],
                    "split": sp,
                    "category": q["category"],
                    "lexical_class": q["lexical_class"],
                    "origin": q["origin"],
                    "answerable": q["answerable"],
                    "relevant_ids": q["relevant_symbol_version_ids"],
                    "raw_generated_ids": [gen_txt] if gen_txt else [],
                    "raw_invalid_count": reasons.get("NOT_IN_SNAPSHOT", 0),
                    "published_ids": [v.symbol_version_id for v in val_b4],
                    "published_version_violations": sum(
                        1 for v in val_b4 if v.symbol_version_id not in by_id
                    ),
                    "abstained": len(val_b4) == 0,
                    "latency_ms": round(dt_ms, 4),
                }
            )
        peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
        summaries.append(
            _evaluate_predictions(
                "dsi",
                QWEN_MODEL_ID,
                QWEN_REVISION,
                sp,
                seed,
                recs_b4,
                0.0,
                train_wall_s,
                {**hw, "peak_gpu_vram_mb": peak_mb},
                manifest,
                "Static unstructured DSI-style baseline (opaque DOC_XXXXX IDs trained on pre-cutoff train split ONLY). Post-cutoff new/unseen symbols are outside its vocabulary and honestly rejected by post-validation.",
                {
                    "lora_rank": 16,
                    "epochs": epochs,
                    "opaque_doc_count": len(sv_to_opaque),
                    "adapter_safetensors_sha256": adapter_sha,
                    "epoch_losses": losses,
                },
            )
        )
    return summaries


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-dense", action="store_true")
    ap.add_argument("--skip-llm", action="store_true")
    ap.add_argument("--skip-b5", action="store_true")
    ap.add_argument("--only-b4", action="store_true")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    manifest, by_snap, queries = _load_dataset()
    hw = _hardware_info()
    print(f"[runner] Hardware: {json.dumps(hw)}")
    splits = ["val", "test", "test_unseen_repo"]

    all_summaries: list[dict[str, Any]] = []
    if not args.only_b4:
        all_summaries.extend(
            run_b1_b2_b3(manifest, by_snap, queries, hw, splits, skip_dense=args.skip_dense)
        )
    if not args.skip_llm:
        all_summaries.extend(
            run_b4_and_b5(
                manifest,
                by_snap,
                queries,
                hw,
                splits,
                seed=args.seed,
                skip_b5=(args.skip_b5 or args.only_b4),
            )
        )

    index_file = RESULTS_DIR / "index_summary.json"
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    merged_by_key: dict[tuple[str, str, int], dict[str, Any]] = {}
    for p in sorted(RESULTS_DIR.glob("*.summary.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        merged_by_key[(d["mode"], d["split"], int(d["seed"]))] = d
    for d in all_summaries:
        merged_by_key[(d["mode"], d["split"], int(d["seed"]))] = d
    merged_runs = [merged_by_key[k] for k in sorted(merged_by_key)]
    payload = {
        "protocol_id": manifest["protocol_id"],
        "dataset_manifest_sha256": manifest["manifest_sha256"],
        "created_at_utc": datetime.now(UTC).isoformat(),
        "run_count": len(merged_runs),
        "runs": merged_runs,
    }
    payload["index_sha256"] = canonical_sha256(payload)
    index_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"[runner] COMPLETE: {len(merged_runs)} evaluation runs indexed in {index_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

