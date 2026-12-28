#!/usr/bin/env python3
"""Phase 09 Stage B — Full resumable GPU evaluation & training suite.

Strictly runs against frozen, human-signed stratum_py_real_final_v2
(manifest_sha256=4a12fed531fb5ffdb29763b84cd2ba5a3de05d832b3708bd7e1d8a091f1675b0).
Preserves ALL 120 prior evaluation_runs, 8 checkpoints, and v1-v3 artifacts untouched.

Arms executed (seeds [13, 42, 1337] for stochastic arms):
  - B5_zero_shot        (base Qwen2.5-Coder-1.5B-Instruct, constrained trie)
  - B4_dsi_strict       (existing verified dsi_strict_v1_compat_seed{s})
  - B4_dsi_lineage      (existing verified dsi_lineage_indexed_seed{s})
  - B6_trained_stair    (existing verified b6_stair_v3_seed{s}; constrained val-cal + uncal)
  - B6_raw_beam5_diag   (matched beam-5 raw unconstrained diagnostic on B6)
  - A1_no_structure     (GENUINE s0 LoRA training without path/AST hierarchy hints; bare leaf target)
  - B7_naive_no_replay  (s0->s1 delta, 2 epochs, replay=0.0, from b6_stair_v3_seed{s})
  - B7_naive_matched    (s0->s1 delta, step-budget matched to P1_selective, replay=0.0)
  - P1_selective        (s0->s1 delta + stratified replay max=120 from pre-cutoff seen repos)
  - A2_no_dynamic       (P1_selective parametric-only + val-calibrated abstention)
  - A3_fixed_router     (P1_selective + versioned dynamic BM25 + fixed equal-weight RRF)
  - A4_no_replay        (B7_naive_matched + versioned dynamic BM25 + val-calibrated adaptive router)
  - P1_full_adaptive    (P1_selective + versioned dynamic BM25 + val-calibrated adaptive router)
  - A5_no_trie_diag     (matched beam-5 raw unconstrained offline diag on P1_selective)
  - B8_full_rebuild     (cand-03 pluggy s0+s1+s2 full index + fresh LoRA retrain from base LM)

Resumable: skips any step whose JSONL + summary JSON already exists under
experiments/results/phase09_final_v2/.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import random
import re
import sys
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_core.evaluation.metrics import QueryOutcome, aggregate_outcomes  # noqa: E402
from stratum_core.memory.dynamic import (  # noqa: E402
    ActiveSymbolInput,
    AnchorSymbolState,
    compute_dynamic_membership,
    compute_entry_features,
    search_dynamic_entries,
)
from stratum_core.memory.replay import (  # noqa: E402
    ReplayBudget,
    ReplayItem,
    sample_stratified_replay,
)
from stratum_core.retrieval.baselines.hybrid import rrf_fuse_candidates  # noqa: E402
from stratum_core.retrieval.interfaces import (  # noqa: E402
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
)
from stratum_core.retrieval.router import (  # noqa: E402
    RouterPolicy,
    extract_query_signals,
    route_adaptive_p1,
)
from stratum_core.retrieval.trie import SnapshotAddressTrie  # noqa: E402
from stratum_core.retrieval.validation import validate_candidates  # noqa: E402
from stratum_core.training.serialization import (  # noqa: E402
    PREFIX_PROMPT_DELIMITER,
    TARGET_PREFIX_SPACE,
    build_masked_sequence,
    compute_module_hints,
    format_indexing_prompt,
    format_query_prompt,
    format_target_text,
)

DATA_DIR = REPO_ROOT / "data" / "generated" / "phase09_final_v2"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase09_dataset_manifest_v2.json"
SIGNED_PATH = REPO_ROOT / "data" / "manifests" / "phase09_human_review_signed_v2.json"
OUT_DIR = REPO_ROOT / "experiments" / "results" / "phase09_final_v2"
CKPT_ROOT = REPO_ROOT / "artifacts" / "checkpoints"
P09_CKPT_ROOT = CKPT_ROOT / "phase09_v2"
V3_QUERIES_PATH = REPO_ROOT / "data" / "generated" / "phase04_v3" / "queries.jsonl"

QWEN_MODEL_ID = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
QWEN_REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"

SEEDS = [13, 42, 1337]
SEEN_SLUGS = ("pallets/click", "encode/httpx", "pytest-dev/pluggy")
PLUGGY_SLUG = "pytest-dev/pluggy"
BEAM_WIDTH = 5
TOP_K = 5
MAX_NEW_TOKENS = 64
MAX_PROMPT_TOKENS = 256
BATCH_SIZE = 4
LR = 1e-4
EPOCHS_UPDATE = 2
_DOC_RE = re.compile(r"^DOC_\d{5}$")


@dataclass(frozen=True)
class _InMemDynEntry:
    symbol_version_id: str
    qualified_address: str
    doc_len: int
    term_freqs_json: dict[str, int]
    membership_reason: str
    change_provenance_json: dict[str, Any]
    reused_from_revision_id: str | None = None


def _log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sha256_file(p: Path) -> str:
    return _sha256_bytes(p.read_bytes())


def _free_gpu() -> None:
    import torch

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _rss_mb() -> float:
    try:
        import psutil

        return round(psutil.Process().memory_info().rss / (1024 * 1024), 1)
    except Exception:
        return 0.0


def _dir_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _load_v2() -> tuple[
    dict[str, Any],
    dict[tuple[str, str], list[CandidateDocument]],
    dict[tuple[str, int], tuple[str, str]],
    list[dict[str, Any]],
]:
    manifest = json.loads(MANIFEST_PATH.read_text("utf-8"))
    signed = json.loads(SIGNED_PATH.read_text("utf-8"))
    assert signed["status"] == "human_reviewed_approved"
    assert signed["reviewer_signoff"]["approved_packet_sha256"] == "f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c"
    assert _sha256_file(DATA_DIR / "queries.jsonl") == manifest["queries_jsonl_sha256"]

    by_snap: dict[tuple[str, str], list[CandidateDocument]] = {}
    slug_idx_to_key: dict[tuple[str, int], tuple[str, str]] = {}
    gen_cache: dict[tuple[str, str], uuid.UUID] = {}
    for line in (DATA_DIR / "corpus.jsonl").open("r", encoding="utf-8"):
        r = json.loads(line)
        key = (r["repository_id"], r["commit_sha"])
        slug_idx_to_key[(r["repository_slug"], r["chain_index"])] = key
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
    return manifest, by_snap, slug_idx_to_key, queries


def _load_base_lm() -> Any:
    import torch
    from transformers import AutoModelForCausalLM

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
    return base


def _load_tokenizer() -> Any:
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False)
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    return tok


def _fit_val_threshold(val_records: list[dict[str, Any]], min_ans_recall: float = 0.85) -> dict[str, Any]:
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
                "val_answerable_coverage": round(ar, 6),
                "val_no_answer_recall": round(nr, 6),
                "val_balanced_accuracy": round(ba, 6),
                "val_false_accept_rate": round(far, 6),
            }
    return best_stats


def _summarize_records(records: list[dict[str, Any]], split: str, *, threshold: float | None = None) -> dict[str, Any]:
    outcomes = []
    for r in records:
        abstain = bool(r.get("abstained", False)) or (threshold is not None and float(r["top1_score"]) < threshold)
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
                raw_generated_ids=tuple(r.get("raw_generated_ids", r["candidate_ids"])[:TOP_K]),
                raw_invalid_count=int(r.get("raw_invalid_count", 0)),
                published_ids=pub,
                published_version_violations=int(r.get("published_version_violations", 0)),
                abstained=len(pub) == 0,
                latency_ms=float(r["latency_ms"]),
            )
        )
    return aggregate_outcomes(outcomes)


def _save_run(run_key: str, split: str, records: list[dict[str, Any]], meta: dict[str, Any], cal: dict[str, Any] | None = None) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    jb = ("\n".join(json.dumps(r, sort_keys=True) for r in records) + "\n").encode("utf-8")
    (OUT_DIR / f"{run_key}_{split}.jsonl").write_bytes(jb)
    t_val = cal.get("threshold") if cal else None
    summary = {
        "run_key": run_key,
        "split": split,
        "jsonl_sha256": _sha256_bytes(jb),
        "created_at_utc": datetime.now(UTC).isoformat(),
        "calibration": cal,
        "metrics_uncalibrated": _summarize_records(records, split, threshold=None),
        "metrics_val_calibrated": _summarize_records(records, split, threshold=t_val) if cal else None,
        **meta,
    }
    (OUT_DIR / f"{run_key}_{split}.summary.json").write_text(json.dumps(summary, indent=2) + "\n", "utf-8")


def _exists(run_key: str, split: str) -> bool:
    return (OUT_DIR / f"{run_key}_{split}.jsonl").exists() and (OUT_DIR / f"{run_key}_{split}.summary.json").exists()


def _eval_stair_constrained(
    model: Any,
    tok: Any,
    qs: list[dict[str, Any]],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    hints_by_snap: dict[tuple[str, str], list[str]],
    tries_by_snap: dict[tuple[str, str], SnapshotAddressTrie],
    *,
    raw_unconstrained: bool = False,
) -> list[dict[str, Any]]:
    import torch
    import torch.nn.functional as F

    eos_id = int(tok.eos_token_id)
    pad_id = int(tok.pad_token_id)
    recs: list[dict[str, Any]] = []
    for q in qs:
        key = (q["repository_id"], q["commit_sha"])
        docs = by_snap[key]
        trie = tries_by_snap[key]
        by_id = {d.symbol_version_id: d for d in docs}
        by_addr = {d.qualified_address: d for d in docs}
        prompt = format_query_prompt(q["repository_slug"], q["query_text"], hints_by_snap[key])
        inp = tok(prompt, return_tensors="pt", add_special_tokens=False, truncation=True, max_length=MAX_PROMPT_TOKENS).to("cuda")
        prompt_ids = inp["input_ids"][0].tolist()
        p_len = len(prompt_ids)
        q_ctx = RetrievalQueryContext(
            repository_id=uuid.UUID(q["repository_id"]),
            commit_sha=q["commit_sha"],
            index_generation_id=docs[0].index_generation_id,
            query=q["query_text"],
            mode="raw_beam5" if raw_unconstrained else "trained_stair",
            top_k=TOP_K,
        )

        def _prefix_fn(_bid: int, sent: Any, _pl: int = p_len, _tr: SnapshotAddressTrie = trie) -> list[int]:
            allowed = _tr.allowed_next_tokens(sent[_pl:].tolist())
            return list(allowed) if allowed else [eos_id]

        t0 = time.perf_counter()
        with torch.no_grad():
            gen_kwargs: dict[str, Any] = {
                "max_new_tokens": MAX_NEW_TOKENS,
                "num_beams": BEAM_WIDTH,
                "num_return_sequences": TOP_K,
                "do_sample": False,
                "max_time": 12.0,
                "pad_token_id": pad_id,
                "eos_token_id": eos_id,
                "early_stopping": True,
            }
            if not raw_unconstrained:
                gen_kwargs["prefix_allowed_tokens_fn"] = _prefix_fn
            out = model.generate(**inp, **gen_kwargs)

        seqs: list[list[int]] = []
        raw_texts: list[str] = []
        for row_t in out:
            gt = row_t[p_len:].tolist()
            if eos_id in gt:
                gt = gt[: gt.index(eos_id) + 1]
            seqs.append(gt)
            raw_texts.append(tok.decode(gt, skip_special_tokens=True).strip().splitlines()[0].strip() if gt else "")

        if raw_unconstrained:
            dt_ms = (time.perf_counter() - t0) * 1000.0
            raw_c = [RawCandidate(symbol_version_id_or_address=t, score=float(TOP_K - i), score_type="rank_score", route="raw_beam5") for i, t in enumerate(raw_texts)]
            val_c, _rj, rsn = validate_candidates(raw_c, q_ctx, by_id, by_addr)
            inv_n = int(rsn.get("NOT_IN_SNAPSHOT", 0)) + int(rsn.get("MALFORMED", 0))
            recs.append({
                "query_id": q["query_id"], "query_family_id": q["query_family_id"],
                "semantic_cluster_id": q["semantic_cluster_id"], "repository_slug": q["repository_slug"],
                "commit_sha": q["commit_sha"], "chain_index": q["chain_index"],
                "split": q["split"], "category": q["category"], "lexical_class": q["lexical_class"],
                "origin": q["origin"], "in_prior_v3_train_queries": q["in_prior_v3_train_queries"],
                "answerable": bool(q["answerable"]), "relevant_ids": list(q["relevant_symbol_version_ids"]),
                "raw_generated_ids": raw_texts[:TOP_K],
                "raw_invalid_count": 1 if (not raw_texts or raw_texts[0] not in by_addr) else 0,
                "raw_invalid_slots": inv_n,
                "candidate_ids": [v.symbol_version_id for v in val_c],
                "candidate_scores": [round(v.score, 6) for v in val_c],
                "top1_score": round(val_c[0].score, 6) if val_c else -999.0,
                "published_version_violations": 0,
                "abstained": len(val_c) == 0,
                "latency_ms": round(dt_ms, 3),
            })
            continue

        best_by_addr: dict[str, float] = {}
        if seqs:
            full_s = [prompt_ids + g for g in seqs]
            ml = max(len(s) for s in full_s)
            inp_s = torch.full((len(full_s), ml), pad_id, dtype=torch.long, device="cuda")
            att_s = torch.zeros((len(full_s), ml), dtype=torch.long, device="cuda")
            for ri, s in enumerate(full_s):
                inp_s[ri, : len(s)] = torch.tensor(s, dtype=torch.long, device="cuda")
                att_s[ri, : len(s)] = 1
            with torch.no_grad():
                logits = model(input_ids=inp_s, attention_mask=att_s).logits.float()
            for ri, g in enumerate(seqs):
                addr = trie.resolve_token_sequence(g)
                if addr is None or not g:
                    continue
                sl = logits[ri, p_len - 1 : p_len - 1 + len(g), :]
                lp = F.log_softmax(sl, dim=-1)
                tk = torch.tensor(g, dtype=torch.long, device="cuda").unsqueeze(1)
                lnorm = float(lp.gather(1, tk).squeeze(1).sum().item()) / max(1, len(g))
                if addr not in best_by_addr or lnorm > best_by_addr[addr]:
                    best_by_addr[addr] = round(lnorm, 6)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        ranked = sorted(best_by_addr.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_K]
        raw_c = [RawCandidate(symbol_version_id_or_address=a, score=sc, score_type="length_norm_logprob", route="stair_trie") for a, sc in ranked]
        val_c, _rj, rsn = validate_candidates(raw_c, q_ctx, by_id, by_addr)
        recs.append({
            "query_id": q["query_id"], "query_family_id": q["query_family_id"],
            "semantic_cluster_id": q["semantic_cluster_id"], "repository_slug": q["repository_slug"],
            "commit_sha": q["commit_sha"], "chain_index": q["chain_index"],
            "split": q["split"], "category": q["category"], "lexical_class": q["lexical_class"],
            "origin": q["origin"], "in_prior_v3_train_queries": q["in_prior_v3_train_queries"],
            "answerable": bool(q["answerable"]), "relevant_ids": list(q["relevant_symbol_version_ids"]),
            "raw_generated_ids": [a for a, _ in ranked],
            "raw_invalid_count": rsn.get("NOT_IN_SNAPSHOT", 0),
            "candidate_ids": [v.symbol_version_id for v in val_c],
            "candidate_scores": [round(v.score, 6) for v in val_c],
            "top1_score": round(val_c[0].score, 6) if val_c else -999.0,
            "published_version_violations": 0,
            "abstained": len(val_c) == 0,
            "latency_ms": round(dt_ms, 3),
        })
    return recs


def _eval_no_structure_a1(
    model: Any,
    tok: Any,
    qs: list[dict[str, Any]],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
) -> list[dict[str, Any]]:
    """Genuine A1_no_structure evaluation: NO repo/path/module hints, bare symbol-name trie."""
    import torch
    import torch.nn.functional as F

    eos_id = int(tok.eos_token_id)
    pad_id = int(tok.pad_token_id)
    name_tries: dict[tuple[str, str], SnapshotAddressTrie] = {}
    name_to_docs: dict[tuple[str, str], dict[str, list[CandidateDocument]]] = {}
    for k, docs in by_snap.items():
        nm: dict[str, list[CandidateDocument]] = defaultdict(list)
        for d in docs:
            nm[d.symbol_name].append(d)
        name_to_docs[k] = nm
        name_tries[k] = SnapshotAddressTrie(
            repository_id=docs[0].repository_id,
            commit_sha=docs[0].commit_sha,
            index_generation_id=docs[0].index_generation_id,
            addresses=sorted(nm.keys()),
            tokenizer=tok,
            prompt_context_suffix="\nSymbol:",
            format_version="a1_bare_name",
        )

    recs: list[dict[str, Any]] = []
    for q in qs:
        key = (q["repository_id"], q["commit_sha"])
        docs = by_snap[key]
        trie = name_tries[key]
        by_id = {d.symbol_version_id: d for d in docs}
        by_addr = {d.qualified_address: d for d in docs}
        prompt = f"Query: {q['query_text']}\nSymbol:"
        inp = tok(prompt, return_tensors="pt", add_special_tokens=False, truncation=True, max_length=MAX_PROMPT_TOKENS).to("cuda")
        prompt_ids = inp["input_ids"][0].tolist()
        p_len = len(prompt_ids)
        q_ctx = RetrievalQueryContext(
            repository_id=uuid.UUID(q["repository_id"]), commit_sha=q["commit_sha"],
            index_generation_id=docs[0].index_generation_id, query=q["query_text"],
            mode="A1_no_structure", top_k=TOP_K,
        )

        def _pfn(_bid: int, sent: Any, _pl: int = p_len, _tr: SnapshotAddressTrie = trie) -> list[int]:
            allowed = _tr.allowed_next_tokens(sent[_pl:].tolist())
            return list(allowed) if allowed else [eos_id]

        t0 = time.perf_counter()
        with torch.no_grad():
            out = model.generate(
                **inp, max_new_tokens=32, num_beams=BEAM_WIDTH, num_return_sequences=TOP_K,
                do_sample=False, max_time=10.0, prefix_allowed_tokens_fn=_pfn,
                pad_token_id=pad_id, eos_token_id=eos_id, early_stopping=True,
            )
        seqs = []
        for row_t in out:
            gt = row_t[p_len:].tolist()
            if eos_id in gt:
                gt = gt[: gt.index(eos_id) + 1]
            seqs.append(gt)
        best_by_name: dict[str, float] = {}
        if seqs:
            full_s = [prompt_ids + g for g in seqs]
            ml = max(len(s) for s in full_s)
            inp_s = torch.full((len(full_s), ml), pad_id, dtype=torch.long, device="cuda")
            att_s = torch.zeros((len(full_s), ml), dtype=torch.long, device="cuda")
            for ri, s in enumerate(full_s):
                inp_s[ri, : len(s)] = torch.tensor(s, dtype=torch.long, device="cuda")
                att_s[ri, : len(s)] = 1
            with torch.no_grad():
                logits = model(input_ids=inp_s, attention_mask=att_s).logits.float()
            for ri, g in enumerate(seqs):
                sname = trie.resolve_token_sequence(g)
                if sname is None or not g:
                    continue
                sl = logits[ri, p_len - 1 : p_len - 1 + len(g), :]
                lp = F.log_softmax(sl, dim=-1)
                tk = torch.tensor(g, dtype=torch.long, device="cuda").unsqueeze(1)
                lnorm = float(lp.gather(1, tk).squeeze(1).sum().item()) / max(1, len(g))
                if sname not in best_by_name or lnorm > best_by_name[sname]:
                    best_by_name[sname] = round(lnorm, 6)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        raw_c: list[RawCandidate] = []
        for sname, sc in sorted(best_by_name.items(), key=lambda kv: (-kv[1], kv[0])):
            for d in sorted(name_to_docs[key].get(sname, []), key=lambda x: x.qualified_address):
                raw_c.append(RawCandidate(symbol_version_id_or_address=d.qualified_address, score=sc, score_type="length_norm_logprob", route="a1_bare_name"))
                if len(raw_c) >= TOP_K:
                    break
            if len(raw_c) >= TOP_K:
                break
        val_c, _rj, rsn = validate_candidates(raw_c, q_ctx, by_id, by_addr)
        recs.append({
            "query_id": q["query_id"], "query_family_id": q["query_family_id"],
            "semantic_cluster_id": q["semantic_cluster_id"], "repository_slug": q["repository_slug"],
            "commit_sha": q["commit_sha"], "chain_index": q["chain_index"],
            "split": q["split"], "category": q["category"], "lexical_class": q["lexical_class"],
            "origin": q["origin"], "in_prior_v3_train_queries": q["in_prior_v3_train_queries"],
            "answerable": bool(q["answerable"]), "relevant_ids": list(q["relevant_symbol_version_ids"]),
            "raw_generated_ids": [v.symbol_version_id for v in val_c],
            "raw_invalid_count": rsn.get("NOT_IN_SNAPSHOT", 0),
            "candidate_ids": [v.symbol_version_id for v in val_c],
            "candidate_scores": [round(v.score, 6) for v in val_c],
            "top1_score": round(val_c[0].score, 6) if val_c else -999.0,
            "published_version_violations": 0,
            "abstained": len(val_c) == 0,
            "latency_ms": round(dt_ms, 3),
        })
    return recs


def _eval_dsi(
    model: Any,
    tok: Any,
    qs: list[dict[str, Any]],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    opaque_map_path: Path,
    *,
    lineage_mode: bool,
) -> list[dict[str, Any]]:
    import torch

    omap = json.loads(opaque_map_path.read_text("utf-8"))
    # Support both {doc_id: val} and {val: doc_id} layouts
    if "doc_to_id" in omap:
        doc_to_val = omap["doc_to_id"]
    else:
        first_k, first_v = next(iter(omap.items()))
        doc_to_val = {v: k for k, v in omap.items()} if isinstance(first_v, str) and first_v.startswith("DOC_") else omap
    eos_id = int(tok.eos_token_id)
    pad_id = int(tok.pad_token_id)
    recs: list[dict[str, Any]] = []
    for q in qs:
        key = (q["repository_id"], q["commit_sha"])
        docs = by_snap[key]
        by_lin = {d.lineage_id: d for d in docs}
        by_id = {d.symbol_version_id: d for d in docs}
        prompt = f"Query: {q['query_text']}\nDocID:"
        inp = tok(prompt, return_tensors="pt", add_special_tokens=False, truncation=True, max_length=MAX_PROMPT_TOKENS).to("cuda")
        p_len = inp["input_ids"].shape[1]
        t0 = time.perf_counter()
        with torch.no_grad():
            out = model.generate(**inp, max_new_tokens=16, do_sample=False, pad_token_id=pad_id, eos_token_id=eos_id)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        gen = tok.decode(out[0][p_len:], skip_special_tokens=True).strip().split()[0] if out[0].shape[0] > p_len else ""
        resolved: list[str] = []
        invalid = 0
        mapped = doc_to_val.get(gen)
        if not _DOC_RE.match(gen) or mapped is None:
            invalid = 1
        elif lineage_mode and mapped in by_lin:
            resolved = [by_lin[mapped].symbol_version_id]
        elif (not lineage_mode) and mapped in by_id:
            resolved = [mapped]
        else:
            invalid = 1
        recs.append({
            "query_id": q["query_id"], "query_family_id": q["query_family_id"],
            "semantic_cluster_id": q["semantic_cluster_id"], "repository_slug": q["repository_slug"],
            "commit_sha": q["commit_sha"], "chain_index": q["chain_index"],
            "split": q["split"], "category": q["category"], "lexical_class": q["lexical_class"],
            "origin": q["origin"], "in_prior_v3_train_queries": q["in_prior_v3_train_queries"],
            "answerable": bool(q["answerable"]), "relevant_ids": list(q["relevant_symbol_version_ids"]),
            "raw_generated_ids": [gen],
            "raw_invalid_count": invalid,
            "candidate_ids": resolved,
            "candidate_scores": [1.0] if resolved else [],
            "top1_score": 1.0 if resolved else 0.0,
            "published_version_violations": 0,
            "abstained": len(resolved) == 0,
            "latency_ms": round(dt_ms, 3),
        })
    return recs


def _train_lora_pairs(
    pairs: list[tuple[str, str]],
    tok: Any,
    out_dir: Path,
    *,
    seed: int,
    parent_adapter: Path | None = None,
    epochs: int = 2,
    target_steps: int | None = None,
    lora_r: int = 16,
    lora_alpha: int = 32,
) -> dict[str, Any]:
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model

    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.cuda.reset_peak_memory_stats()

    base = _load_base_lm()
    if parent_adapter is not None:
        model = PeftModel.from_pretrained(base, str(parent_adapter), is_trainable=True)
    else:
        cfg = LoraConfig(
            r=lora_r, lora_alpha=lora_alpha, lora_dropout=0.05,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
            bias="none", task_type="CAUSAL_LM",
        )
        model = get_peft_model(base, cfg)
    model.train()
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    pad_id = int(tok.pad_token_id)

    t0 = time.perf_counter()
    steps = 0
    tokens = 0
    losses: list[float] = []
    max_ep = 100 if target_steps is not None else epochs
    for _ep in range(max_ep):
        if target_steps is not None and steps >= target_steps:
            break
        work = list(pairs)
        random.shuffle(work)
        ep_loss = 0.0
        ep_steps = 0
        for i in range(0, len(work), BATCH_SIZE):
            if target_steps is not None and steps >= target_steps:
                break
            chunk = work[i : i + BATCH_SIZE]
            seqs, labs = [], []
            for p_txt, t_txt in chunk:
                p_ids = tok.encode(p_txt, add_special_tokens=False)
                t_ids = tok.encode(t_txt, add_special_tokens=False)
                s, l = build_masked_sequence(p_ids, t_ids, max_prompt_tokens=MAX_PROMPT_TOKENS)
                seqs.append(s)
                labs.append(l)
            ml = max(len(s) for s in seqs)
            inp = torch.full((len(seqs), ml), pad_id, dtype=torch.long, device="cuda")
            att = torch.zeros((len(seqs), ml), dtype=torch.long, device="cuda")
            lbl = torch.full((len(seqs), ml), -100, dtype=torch.long, device="cuda")
            for ri, (s, l) in enumerate(zip(seqs, labs, strict=True)):
                inp[ri, : len(s)] = torch.tensor(s, dtype=torch.long, device="cuda")
                att[ri, : len(s)] = 1
                lbl[ri, : len(l)] = torch.tensor(l, dtype=torch.long, device="cuda")
                tokens += len(s)
            opt.zero_grad()
            loss = model(input_ids=inp, attention_mask=att, labels=lbl).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            ep_loss += float(loss.item())
            ep_steps += 1
            steps += 1
        if ep_steps > 0:
            losses.append(round(ep_loss / ep_steps, 4))

    wall = round(time.perf_counter() - t0, 3)
    vram_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(out_dir))
    adapter_sha = _sha256_file(out_dir / "adapter_model.safetensors")
    art_bytes = _dir_bytes(out_dir)

    del model, base, opt
    _free_gpu()
    return {
        "checkpoint_dir": str(out_dir.relative_to(REPO_ROOT)),
        "adapter_safetensors_sha256": adapter_sha,
        "artifact_bytes": art_bytes,
        "pairs": len(pairs),
        "steps": steps,
        "tokens": tokens,
        "train_wall_seconds": wall,
        "peak_gpu_vram_mb": vram_mb,
        "peak_ram_mb": _rss_mb(),
        "loss_curve": losses,
    }


def _to_active_sym(d: CandidateDocument) -> ActiveSymbolInput:
    return ActiveSymbolInput(
        symbol_version_id=d.symbol_version_id,
        lineage_id=d.lineage_id,
        qualified_address=d.qualified_address,
        symbol_name=d.symbol_name,
        symbol_kind=d.symbol_kind,
        file_path=d.file_path,
        body_hash=d.body_hash,
        blob_sha256=d.blob_sha256,
        signature_text=d.signature_text,
        snippet=d.docstring_or_snippet[:1024],
    )


def _to_anchor_state(d: CandidateDocument) -> AnchorSymbolState:
    return AnchorSymbolState(
        lineage_id=d.lineage_id,
        qualified_address=d.qualified_address,
        body_hash=d.body_hash,
        signature_text=d.signature_text,
    )


def _build_dynamic_entries(
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    slug_idx_to_key: dict[tuple[str, int], tuple[str, str]],
) -> tuple[dict[tuple[str, int], list[_InMemDynEntry]], dict[str, Any]]:
    """Build exact production dynamic_bm25_v1 entries relative to s0 anchor."""
    dyn_entries: dict[tuple[str, int], list[_InMemDynEntry]] = {}
    timings: dict[str, Any] = {}

    def _compile(docs: list[CandidateDocument], anchor_docs: list[CandidateDocument] | None) -> tuple[list[_InMemDynEntry], float]:
        t0 = time.perf_counter()
        plan = compute_dynamic_membership(
            [_to_active_sym(d) for d in docs],
            [_to_anchor_state(d) for d in anchor_docs] if anchor_docs is not None else None,
        )
        compiled = []
        for m in plan.members:
            feat = compute_entry_features(m.symbol)
            compiled.append(
                _InMemDynEntry(
                    symbol_version_id=m.symbol.symbol_version_id,
                    qualified_address=m.symbol.qualified_address,
                    doc_len=feat.doc_len,
                    term_freqs_json=feat.term_freqs,
                    membership_reason=m.membership_reason,
                    change_provenance_json=m.change_provenance,
                )
            )
        return compiled, round((time.perf_counter() - t0) * 1000.0, 3)

    for slug in SEEN_SLUGS:
        k0 = slug_idx_to_key[(slug, 0)]
        k2 = slug_idx_to_key[(slug, 2)]
        e0, t0 = _compile(by_snap[k0], by_snap[k0])
        e2, t2 = _compile(by_snap[k2], by_snap[k0])
        dyn_entries[(slug, 0)] = e0
        dyn_entries[(slug, 2)] = e2
        timings[slug] = {"s0_members": len(e0), "s0_ms": t0, "s2_members": len(e2), "s2_ms": t2}

    ku = slug_idx_to_key[("pallets/itsdangerous", 0)]
    eu, tu = _compile(by_snap[ku], None)
    dyn_entries[("pallets/itsdangerous", 0)] = eu
    timings["pallets/itsdangerous"] = {"s0_members": len(eu), "s0_ms": tu}
    return dyn_entries, timings


def _route_records(
    param_recs: list[dict[str, Any]],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    dyn_entries: dict[tuple[str, int], list[_InMemDynEntry]],
    qs_by_id: dict[str, dict[str, Any]],
    *,
    policy: RouterPolicy,
    fixed_equal_rrf: bool = False,
) -> list[dict[str, Any]]:
    out = []
    for pr in param_recs:
        q = qs_by_id[pr["query_id"]]
        key = (q["repository_id"], q["commit_sha"])
        docs = by_snap[key]
        by_id = {d.symbol_version_id: d for d in docs}
        by_addr = {d.qualified_address: d for d in docs}
        entries = dyn_entries[(q["repository_slug"], q["chain_index"])]
        ctx = RetrievalQueryContext(
            repository_id=uuid.UUID(q["repository_id"]), commit_sha=q["commit_sha"],
            index_generation_id=docs[0].index_generation_id, query=q["query_text"],
            mode="A3_fixed_router" if fixed_equal_rrf else "P1_full_adaptive", top_k=TOP_K,
        )
        t0 = time.perf_counter()
        dyn_raw, _tr = search_dynamic_entries(entries, q["query_text"], top_k=TOP_K)
        dyn_val, _, _ = validate_candidates(dyn_raw, ctx, by_id, by_addr)
        param_raw = [
            RawCandidate(symbol_version_id_or_address=cid, score=sc, score_type="length_norm_logprob", route="p1_param")
            for cid, sc in zip(pr["candidate_ids"], pr["candidate_scores"], strict=True)
        ]
        param_val, _, _ = validate_candidates(param_raw, ctx, by_id, by_addr)
        if fixed_equal_rrf:
            dyn_raw_c = [RawCandidate(symbol_version_id_or_address=v.symbol_version_id, score=v.score, score_type="dynamic_bm25", route="dyn") for v in dyn_val]
            par_raw_c = [RawCandidate(symbol_version_id_or_address=v.symbol_version_id, score=v.score, score_type="length_norm_logprob", route="par") for v in param_val]
            fused = rrf_fuse_candidates(dyn_raw_c, par_raw_c, rrf_k0=60, top_k=TOP_K)
            fv, _, _ = validate_candidates(fused, ctx, by_id, by_addr)
            final_c = fv
            action = "fixed_equal_rrf"
        else:
            sig = extract_query_signals(
                q["query_text"],
                dyn_available=True,
                dyn_member_count=len(entries),
                dyn_results=dyn_val,
                param_available=True,
                param_results=param_val,
            )
            res = route_adaptive_p1(sig, policy=policy, dyn_results=dyn_val, param_results=param_val, top_k=TOP_K)
            fv, _, _ = validate_candidates(res.candidates, ctx, by_id, by_addr)
            final_c = fv
            action = res.action
        extra_ms = (time.perf_counter() - t0) * 1000.0
        out.append({
            **pr,
            "candidate_ids": [v.symbol_version_id for v in final_c],
            "candidate_scores": [round(v.score, 6) for v in final_c],
            "top1_score": round(final_c[0].score, 6) if final_c else 0.0,
            "abstained": len(final_c) == 0,
            "route_action": action,
            "latency_ms": round(float(pr["latency_ms"]) + extra_ms, 3),
        })
    return out


def _calibrate_router_on_val(
    val_param_recs: list[dict[str, Any]],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    dyn_entries: dict[tuple[str, int], list[_InMemDynEntry]],
    qs_by_id: dict[str, dict[str, Any]],
) -> tuple[RouterPolicy, dict[str, Any]]:
    pre = []
    for pr in val_param_recs:
        q = qs_by_id[pr["query_id"]]
        key = (q["repository_id"], q["commit_sha"])
        docs = by_snap[key]
        by_id = {d.symbol_version_id: d for d in docs}
        by_addr = {d.qualified_address: d for d in docs}
        entries = dyn_entries[(q["repository_slug"], q["chain_index"])]
        ctx = RetrievalQueryContext(
            repository_id=uuid.UUID(q["repository_id"]), commit_sha=q["commit_sha"],
            index_generation_id=docs[0].index_generation_id, query=q["query_text"], mode="val_cal", top_k=TOP_K,
        )
        dr, _ = search_dynamic_entries(entries, q["query_text"], top_k=TOP_K)
        dyn_v, _, _ = validate_candidates(dr, ctx, by_id, by_addr)
        par_v, _, _ = validate_candidates([
            RawCandidate(symbol_version_id_or_address=cid, score=sc, score_type="length_norm_logprob", route="p1_param")
            for cid, sc in zip(pr["candidate_ids"], pr["candidate_scores"], strict=True)
        ], ctx, by_id, by_addr)
        pre.append((q, entries, dyn_v, par_v))

    best_obj = -1e9
    best_pol = RouterPolicy()
    best_stats: dict[str, Any] = {}
    for ds in (3.0, 5.0, 7.0):
        for dm in (0.5, 1.5, 2.5):
            for pa in (-1.8, -1.5, -1.2):
                for wd in (1.0, 1.5, 2.0):
                    pol = RouterPolicy(dyn_strong_score=ds, dyn_strong_margin=dm, param_abstain_lnorm=pa, w_dynamic_dual=wd, w_parametric_dual=1.0, rrf_k0=60)
                    outcomes = []
                    acts: dict[str, int] = defaultdict(int)
                    for q, entries, dv, pv in pre:
                        sig = extract_query_signals(q["query_text"], dyn_available=True, dyn_member_count=len(entries), dyn_results=dv, param_available=True, param_results=pv)
                        res = route_adaptive_p1(sig, policy=pol, dyn_results=dv, param_results=pv, top_k=TOP_K)
                        acts[res.action] += 1
                        pub = tuple(c.symbol_version_id_or_address for c in res.candidates[:TOP_K])
                        outcomes.append(QueryOutcome(
                            query_id=q["query_id"], repository_slug=q["repository_slug"], split="val",
                            category=q["category"], origin=q["origin"], answerable=bool(q["answerable"]),
                            relevant_ids=frozenset(q["relevant_symbol_version_ids"]),
                            raw_generated_ids=pub, raw_invalid_count=0,
                            published_ids=pub, published_version_violations=0,
                            abstained=len(pub) == 0, latency_ms=0.0,
                        ))
                    m = aggregate_outcomes(outcomes)
                    mrr = float(m["mrr_at_10"] or 0.0)
                    nar = float(m["no_answer_recall"] or 0.0)
                    obj = mrr + 0.25 * nar
                    if obj > best_obj:
                        best_obj = obj
                        best_pol = pol
                        best_stats = {"val_objective": round(obj, 6), "val_mrr_at_10": round(mrr, 6), "val_no_answer_recall": round(nar, 6), "val_actions": dict(acts), "dyn_strong_score": ds, "dyn_strong_margin": dm, "param_abstain_lnorm": pa, "w_dynamic_dual": wd, "policy_sha256": pol.sha256()}
    return best_pol, best_stats


def _build_update_and_replay_pairs(
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    slug_idx_to_key: dict[tuple[str, int], tuple[str, str]],
    eos_token: str,
    seed: int,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], dict[str, Any]]:
    update_pairs: list[tuple[str, str]] = []
    replay_items: list[ReplayItem] = []
    for slug in SEEN_SLUGS:
        k0 = slug_idx_to_key[(slug, 0)]
        k1 = slug_idx_to_key[(slug, 1)]
        s0_by_lin = {d.lineage_id: d for d in by_snap[k0]}
        for d in by_snap[k1]:
            old = s0_by_lin.get(d.lineage_id)
            if old is None or old.body_hash != d.body_hash or old.qualified_address != d.qualified_address:
                update_pairs.append((format_indexing_prompt(d), format_target_text(d.qualified_address, eos_token)))
        for d in by_snap[k0]:
            p_txt = format_indexing_prompt(d)
            replay_items.append(ReplayItem(
                item_id=d.symbol_version_id,
                repository_slug=slug,
                commit_sha=d.commit_sha,
                split="train",
                task_kind="indexing",
                symbol_kind=d.symbol_kind,
                lineage_id=d.lineage_id,
                qualified_address=d.qualified_address,
                prompt=p_txt,
                target_address=d.qualified_address,
                estimated_tokens=max(1, len(p_txt.split()) + 8),
                allow_parametric_training=True,
                is_active=True,
                is_revoked=False,
            ))
    selected, audit = sample_stratified_replay(
        replay_items,
        budget=ReplayBudget(max_examples=120, max_tokens=16384, seed=seed),
        allowed_repos=frozenset(SEEN_SLUGS),
    )
    replay_pairs = [(it.prompt, format_target_text(it.target_address, eos_token)) for it in selected]
    return update_pairs, replay_pairs, audit


def _build_a1_s0_pairs(
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    slug_idx_to_key: dict[tuple[str, int], tuple[str, str]],
    eos_token: str,
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for slug in SEEN_SLUGS:
        k0 = slug_idx_to_key[(slug, 0)]
        for d in by_snap[k0]:
            sig = d.docstring_or_snippet[:240].strip()
            pairs.append((f"Describe:\n{sig}\nSymbol:", f"{TARGET_PREFIX_SPACE}{d.symbol_name}{eos_token}"))
    for line in V3_QUERIES_PATH.open("r", encoding="utf-8"):
        q = json.loads(line)
        if q["split"] == "train" and q["answerable"] and q["relevant_addresses"]:
            leaf = q["relevant_addresses"][0].split("::")[-1].split(".")[-1].split("#")[0]
            for _ in range(3):
                pairs.append((f"Query: {q['query_text']}\nSymbol:", f"{TARGET_PREFIX_SPACE}{leaf}{eos_token}"))
    return pairs


def _build_b8_pluggy_pairs(
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    slug_idx_to_key: dict[tuple[str, int], tuple[str, str]],
    eos_token: str,
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for cidx in (0, 1, 2):
        k = slug_idx_to_key[(PLUGGY_SLUG, cidx)]
        for d in by_snap[k]:
            pairs.append((format_indexing_prompt(d), format_target_text(d.qualified_address, eos_token)))
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", choices=["all", "existing", "train_and_eval", "b8"], default="all")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    P09_CKPT_ROOT.mkdir(parents=True, exist_ok=True)
    _manifest, by_snap, slug_idx_to_key, queries = _load_v2()
    qs_by_id = {q["query_id"]: q for q in queries}
    by_split = {sp: [q for q in queries if q["split"] == sp] for sp in ("val", "test", "test_unseen_repo")}

    tok = _load_tokenizer()
    eos_token = tok.eos_token or ""

    _log("Building snapshot module hints & prefix tries...")
    hints_by_snap: dict[tuple[str, str], list[str]] = {}
    tries_by_snap: dict[tuple[str, str], SnapshotAddressTrie] = {}
    for k, docs in by_snap.items():
        hints_by_snap[k] = compute_module_hints(docs)
        tries_by_snap[k] = SnapshotAddressTrie(
            repository_id=docs[0].repository_id,
            commit_sha=docs[0].commit_sha,
            index_generation_id=docs[0].index_generation_id,
            addresses=[d.qualified_address for d in docs],
            tokenizer=tok,
        )

    dyn_entries, dyn_timings = _build_dynamic_entries(by_snap, slug_idx_to_key)
    (OUT_DIR / "dynamic_memory_timings.json").write_text(json.dumps(dyn_timings, indent=2) + "\n", "utf-8")

    # PART 1: Existing verified checkpoints (B5, B4, B6 + B6 raw beam-5)
    if args.part in ("all", "existing"):
        from peft import PeftModel

        if not _exists("B5_zero_shot", "test"):
            _log("Running B5_zero_shot_structural (base Qwen2.5-Coder-1.5B, constrained trie)...")
            base = _load_base_lm()
            base.eval()
            vr = _eval_stair_constrained(base, tok, by_split["val"], by_snap, hints_by_snap, tries_by_snap)
            cal = _fit_val_threshold(vr)
            _save_run("B5_zero_shot", "val", vr, {"method": "B5_zero_shot_structural", "deterministic": True, "seed": 42}, cal)
            for sp in ("test", "test_unseen_repo"):
                recs = _eval_stair_constrained(base, tok, by_split[sp], by_snap, hints_by_snap, tries_by_snap)
                _save_run("B5_zero_shot", sp, recs, {"method": "B5_zero_shot_structural", "deterministic": True, "seed": 42}, cal)
            del base
            _free_gpu()
            _log("  B5_zero_shot DONE.")

        for variant, rk_prefix, lin_mode in (
            ("dsi_strict_v1_compat", "B4_dsi_strict", False),
            ("dsi_lineage_indexed", "B4_dsi_lineage", True),
        ):
            for s in SEEDS:
                rk = f"{rk_prefix}_seed{s}"
                if _exists(rk, "test"):
                    continue
                ckpt_dir = CKPT_ROOT / "v3" / f"{variant}_seed{s}"
                omap_path = ckpt_dir / "opaque_id_map.json"
                if not (ckpt_dir / "adapter_model.safetensors").exists() or not omap_path.exists():
                    _log(f"  SKIP {rk} (missing {ckpt_dir})")
                    continue
                _log(f"Running {rk}...")
                base = _load_base_lm()
                model = PeftModel.from_pretrained(base, str(ckpt_dir))
                model.eval()
                asha = _sha256_file(ckpt_dir / "adapter_model.safetensors")
                for sp in ("val", "test", "test_unseen_repo"):
                    recs = _eval_dsi(model, tok, by_split[sp], by_snap, omap_path, lineage_mode=lin_mode)
                    _save_run(rk, sp, recs, {"method": rk_prefix, "seed": s, "checkpoint_dir": str(ckpt_dir.relative_to(REPO_ROOT)), "adapter_sha256": asha})
                del model, base
                _free_gpu()

        for s in SEEDS:
            rk = f"B6_trained_stair_seed{s}"
            rk_raw = f"B6_raw_beam5_diag_seed{s}"
            if _exists(rk, "test") and _exists(rk_raw, "test"):
                continue
            ckpt_dir = CKPT_ROOT / f"b6_stair_v3_seed{s}"
            _log(f"Running {rk} (+ raw beam-5 diag)...")
            base = _load_base_lm()
            model = PeftModel.from_pretrained(base, str(ckpt_dir))
            model.eval()
            asha = _sha256_file(ckpt_dir / "adapter_model.safetensors")
            if not _exists(rk, "test"):
                vr = _eval_stair_constrained(model, tok, by_split["val"], by_snap, hints_by_snap, tries_by_snap)
                cal = _fit_val_threshold(vr)
                _save_run(rk, "val", vr, {"method": "B6_trained_stair", "seed": s, "adapter_sha256": asha}, cal)
                for sp in ("test", "test_unseen_repo"):
                    recs = _eval_stair_constrained(model, tok, by_split[sp], by_snap, hints_by_snap, tries_by_snap)
                    _save_run(rk, sp, recs, {"method": "B6_trained_stair", "seed": s, "adapter_sha256": asha}, cal)
            if not _exists(rk_raw, "test"):
                for sp in ("val", "test", "test_unseen_repo"):
                    recs = _eval_stair_constrained(model, tok, by_split[sp], by_snap, hints_by_snap, tries_by_snap, raw_unconstrained=True)
                    _save_run(rk_raw, sp, recs, {"method": "B6_raw_beam5_diag", "seed": s, "adapter_sha256": asha, "raw_unconstrained": True})
            del model, base
            _free_gpu()

    # PART 2: 3-seed continual updates & ablations
    if args.part in ("all", "train_and_eval"):
        from peft import PeftModel

        a1_pairs = _build_a1_s0_pairs(by_snap, slug_idx_to_key, eos_token)
        for s in SEEDS:
            rk = f"A1_no_structure_seed{s}"
            ckpt_dir = P09_CKPT_ROOT / f"a1_no_structure_seed{s}"
            meta_p = ckpt_dir / "train_meta.json"
            if not (ckpt_dir / "adapter_model.safetensors").exists():
                _log(f"Training {rk} ({len(a1_pairs)} no-structure pairs, 2 epochs)...")
                tmeta = _train_lora_pairs(a1_pairs, tok, ckpt_dir, seed=s, parent_adapter=None, epochs=2)
                meta_p.write_text(json.dumps(tmeta, indent=2) + "\n", "utf-8")
            else:
                tmeta = json.loads(meta_p.read_text("utf-8"))
            if not _exists(rk, "test"):
                _log(f"Evaluating {rk}...")
                base = _load_base_lm()
                model = PeftModel.from_pretrained(base, str(ckpt_dir))
                model.eval()
                vr = _eval_no_structure_a1(model, tok, by_split["val"], by_snap)
                cal = _fit_val_threshold(vr)
                _save_run(rk, "val", vr, {"method": "A1_no_structure", "seed": s, **tmeta}, cal)
                for sp in ("test", "test_unseen_repo"):
                    recs = _eval_no_structure_a1(model, tok, by_split[sp], by_snap)
                    _save_run(rk, sp, recs, {"method": "A1_no_structure", "seed": s, **tmeta}, cal)
                del model, base
                _free_gpu()

        for s in SEEDS:
            parent_ckpt = CKPT_ROOT / f"b6_stair_v3_seed{s}"
            upd_pairs, rep_pairs, rep_audit = _build_update_and_replay_pairs(by_snap, slug_idx_to_key, eos_token, seed=s)
            p1_pairs = upd_pairs + rep_pairs
            p1_ckpt = P09_CKPT_ROOT / f"p1_selective_seed{s}"
            b7_ckpt = P09_CKPT_ROOT / f"b7_naive_seed{s}"
            b7m_ckpt = P09_CKPT_ROOT / f"b7_naive_matched_seed{s}"

            if not (p1_ckpt / "adapter_model.safetensors").exists():
                _log(f"Training P1_selective_seed{s} (upd={len(upd_pairs)}, replay={len(rep_pairs)})...")
                p1_meta = _train_lora_pairs(p1_pairs, tok, p1_ckpt, seed=s, parent_adapter=parent_ckpt, epochs=EPOCHS_UPDATE)
                p1_meta["replay_audit"] = rep_audit
                (p1_ckpt / "train_meta.json").write_text(json.dumps(p1_meta, indent=2) + "\n", "utf-8")
            else:
                p1_meta = json.loads((p1_ckpt / "train_meta.json").read_text("utf-8"))
            p1_steps = int(p1_meta["steps"])

            if not (b7_ckpt / "adapter_model.safetensors").exists():
                _log(f"Training B7_naive_no_replay_seed{s} (upd={len(upd_pairs)})...")
                b7_meta = _train_lora_pairs(upd_pairs, tok, b7_ckpt, seed=s, parent_adapter=parent_ckpt, epochs=EPOCHS_UPDATE)
                (b7_ckpt / "train_meta.json").write_text(json.dumps(b7_meta, indent=2) + "\n", "utf-8")
            else:
                b7_meta = json.loads((b7_ckpt / "train_meta.json").read_text("utf-8"))

            if not (b7m_ckpt / "adapter_model.safetensors").exists():
                _log(f"Training B7_naive_matched_seed{s} (upd={len(upd_pairs)}, target_steps={p1_steps})...")
                b7m_meta = _train_lora_pairs(upd_pairs, tok, b7m_ckpt, seed=s, parent_adapter=parent_ckpt, target_steps=p1_steps)
                (b7m_ckpt / "train_meta.json").write_text(json.dumps(b7m_meta, indent=2) + "\n", "utf-8")
            else:
                b7m_meta = json.loads((b7m_ckpt / "train_meta.json").read_text("utf-8"))

            if not _exists(f"P1_full_adaptive_seed{s}", "test") or not _exists(f"A5_no_trie_diag_seed{s}", "test"):
                _log(f"Evaluating P1_selective + A2/A3/P1_full_adaptive + A5_no_trie_diag (seed={s})...")
                base = _load_base_lm()
                model = PeftModel.from_pretrained(base, str(p1_ckpt))
                model.eval()
                val_p = _eval_stair_constrained(model, tok, by_split["val"], by_snap, hints_by_snap, tries_by_snap)
                test_p = _eval_stair_constrained(model, tok, by_split["test"], by_snap, hints_by_snap, tries_by_snap)
                uns_p = _eval_stair_constrained(model, tok, by_split["test_unseen_repo"], by_snap, hints_by_snap, tries_by_snap)
                cal_p = _fit_val_threshold(val_p)
                for sp, rr in (("val", val_p), ("test", test_p), ("test_unseen_repo", uns_p)):
                    _save_run(f"A2_no_dynamic_seed{s}", sp, rr, {"method": "A2_no_dynamic", "seed": s, **p1_meta}, cal_p)

                pol, rstats = _calibrate_router_on_val(val_p, by_snap, dyn_entries, qs_by_id)
                for sp, rr in (("val", val_p), ("test", test_p), ("test_unseen_repo", uns_p)):
                    p1_full = _route_records(rr, by_snap, dyn_entries, qs_by_id, policy=pol, fixed_equal_rrf=False)
                    _save_run(f"P1_full_adaptive_seed{s}", sp, p1_full, {"method": "P1_full_adaptive", "seed": s, "router_calibration": rstats, **p1_meta})
                    a3_fix = _route_records(rr, by_snap, dyn_entries, qs_by_id, policy=pol, fixed_equal_rrf=True)
                    _save_run(f"A3_fixed_router_seed{s}", sp, a3_fix, {"method": "A3_fixed_router", "seed": s, "fixed_rrf_k0": 60, **p1_meta})

                if not _exists(f"A5_no_trie_diag_seed{s}", "test"):
                    for sp in ("val", "test", "test_unseen_repo"):
                        raw_recs = _eval_stair_constrained(model, tok, by_split[sp], by_snap, hints_by_snap, tries_by_snap, raw_unconstrained=True)
                        _save_run(f"A5_no_trie_diag_seed{s}", sp, raw_recs, {"method": "A5_no_trie_diag", "seed": s, "raw_unconstrained": True, **p1_meta})
                del model, base
                _free_gpu()

            if not _exists(f"B7_naive_no_replay_seed{s}", "test"):
                _log(f"Evaluating B7_naive_no_replay_seed{s}...")
                base = _load_base_lm()
                model = PeftModel.from_pretrained(base, str(b7_ckpt))
                model.eval()
                vr = _eval_stair_constrained(model, tok, by_split["val"], by_snap, hints_by_snap, tries_by_snap)
                cal = _fit_val_threshold(vr)
                _save_run(f"B7_naive_no_replay_seed{s}", "val", vr, {"method": "B7_naive_no_replay", "seed": s, **b7_meta}, cal)
                for sp in ("test", "test_unseen_repo"):
                    recs = _eval_stair_constrained(model, tok, by_split[sp], by_snap, hints_by_snap, tries_by_snap)
                    _save_run(f"B7_naive_no_replay_seed{s}", sp, recs, {"method": "B7_naive_no_replay", "seed": s, **b7_meta}, cal)
                del model, base
                _free_gpu()

            if not _exists(f"B7_naive_matched_seed{s}", "test") or not _exists(f"A4_no_replay_seed{s}", "test"):
                _log(f"Evaluating B7_naive_matched_seed{s} & A4_no_replay_seed{s}...")
                base = _load_base_lm()
                model = PeftModel.from_pretrained(base, str(b7m_ckpt))
                model.eval()
                vr = _eval_stair_constrained(model, tok, by_split["val"], by_snap, hints_by_snap, tries_by_snap)
                tr = _eval_stair_constrained(model, tok, by_split["test"], by_snap, hints_by_snap, tries_by_snap)
                ur = _eval_stair_constrained(model, tok, by_split["test_unseen_repo"], by_snap, hints_by_snap, tries_by_snap)
                cal = _fit_val_threshold(vr)
                for sp, rr in (("val", vr), ("test", tr), ("test_unseen_repo", ur)):
                    _save_run(f"B7_naive_matched_seed{s}", sp, rr, {"method": "B7_naive_matched", "seed": s, **b7m_meta}, cal)
                pol_a4, rstats_a4 = _calibrate_router_on_val(vr, by_snap, dyn_entries, qs_by_id)
                for sp, rr in (("val", vr), ("test", tr), ("test_unseen_repo", ur)):
                    a4 = _route_records(rr, by_snap, dyn_entries, qs_by_id, policy=pol_a4, fixed_equal_rrf=False)
                    _save_run(f"A4_no_replay_seed{s}", sp, a4, {"method": "A4_no_replay", "seed": s, "router_calibration": rstats_a4, **b7m_meta})
                del model, base
                _free_gpu()

    # PART 3: B8 full rebuild/retrain reference on cand-03 (pytest-dev/pluggy)
    if args.part in ("all", "b8"):
        b8_pairs = _build_b8_pluggy_pairs(by_snap, slug_idx_to_key, eos_token)
        b8_rep_path = OUT_DIR / "b8_full_rebuild_report.json"
        b8_report: dict[str, Any] = json.loads(b8_rep_path.read_text("utf-8")) if b8_rep_path.exists() else {"repo": PLUGGY_SLUG, "repo_id": "cand-03", "seeds": {}}
        for s in SEEDS:
            if str(s) in b8_report["seeds"]:
                continue
            ckpt_dir = P09_CKPT_ROOT / f"b8_pluggy_full_seed{s}"
            _log(f"Running B8_full_rebuild cand-03 pluggy seed={s} ({len(b8_pairs)} pairs, 2 epochs)...")
            t_idx0 = time.perf_counter()
            for cidx in (0, 1, 2):
                k = slug_idx_to_key[(PLUGGY_SLUG, cidx)]
                docs = by_snap[k]
                _ = SnapshotAddressTrie(
                    repository_id=docs[0].repository_id, commit_sha=docs[0].commit_sha,
                    index_generation_id=docs[0].index_generation_id,
                    addresses=[d.qualified_address for d in docs], tokenizer=tok,
                )
            idx_wall = round(time.perf_counter() - t_idx0, 3)
            tmeta = _train_lora_pairs(b8_pairs, tok, ckpt_dir, seed=s, parent_adapter=None, epochs=2)
            tmeta["full_index_wall_seconds"] = idx_wall
            tmeta["full_rebuild_total_wall_seconds"] = round(idx_wall + tmeta["train_wall_seconds"], 3)
            b8_report["seeds"][str(s)] = tmeta
            b8_rep_path.write_text(json.dumps(b8_report, indent=2) + "\n", "utf-8")
            _log(f"  B8 seed={s} total_wall={tmeta['full_rebuild_total_wall_seconds']}s vram={tmeta['peak_gpu_vram_mb']}MB")

    _log("Phase 09 GPU suite COMPLETE.")


if __name__ == "__main__":
    main()
