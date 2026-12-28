"""STRATUM Phase 05 — Reproducible 3-Seed GPU Trainer & Evaluator for B6 (STAIR-style).

Matches B4 dsi_lineage_indexed budget per frozen addendum stratum_eval_v1_addendum_p05.yaml:
  - Base model: Qwen/Qwen2.5-Coder-1.5B-Instruct @ 2e1fd397ee46e1388853d2af2c993145b0f1098a
  - BF16 LoRA r=16, alpha=32, dropout=0.05, q/k/v/o_proj, batch_size=4, lr=3e-4, epochs=2
  - use_kernels=False + reset_kernels() (verified Windows Blackwell sm_120 workaround)
  - Seeds: [13, 42, 1337]
  - Task 1 (1,374 pre-cutoff indexing symbols) + Task 2 (135 x 3 clean v3 train queries)
  - Exact version-scoped SnapshotAddressTrie prefix-constrained beam top-k (beam=5, k=5)
  - Exact UNMASKED full-vocab raw_logprob_sum + length_norm_logprob via batched rescore
  - Separate raw/unconstrained greedy diagnostic + error breakdown
  - val-only abstention calibration strictly excluding rejected Row 4 (q3_8a91ebd1b87f70ab)
  - Preserves ALL v1/v2/v3 datasets, 93 DB rows, and 13 prior LoRA checkpoints untouched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import statistics
import subprocess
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
from stratum_core.retrieval.decoding import (  # noqa: E402
    categorize_raw_prediction,
    summarize_raw_error_breakdown,
)
from stratum_core.retrieval.interfaces import (  # noqa: E402
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
)
from stratum_core.retrieval.trie import SnapshotAddressTrie  # noqa: E402
from stratum_core.retrieval.validation import validate_candidates  # noqa: E402
from stratum_core.training.serialization import (  # noqa: E402
    FORMAT_VERSION,
    PREFIX_PROMPT_DELIMITER,
    build_masked_sequence,
    compute_module_hints,
    format_query_prompt,
    format_target_text,
    parse_generated_address,
)
from stratum_core.training.tasks import build_b6_training_examples  # noqa: E402

DATA_DIR = REPO_ROOT / "data" / "generated" / "phase04_v3"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase04_dataset_manifest_v3.json"
ADDENDUM_PATH = REPO_ROOT / "experiments" / "protocols" / "stratum_eval_v1_addendum_p05.yaml"
RESULTS_DIR = REPO_ROOT / "experiments" / "results" / "phase05_b6_v3"
CKPT_ROOT = REPO_ROOT / "artifacts" / "checkpoints"
MODEL_MANIFEST_PATH = REPO_ROOT / "models" / "manifests" / "b6_stair_v3.json"

EXPECTED_V3_MANIFEST_SHA = "ae43e07ce815e62143085439ed6960ca094e7687ac979722539bc06af69dc666"
EXCLUDED_ROW4_QID = "q3_8a91ebd1b87f70ab"

QWEN_MODEL_ID = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
QWEN_REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"

BEAM_WIDTH = 5
TOP_K = 5
MAX_NEW_TOKENS = 64
MAX_PROMPT_TOKENS = 256
BATCH_SIZE = 4
EPOCHS = 2
LR = 3e-4


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def _hardware() -> dict[str, Any]:
    import torch

    info: dict[str, Any] = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "torch_version": torch.__version__,
        "cuda_available": bool(torch.cuda.is_available()),
    }
    if torch.cuda.is_available():
        info["gpu_name"] = torch.cuda.get_device_name(0)
        info["gpu_total_mb"] = round(
            torch.cuda.get_device_properties(0).total_memory / (1024 * 1024), 1
        )
        info["cuda_capability"] = list(torch.cuda.get_device_capability(0))
    return info


def _fit_val_threshold(
    val_records: list[dict[str, Any]], min_ans_recall: float = 0.90
) -> dict[str, Any]:
    """Fit single scalar abstention threshold strictly on val split (excluding Row 4)."""
    eligible = [r for r in val_records if r["query_id"] != EXCLUDED_ROW4_QID]
    ans_scores = [float(r["top1_score"]) for r in eligible if r["answerable"]]
    neg_scores = [float(r["top1_score"]) for r in eligible if not r["answerable"]]
    if not ans_scores or not neg_scores:
        return {"threshold": None, "reason": "insufficient_val_classes"}

    cand_t = sorted(set(ans_scores + neg_scores))
    mids = [(cand_t[i] + cand_t[i + 1]) / 2.0 for i in range(len(cand_t) - 1)]
    all_t = sorted(set(cand_t + mids + [max(neg_scores) + 1e-6, min(ans_scores) - 1e-6]))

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
        key = (feasible, bal_acc, -far, t, ans_rec)
        if best is None or key > best:
            best = key
            best_stats = {
                "threshold": round(t, 6),
                "score_field": "length_norm_logprob",
                "excluded_query_ids": [EXCLUDED_ROW4_QID],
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


def _aggregate_records(recs: list[dict[str, Any]]) -> dict[str, Any]:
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


def _write_summary(
    stem: str,
    variant: str,
    split: str,
    seed: int,
    records: list[dict[str, Any]],
    train_s: float,
    hw: dict[str, Any],
    manifest: dict[str, Any],
    addendum_sha: str,
    limitations: str,
    extra_config: dict[str, Any],
    calibration: dict[str, Any] | None = None,
    raw_error_breakdown: dict[str, Any] | None = None,
) -> dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    pq_path = RESULTS_DIR / f"{stem}.jsonl"
    pq_text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in records)
    pq_path.write_text(pq_text, encoding="utf-8", newline="\n")
    pq_sha = hashlib.sha256(pq_text.encode("utf-8")).hexdigest()

    overall = _aggregate_records(records)
    by_slice = {
        sl: _aggregate_records([r for r in records if r["slice_type"] == sl])
        for sl in sorted({r["slice_type"] for r in records})
    }
    by_lex = {
        lc: _aggregate_records([r for r in records if r["lexical_class"] == lc])
        for lc in sorted({r["lexical_class"] for r in records})
    }
    by_cat = {
        ct: _aggregate_records([r for r in records if r["category"] == ct])
        for ct in sorted({r["category"] for r in records})
    }
    summary: dict[str, Any] = {
        "stem": stem,
        "dataset_id": manifest["dataset_id"],
        "evaluation_label": manifest["evaluation_label"],
        "mode": "trained_stair",
        "variant": variant,
        "model_id": QWEN_MODEL_ID,
        "model_revision": QWEN_REVISION,
        "split": split,
        "seed": seed,
        "status": "succeeded",
        "protocol_id": "stratum_eval_v1_addendum_p05",
        "protocol_sha256": addendum_sha,
        "parent_protocol_sha256": manifest["protocol_sha256"],
        "dataset_manifest_sha256": manifest["manifest_sha256"],
        "per_query_jsonl": str(pq_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "per_query_sha256": pq_sha,
        "train_wall_seconds": round(train_s, 4),
        "hardware": hw,
        "config": extra_config,
        "calibration": calibration,
        "raw_error_breakdown": raw_error_breakdown,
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
        f"[B6] {stem:46s} R@1={overall['recall_at_1']} R@5={overall['recall_at_5']} "
        f"MRR={overall['mrr_at_10']} nDCG={overall['ndcg_at_10']} "
        f"raw_inv={overall['raw_invalid_identifier_rate']} "
        f"viol={overall['published_version_violations']} "
        f"cov={overall['coverage']} noans_r={overall['no_answer_recall']} "
        f"p50={overall['latency_p50_ms']}ms"
    )
    return summary


def _rescore_unmasked_logprobs(
    model: Any,
    prompt_ids: list[int],
    gen_id_seqs: list[list[int]],
    pad_id: int,
) -> list[tuple[float, float]]:
    """Compute exact UNMASKED full-vocabulary (raw_logprob_sum, length_norm_logprob)."""
    import torch
    import torch.nn.functional as F

    if not gen_id_seqs:
        return []
    full_seqs = [prompt_ids + g for g in gen_id_seqs]
    max_len = max(len(s) for s in full_seqs)
    p_len = len(prompt_ids)
    # Right-pad for exact position indexing after prompt
    inp = torch.full((len(full_seqs), max_len), pad_id, dtype=torch.long, device="cuda")
    att = torch.zeros((len(full_seqs), max_len), dtype=torch.long, device="cuda")
    for row, s in enumerate(full_seqs):
        inp[row, : len(s)] = torch.tensor(s, dtype=torch.long, device="cuda")
        att[row, : len(s)] = 1
    with torch.no_grad():
        logits = model(input_ids=inp, attention_mask=att).logits.float()
    out: list[tuple[float, float]] = []
    for row, g in enumerate(gen_id_seqs):
        if not g:
            out.append((-1e9, -1e9))
            continue
        # logits at pos [p_len - 1 .. p_len + len(g) - 2] predict tokens g[0 .. len(g)-1]
        step_logits = logits[row, p_len - 1 : p_len - 1 + len(g), :]
        logp = F.log_softmax(step_logits, dim=-1)
        tok_t = torch.tensor(g, dtype=torch.long, device="cuda").unsqueeze(1)
        chosen = logp.gather(1, tok_t).squeeze(1)
        raw_sum = float(chosen.sum().item())
        lnorm = raw_sum / max(1, len(g))
        out.append((round(raw_sum, 6), round(lnorm, 6)))
    return out


def _eval_constrained_and_raw(
    model: Any,
    tok: Any,
    q_list: list[dict[str, Any]],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    hints_by_snap: dict[tuple[str, str], list[str]],
    tries_by_snap: dict[tuple[str, str], SnapshotAddressTrie],
    repo_slug_by_id: dict[str, str],
    all_known_addresses: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    import torch

    constrained_recs: list[dict[str, Any]] = []
    raw_recs: list[dict[str, Any]] = []
    raw_cats: list[str] = []

    eos_id = int(tok.eos_token_id)
    pad_id = int(tok.pad_token_id)

    for q in q_list:
        key = (q["repository_id"], q["commit_sha"])
        docs = by_snap[key]
        trie = tries_by_snap[key]
        hints = hints_by_snap[key]
        slug = q.get("repository_slug") or repo_slug_by_id[q["repository_id"]]
        prompt = format_query_prompt(slug, q["query_text"], hints)
        inp = tok(
            prompt,
            return_tensors="pt",
            add_special_tokens=False,
            truncation=True,
            max_length=MAX_PROMPT_TOKENS,
        ).to("cuda")
        prompt_ids = inp["input_ids"][0].tolist()
        p_len = len(prompt_ids)
        by_id = {d.symbol_version_id: d for d in docs}
        by_addr = {d.qualified_address: d for d in docs}
        snap_addrs = set(by_addr.keys())
        gold_ids = set(q["relevant_symbol_version_ids"])
        gold_addrs = {by_id[g].qualified_address for g in gold_ids if g in by_id}
        gid = docs[0].index_generation_id if docs else uuid.uuid4()
        q_ctx = RetrievalQueryContext(
            repository_id=uuid.UUID(q["repository_id"]),
            commit_sha=q["commit_sha"],
            index_generation_id=gid,
            query=q["query_text"],
            mode="trained_stair",
            top_k=TOP_K,
        )

        # 1) Raw / unconstrained greedy diagnostic (identical prompt & checkpoint!)
        t_raw = time.perf_counter()
        with torch.no_grad():
            raw_out = model.generate(
                **inp,
                max_new_tokens=MAX_NEW_TOKENS,
                do_sample=False,
                pad_token_id=pad_id,
                eos_token_id=eos_id,
            )
        raw_ms = round((time.perf_counter() - t_raw) * 1000.0, 3)
        raw_gen_tokens = raw_out[0][p_len:].tolist()
        was_trunc = len(raw_gen_tokens) >= MAX_NEW_TOKENS and eos_id not in raw_gen_tokens
        raw_txt = tok.decode(raw_gen_tokens, skip_special_tokens=True)
        raw_addr = parse_generated_address(raw_txt)
        raw_cat = categorize_raw_prediction(
            raw_addr,
            snapshot_addresses=snap_addrs,
            all_known_addresses=all_known_addresses,
            gold_addresses=gold_addrs,
            was_truncated=was_trunc,
        )
        raw_cats.append(raw_cat)
        raw_cand_list = (
            [
                RawCandidate(
                    symbol_version_id_or_address=raw_addr,
                    score=1.0,
                    score_type="raw_greedy_unconstrained",
                    route="b6_raw_unconstrained",
                )
            ]
            if raw_addr
            else []
        )
        r_val, _r_rej, r_reasons = validate_candidates(raw_cand_list, q_ctx, by_id, by_addr)
        raw_recs.append(
            {
                "query_id": q["query_id"],
                "repository_id": q["repository_id"],
                "repository_slug": slug,
                "commit_sha": q["commit_sha"],
                "split": q["split"],
                "slice_type": q["slice_type"],
                "lexical_class": q["lexical_class"],
                "category": q["category"],
                "origin": q["origin"],
                "answerable": bool(q["answerable"]),
                "relevant_ids": list(q["relevant_symbol_version_ids"]),
                "raw_generated_ids": [raw_addr] if raw_addr else [],
                "raw_invalid_count": r_reasons.get("NOT_IN_SNAPSHOT", 0),
                "raw_error_category": raw_cat,
                "published_ids": [v.symbol_version_id for v in r_val],
                "published_version_violations": 0,
                "abstained": len(r_val) == 0,
                "top1_score": 1.0 if r_val else -999.0,
                "latency_ms": raw_ms,
            }
        )

        # 2) Version-scoped prefix-trie constrained beam top-k decoding
        def _prefix_fn(
            _batch_id: int,
            sent: Any,
            _p_len: int = p_len,
            _trie: SnapshotAddressTrie = trie,
        ) -> list[int]:
            gen = sent[_p_len:].tolist()
            allowed = _trie.allowed_next_tokens(gen)
            return list(allowed) if allowed else [eos_id]

        t_c = time.perf_counter()
        if trie.is_empty:
            c_seqs: list[list[int]] = []
        else:
            with torch.no_grad():
                c_out = model.generate(
                    **inp,
                    max_new_tokens=MAX_NEW_TOKENS,
                    num_beams=BEAM_WIDTH,
                    num_return_sequences=min(TOP_K, BEAM_WIDTH),
                    do_sample=False,
                    prefix_allowed_tokens_fn=_prefix_fn,
                    pad_token_id=pad_id,
                    eos_token_id=eos_id,
                    early_stopping=True,
                )
            c_seqs = []
            for row_t in c_out:
                gt = row_t[p_len:].tolist()
                # Trim right after first EOS so rescore length is exact
                if eos_id in gt:
                    gt = gt[: gt.index(eos_id) + 1]
                c_seqs.append(gt)

        scores_unmasked = _rescore_unmasked_logprobs(model, prompt_ids, c_seqs, pad_id)
        c_ms = round((time.perf_counter() - t_c) * 1000.0, 3)

        # Deduplicate resolved addresses keeping highest length-norm unmasked logprob
        best_by_addr: dict[str, tuple[float, float]] = {}
        raw_gen_addrs: list[str] = []
        for gt, (raw_sum, lnorm) in zip(c_seqs, scores_unmasked, strict=True):
            addr = trie.resolve_token_sequence(gt)
            if addr is None:
                continue
            raw_gen_addrs.append(addr)
            prev = best_by_addr.get(addr)
            if prev is None or (lnorm, raw_sum) > prev:
                best_by_addr[addr] = (lnorm, raw_sum)

        ranked_addrs = sorted(
            best_by_addr.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0])
        )[:TOP_K]
        c_raw = [
            RawCandidate(
                symbol_version_id_or_address=addr,
                score=lnorm,
                score_type="length_norm_logprob",
                route="stair_constrained_trie",
            )
            for addr, (lnorm, _raw_sum) in ranked_addrs
        ]
        c_val, _c_rej, c_reasons = validate_candidates(c_raw, q_ctx, by_id, by_addr)
        top1_lnorm = ranked_addrs[0][1][0] if ranked_addrs else -999.0
        top1_rawsum = ranked_addrs[0][1][1] if ranked_addrs else -999.0
        constrained_recs.append(
            {
                "query_id": q["query_id"],
                "repository_id": q["repository_id"],
                "repository_slug": slug,
                "commit_sha": q["commit_sha"],
                "split": q["split"],
                "slice_type": q["slice_type"],
                "lexical_class": q["lexical_class"],
                "category": q["category"],
                "origin": q["origin"],
                "answerable": bool(q["answerable"]),
                "relevant_ids": list(q["relevant_symbol_version_ids"]),
                "raw_generated_ids": raw_gen_addrs,
                "raw_invalid_count": c_reasons.get("NOT_IN_SNAPSHOT", 0),
                "raw_unconstrained_addr": raw_addr,
                "raw_unconstrained_category": raw_cat,
                "published_ids": [v.symbol_version_id for v in c_val],
                "published_version_violations": 0,
                "abstained": len(c_val) == 0,
                "top1_score": top1_lnorm,
                "top1_raw_logprob_sum": top1_rawsum,
                "top1_length_norm_logprob": top1_lnorm,
                "latency_ms": c_ms,
            }
        )

    return constrained_recs, raw_recs, summarize_raw_error_breakdown(raw_cats)


def _verify_reload_subprocess(seed: int) -> int:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    ckpt_dir = CKPT_ROOT / f"b6_stair_v3_seed{seed}"
    mpath = ckpt_dir / "training_manifest.json"
    meta = json.loads(mpath.read_text(encoding="utf-8"))
    actual_sha = _sha256_file(ckpt_dir / "adapter_model.safetensors")
    if actual_sha != meta["adapter_safetensors_sha256"]:
        raise RuntimeError(f"Seed {seed} adapter SHA mismatch on reload!")
    tok = AutoTokenizer.from_pretrained(QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False)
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
    model = PeftModel.from_pretrained(base, str(ckpt_dir))
    model.eval()
    inp = tok("REPO: encode/httpx\nHIERARCHY_HINTS: httpx\nQUERY: test\nADDRESS:", return_tensors="pt").to("cuda")
    with torch.no_grad():
        out = model.generate(**inp, max_new_tokens=8, do_sample=False, pad_token_id=tok.eos_token_id)
    print(f"[B6-reload] seed={seed} OK sha={actual_sha[:12]}... gen_len={out.shape[1] - inp['input_ids'].shape[1]}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[13, 42, 1337])
    ap.add_argument("--verify-reload", type=int, default=None)
    args = ap.parse_args()

    if args.verify_reload is not None:
        return _verify_reload_subprocess(args.verify_reload)

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    addendum_sha = _sha256_file(ADDENDUM_PATH)
    manifest, by_snap, queries = _load_v3()
    hw = _hardware()
    print(f"[B6] Hardware: {hw}")
    print(f"[B6] Addendum SHA: {addendum_sha}")
    print(f"[B6] Dataset manifest SHA: {manifest['manifest_sha256']}")

    # Strict leak-proof Task 1 + Task 2 construction
    examples, task_audit = build_b6_training_examples(
        manifest,
        by_snap,
        queries,
        query_upsample=3,
        max_snippet_chars=200,
        expected_manifest_sha256=EXPECTED_V3_MANIFEST_SHA,
    )
    print(f"[B6] Task audit: {json.dumps(task_audit)}")

    repo_slug_by_id = {
        str(rm["repository_id"]): str(rm.get("repository_slug") or rm["repository_id"])
        for rm in manifest["repositories"]
    }
    all_known_addresses = {
        d.qualified_address for docs in by_snap.values() for d in docs
    }

    tok = AutoTokenizer.from_pretrained(
        QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False
    )
    if tok.pad_token_id is None:
        tok.pad_token_id = tok.eos_token_id
    tok.padding_side = "left"
    tok_fp = hashlib.sha256(
        f"{QWEN_MODEL_ID}:{QWEN_REVISION}:{tok.vocab_size}:{tok.eos_token_id}".encode("utf-8")
    ).hexdigest()

    # Precompute label-free module hints & exact SnapshotAddressTrie per snapshot
    hints_by_snap: dict[tuple[str, str], list[str]] = {}
    tries_by_snap: dict[tuple[str, str], SnapshotAddressTrie] = {}
    for key, docs in sorted(by_snap.items()):
        hints_by_snap[key] = compute_module_hints(docs)
        gid = docs[0].index_generation_id
        tries_by_snap[key] = SnapshotAddressTrie(
            repository_id=uuid.UUID(key[0]),
            commit_sha=key[1],
            index_generation_id=gid,
            addresses=[d.qualified_address for d in docs],
            tokenizer=tok,
            prompt_context_suffix=PREFIX_PROMPT_DELIMITER,
            format_version=FORMAT_VERSION,
        )
        print(
            f"  [trie] {key[0][:8]}@{key[1][:8]} addrs={tries_by_snap[key].address_count} "
            f"bmerge_fb={tries_by_snap[key].boundary_merge_fallbacks}"
        )

    all_summaries: list[dict[str, Any]] = []
    model_manifest: dict[str, Any] = {
        "model_key": "b6_stair_v3",
        "mode": "trained_stair",
        "role": "research_candidate",
        "architecture": "qwen2.5_coder_1.5b_lora_stair_addr_v1",
        "base_model_id": QWEN_MODEL_ID,
        "base_model_revision": QWEN_REVISION,
        "license_id": "Apache-2.0",
        "target_format_version": FORMAT_VERSION,
        "tokenizer_sha256": tok_fp,
        "dataset_id": manifest["dataset_id"],
        "dataset_manifest_sha256": manifest["manifest_sha256"],
        "addendum_sha256": addendum_sha,
        "task_audit": task_audit,
        "seeds": {},
        "created_at_utc": datetime.now(UTC).isoformat(),
    }

    train_qs_unique = [q for q in queries if q["split"] == "train" and q["answerable"]]
    row4_recomputed: dict[str, Any] = {}

    for seed in args.seeds:
        print(f"\n================ [B6 seed={seed}] ================")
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
        opt = torch.optim.AdamW(model.parameters(), lr=LR)

        pair_list = [(ex.prompt, format_target_text(ex.target_address, tok.eos_token)) for ex in examples]
        losses: list[float] = []
        t_tr = time.perf_counter()
        for ep in range(EPOCHS):
            random.shuffle(pair_list)
            tot_l = 0.0
            steps = 0
            for i in range(0, len(pair_list), BATCH_SIZE):
                chunk = pair_list[i : i + BATCH_SIZE]
                seqs: list[list[int]] = []
                lbls: list[list[int]] = []
                for p_txt, t_txt in chunk:
                    p_ids = tok(p_txt, add_special_tokens=False)["input_ids"]
                    t_ids = tok(t_txt, add_special_tokens=False)["input_ids"]
                    inp_s, lbl_s = build_masked_sequence(
                        p_ids, t_ids, max_prompt_tokens=MAX_PROMPT_TOKENS
                    )
                    seqs.append(inp_s)
                    lbls.append(lbl_s)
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
            print(f"  [B6 seed={seed}] ep {ep+1}/{EPOCHS} loss={avg_l}")
        train_s = round(time.perf_counter() - t_tr, 3)
        peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)

        ckpt_dir = CKPT_ROOT / f"b6_stair_v3_seed{seed}"
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(ckpt_dir), safe_serialization=True)
        adapter_sha = _sha256_file(ckpt_dir / "adapter_model.safetensors")

        model.eval()
        # Train-anchor diagnostic on sample of 40 train queries (fast sanity check)
        tr_sample = train_qs_unique[:40]
        tr_c, tr_r, tr_rbrk = _eval_constrained_and_raw(
            model, tok, tr_sample, by_snap, hints_by_snap, tries_by_snap,
            repo_slug_by_id, all_known_addresses,
        )
        tr_diag = {
            "sample_n": len(tr_sample),
            "constrained_r1": _aggregate_records(tr_c)["recall_at_1"],
            "constrained_r5": _aggregate_records(tr_c)["recall_at_5"],
            "raw_r1": _aggregate_records(tr_r)["recall_at_1"],
            "raw_invalid_rate": tr_rbrk["invalid_rate"],
        }
        print(f"  [B6 seed={seed}] TRAIN_ANCHOR={tr_diag}")

        # Evaluate val, test, test_unseen_repo
        by_split_c: dict[str, list[dict[str, Any]]] = {}
        by_split_r: dict[str, list[dict[str, Any]]] = {}
        by_split_rbrk: dict[str, dict[str, Any]] = {}
        for sp in ("val", "test", "test_unseen_repo"):
            sp_qs = [q for q in queries if q["split"] == sp]
            c_recs, r_recs, r_brk = _eval_constrained_and_raw(
                model, tok, sp_qs, by_snap, hints_by_snap, tries_by_snap,
                repo_slug_by_id, all_known_addresses,
            )
            by_split_c[sp] = c_recs
            by_split_r[sp] = r_recs
            by_split_rbrk[sp] = r_brk

        # Fit val-only abstention threshold strictly excluding Row 4
        cal = _fit_val_threshold(by_split_c["val"], min_ans_recall=0.90)
        thresh = cal.get("threshold")
        print(f"  [B6 seed={seed}] VAL_CAL (ex-Row4)={cal}")

        lim = (
            "Diagnostic v3 benchmark (copied_docstring_wrapped + lexical_structural + "
            "out-of-domain negatives). STAIR-style adaptation on Qwen2.5-Coder-1.5B-Instruct "
            "(original SearchTome/STAIR artifacts unavailable). Label-free top-level module "
            "hints in query prompt. Row 4 excluded from val calibration."
        )
        cfg_meta = {
            "lora_r": 16,
            "lora_alpha": 32,
            "lora_dropout": 0.05,
            "batch_size": BATCH_SIZE,
            "epochs": EPOCHS,
            "lr": LR,
            "beam_width": BEAM_WIDTH,
            "top_k": TOP_K,
            "max_new_tokens": MAX_NEW_TOKENS,
            "target_format_version": FORMAT_VERSION,
            "adapter_safetensors_sha256": adapter_sha,
            "loss_curve": losses,
            "peak_gpu_vram_mb": peak_mb,
            "train_anchor_diagnostic": tr_diag,
        }

        seed_sums: dict[str, Any] = {}
        for sp in ("val", "test", "test_unseen_repo"):
            # Uncalibrated constrained
            s_u = _write_summary(
                f"b6_constrained_uncal_{sp}_seed{seed}",
                "stair_constrained_uncal",
                sp, seed, by_split_c[sp], train_s,
                {**hw, "peak_gpu_vram_mb": peak_mb}, manifest, addendum_sha, lim, cfg_meta,
            )
            # Val-calibrated constrained
            c_cal = _apply_threshold(by_split_c[sp], thresh)
            s_c = _write_summary(
                f"b6_constrained_valcal_{sp}_seed{seed}",
                "stair_constrained_valcal",
                sp, seed, c_cal, train_s,
                {**hw, "peak_gpu_vram_mb": peak_mb}, manifest, addendum_sha, lim, cfg_meta,
                calibration=cal,
            )
            # Raw unconstrained diagnostic
            s_raw = _write_summary(
                f"b6_raw_unconstrained_{sp}_seed{seed}",
                "stair_raw_unconstrained",
                sp, seed, by_split_r[sp], train_s,
                {**hw, "peak_gpu_vram_mb": peak_mb}, manifest, addendum_sha, lim, cfg_meta,
                raw_error_breakdown=by_split_rbrk[sp],
            )
            seed_sums[sp] = {
                "constrained_uncal": s_u["overall"],
                "constrained_valcal": s_c["overall"],
                "raw_unconstrained": s_raw["overall"],
                "raw_error_breakdown": by_split_rbrk[sp],
            }
            all_summaries.extend([s_u, s_c, s_raw])

        # Record non-destructive Row-4-excluded val recomputation
        val_ex_r4_u = [r for r in by_split_c["val"] if r["query_id"] != EXCLUDED_ROW4_QID]
        val_ex_r4_c = _apply_threshold(val_ex_r4_u, thresh)
        row4_recomputed[f"seed{seed}"] = {
            "excluded_query_id": EXCLUDED_ROW4_QID,
            "constrained_uncal_val_ex_r4": _aggregate_records(val_ex_r4_u),
            "constrained_valcal_val_ex_r4": _aggregate_records(val_ex_r4_c),
        }

        (ckpt_dir / "training_manifest.json").write_text(
            json.dumps(
                {
                    "checkpoint_key": f"b6_stair_v3_seed{seed}",
                    "mode": "trained_stair",
                    "base_model_id": QWEN_MODEL_ID,
                    "base_model_revision": QWEN_REVISION,
                    "license_id": "Apache-2.0",
                    "adapter_safetensors_sha256": adapter_sha,
                    "tokenizer_sha256": tok_fp,
                    "target_format_version": FORMAT_VERSION,
                    "dataset_id": manifest["dataset_id"],
                    "dataset_manifest_sha256": manifest["manifest_sha256"],
                    "protocol_sha256": addendum_sha,
                    "seed": seed,
                    "loss_curve": losses,
                    "train_wall_seconds": train_s,
                    "peak_gpu_vram_mb": peak_mb,
                    "train_anchor_diagnostic": tr_diag,
                    "calibration": cal,
                    "created_at_utc": datetime.now(UTC).isoformat(),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        model_manifest["seeds"][str(seed)] = {
            "checkpoint_dir": str(ckpt_dir.relative_to(REPO_ROOT)).replace("\\", "/"),
            "adapter_safetensors_sha256": adapter_sha,
            "train_wall_seconds": train_s,
            "peak_gpu_vram_mb": peak_mb,
            "loss_curve": losses,
            "train_anchor_diagnostic": tr_diag,
            "calibration": cal,
            "splits": seed_sums,
        }

        del model, base, opt
        torch.cuda.empty_cache()

        # Fresh-process reload verification
        rc = subprocess.run(
            [sys.executable, __file__, "--verify-reload", str(seed)], check=False
        ).returncode
        if rc != 0:
            raise RuntimeError(f"Fresh-process reload verification failed for seed {seed}")

    # Compute 3-seed aggregate mean & std across key metrics
    agg_stats: dict[str, Any] = {}
    for variant_key in ("constrained_uncal", "constrained_valcal", "raw_unconstrained"):
        agg_stats[variant_key] = {}
        for sp in ("val", "test", "test_unseen_repo"):
            rows = [model_manifest["seeds"][str(sd)]["splits"][sp][variant_key] for sd in args.seeds]
            agg_stats[variant_key][sp] = {}
            for mkey in (
                "recall_at_1",
                "recall_at_5",
                "mrr_at_10",
                "ndcg_at_10",
                "raw_invalid_identifier_rate",
                "published_version_violations",
                "coverage",
                "no_answer_recall",
            ):
                vals = [float(r[mkey]) for r in rows if r.get(mkey) is not None]
                if vals:
                    agg_stats[variant_key][sp][mkey] = {
                        "mean": round(statistics.mean(vals), 4),
                        "std": round(statistics.pstdev(vals), 4) if len(vals) > 1 else 0.0,
                        "values": vals,
                    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "aggregate_b6_v3.json").write_text(
        json.dumps(
            {
                "dataset_id": manifest["dataset_id"],
                "addendum_sha256": addendum_sha,
                "seeds": args.seeds,
                "run_count": len(all_summaries),
                "aggregate_mean_std": agg_stats,
                "created_at_utc": datetime.now(UTC).isoformat(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (RESULTS_DIR / "row4_excluded_val_recomputed.json").write_text(
        json.dumps(row4_recomputed, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    MODEL_MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MODEL_MANIFEST_PATH.write_text(
        json.dumps(model_manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"\n[B6] COMPLETE: {len(all_summaries)} runs written to {RESULTS_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
