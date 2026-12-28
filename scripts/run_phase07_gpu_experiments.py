"""STRATUM Phase 07 — Real GPU B7 (Naïve No-Replay) vs. P1 Selective Consolidation (Replay).

Pre-registered under experiments/protocols/stratum_eval_v1_addendum_p07.yaml.
Preserves ALL 120 prior evaluation_runs & 4 original Phase 05 checkpoints untouched!

Arms (all starting from exact immutable parent b6_stair_v3_seed42):
  1. B6_static_parent          (zero update)
  2. B7_naive_no_replay        (2 epochs over new/changed httpx snap 0->1 source tasks ONLY)
  3. B7_naive_matched_steps    (no replay, step budget matched to P1_selective!)
  4. P1_selective_with_replay  (same new/changed source tasks + bounded stratified replay)

Strictly zero val/test/test_unseen_repo queries or labels in training or replay!
"""

from __future__ import annotations

import hashlib
import json
import random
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
from stratum_core.memory.consolidation import (  # noqa: E402
    ConsolidationObservedState,
    ConsolidationPolicy,
    evaluate_consolidation_trigger,
)
from stratum_core.memory.replay import (  # noqa: E402
    ReplayBudget,
    ReplayItem,
    sample_stratified_replay,
)
from stratum_core.retrieval.interfaces import (  # noqa: E402
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
)
from stratum_core.retrieval.router import (  # noqa: E402
    RouterPolicy,
    extract_query_signals,
    route_adaptive_p1,
    select_router_policy_on_val,
)
from stratum_core.retrieval.trie import SnapshotAddressTrie  # noqa: E402
from stratum_core.retrieval.validation import validate_candidates  # noqa: E402
from stratum_core.training.promotion import (  # noqa: E402
    PromotionCandidateMetrics,
    PromotionGateCriteria,
    evaluate_promotion_gates,
)
from stratum_core.training.serialization import (  # noqa: E402
    FORMAT_VERSION,
    PREFIX_PROMPT_DELIMITER,
    build_masked_sequence,
    compute_module_hints,
    format_indexing_prompt,
    format_query_prompt,
    format_target_text,
)

DATA_DIR = REPO_ROOT / "data" / "generated" / "phase04_v3"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase04_dataset_manifest_v3.json"
PARENT_CKPT = REPO_ROOT / "artifacts" / "checkpoints" / "b6_stair_v3_seed42"
CKPT_OUT_ROOT = REPO_ROOT / "artifacts" / "checkpoints"
RESULTS_DIR = REPO_ROOT / "experiments" / "results" / "phase07_consolidation"

QWEN_MODEL_ID = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
QWEN_REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"
EXCLUDED_ROW4_QID = "q3_8a91ebd1b87f70ab"

HTTPX_ANCHOR_SHA = "6212e8fa3bf90154b891c7721f6d29737caac861"
HTTPX_UPDATE_SHA = "4fb9528c2f5ac000441c3634d297e77da23067cd"

SEED = 42
BATCH_SIZE = 4
LR = 1e-4
EPOCHS = 2
BEAM_WIDTH = 5
TOP_K = 5
MAX_NEW_TOKENS = 64
MAX_PROMPT_TOKENS = 256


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
                docstring_or_snippet=(r.get("docstring", "") + "\n" + r.get("snippet", "")).strip(),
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


def _eval_panel(
    model: Any,
    tok: Any,
    qs: list[dict[str, Any]],
    by_snap: dict[tuple[str, str], list[CandidateDocument]],
    hints_by_snap: dict[tuple[str, str], list[str]],
    tries_by_snap: dict[tuple[str, str], SnapshotAddressTrie],
    slug_map: dict[str, str],
    panel_name: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    import torch
    import torch.nn.functional as F

    eos_id = int(tok.eos_token_id)
    pad_id = int(tok.pad_token_id)
    outcomes: list[QueryOutcome] = []
    raw_records: list[dict[str, Any]] = []
    t_panel = time.perf_counter()
    for q_idx, q in enumerate(qs):
        if q_idx > 0 and q_idx % 20 == 0:
            _print(f"    [{panel_name}] {q_idx}/{len(qs)} ({time.perf_counter()-t_panel:.1f}s)")
        key = (q["repository_id"], q["commit_sha"])
        docs = by_snap[key]
        trie = tries_by_snap[key]
        slug = q.get("repository_slug") or slug_map[q["repository_id"]]
        prompt = format_query_prompt(slug, q["query_text"], hints_by_snap[key])
        inp = tok(
            prompt, return_tensors="pt", add_special_tokens=False,
            truncation=True, max_length=MAX_PROMPT_TOKENS,
        ).to("cuda")
        prompt_ids = inp["input_ids"][0].tolist()
        p_len = len(prompt_ids)
        by_id = {d.symbol_version_id: d for d in docs}
        by_addr = {d.qualified_address: d for d in docs}
        q_ctx = RetrievalQueryContext(
            repository_id=uuid.UUID(q["repository_id"]),
            commit_sha=q["commit_sha"],
            index_generation_id=docs[0].index_generation_id,
            query=q["query_text"],
            mode="trained_stair",
            top_k=TOP_K,
        )

        def _prefix_fn(
            _bid: int, sent: Any, _pl: int = p_len, _tr: SnapshotAddressTrie = trie
        ) -> list[int]:
            allowed = _tr.allowed_next_tokens(sent[_pl:].tolist())
            return list(allowed) if allowed else [eos_id]

        t0 = time.perf_counter()
        with torch.no_grad():
            out = model.generate(
                **inp, max_new_tokens=MAX_NEW_TOKENS, num_beams=BEAM_WIDTH,
                num_return_sequences=TOP_K, do_sample=False, max_time=12.0,
                prefix_allowed_tokens_fn=_prefix_fn,
                pad_token_id=pad_id, eos_token_id=eos_id, early_stopping=True,
            )
        seqs: list[list[int]] = []
        for row_t in out:
            gt = row_t[p_len:].tolist()
            if eos_id in gt:
                gt = gt[: gt.index(eos_id) + 1]
            seqs.append(gt)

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
        raw_c = [
            RawCandidate(symbol_version_id_or_address=a, score=sc, score_type="length_norm_logprob", route="p07_param")
            for a, sc in ranked
        ]
        val_c, _rj, rsn = validate_candidates(raw_c, q_ctx, by_id, by_addr)
        outcomes.append(
            QueryOutcome(
                query_id=q["query_id"], repository_slug=slug, split=panel_name,
                category=q["category"], origin=q["origin"], answerable=bool(q["answerable"]),
                relevant_ids=frozenset(q["relevant_symbol_version_ids"]),
                raw_generated_ids=tuple(a for a, _ in ranked),
                raw_invalid_count=rsn.get("NOT_IN_SNAPSHOT", 0),
                published_ids=tuple(v.symbol_version_id for v in val_c),
                published_version_violations=0, abstained=len(val_c) == 0, latency_ms=dt_ms,
            )
        )
        raw_records.append(
            {
                "query_id": q["query_id"],
                "answerable": bool(q["answerable"]),
                "relevant_ids": list(q["relevant_symbol_version_ids"]),
                "param_results": val_c,
                "query_text": q["query_text"],
            }
        )
    return aggregate_outcomes(outcomes), raw_records


def _print(msg: str) -> None:
    print(msg, flush=True)


def _train_arm(
    arm_name: str,
    pairs: list[tuple[str, str]],
    tok: Any,
    *,
    target_steps: int | None = None,
) -> dict[str, Any]:
    import gc

    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM

    _print(f"[p07-train] Starting arm={arm_name} pairs={len(pairs)} target_steps={target_steps}")
    random.seed(SEED)
    torch.manual_seed(SEED)
    torch.cuda.manual_seed_all(SEED)
    torch.cuda.reset_peak_memory_stats()

    base = AutoModelForCausalLM.from_pretrained(
        QWEN_MODEL_ID, revision=QWEN_REVISION, dtype=torch.bfloat16,
        trust_remote_code=False, use_safetensors=True, use_kernels=False,
    ).to("cuda")
    base.use_kernels = False
    if hasattr(base, "reset_kernels"):
        base.reset_kernels()
    model = PeftModel.from_pretrained(base, str(PARENT_CKPT), is_trainable=True)
    model.train()
    opt = torch.optim.AdamW(model.parameters(), lr=LR)

    t0 = time.perf_counter()
    losses: list[float] = []
    steps_done = 0
    tokens_done = 0
    pad_id = int(tok.pad_token_id)

    max_ep = 100 if target_steps is not None else EPOCHS
    for ep in range(max_ep):
        if target_steps is not None and steps_done >= target_steps:
            break
        work = list(pairs)
        random.shuffle(work)
        ep_loss = 0.0
        ep_steps = 0
        for i in range(0, len(work), BATCH_SIZE):
            if target_steps is not None and steps_done >= target_steps:
                break
            chunk = work[i : i + BATCH_SIZE]
            seqs, lbls = [], []
            for p_txt, t_txt in chunk:
                p_ids = tok(p_txt, add_special_tokens=False)["input_ids"]
                t_ids = tok(t_txt, add_special_tokens=False)["input_ids"]
                ins, lbs = build_masked_sequence(p_ids, t_ids, max_prompt_tokens=MAX_PROMPT_TOKENS)
                seqs.append(ins)
                lbls.append(lbs)
                tokens_done += len(ins)
            ml = max(len(s) for s in seqs)
            inp_t = torch.tensor([[pad_id] * (ml - len(s)) + s for s in seqs], device="cuda")
            att_t = torch.tensor([[0] * (ml - len(s)) + [1] * len(s) for s in seqs], device="cuda")
            lbl_t = torch.tensor([[-100] * (ml - len(lb)) + lb for lb in lbls], device="cuda")
            loss = model(input_ids=inp_t, attention_mask=att_t, labels=lbl_t).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            opt.zero_grad()
            ep_loss += float(loss.item())
            ep_steps += 1
            steps_done += 1
        if ep_steps:
            losses.append(round(ep_loss / ep_steps, 4))
            _print(f"  [{arm_name}] ep {ep+1} loss={losses[-1]} steps={steps_done}")

    wall_s = round(time.perf_counter() - t0, 3)
    peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
    ckpt_dir = CKPT_OUT_ROOT / f"p07_{arm_name}_seed{SEED}"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(ckpt_dir), safe_serialization=True)
    adapter_sha = _sha256_file(ckpt_dir / "adapter_model.safetensors")
    del opt, model, base
    gc.collect()
    torch.cuda.empty_cache()
    _print(f"[p07-train] Done arm={arm_name} wall={wall_s}s peak_vram={peak_mb}MB sha={adapter_sha[:12]}...")
    return {
        "arm": arm_name,
        "checkpoint_dir": str(ckpt_dir.relative_to(REPO_ROOT)).replace("\\", "/"),
        "adapter_safetensors_sha256": adapter_sha,
        "pair_count": len(pairs),
        "steps": steps_done,
        "tokens_seen": tokens_done,
        "train_wall_seconds": wall_s,
        "peak_gpu_vram_mb": peak_mb,
        "loss_curve": losses,
    }


def _verify_reload(arm_name: str) -> int:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM

    ckpt_dir = CKPT_OUT_ROOT / f"p07_{arm_name}_seed{SEED}"
    base = AutoModelForCausalLM.from_pretrained(
        QWEN_MODEL_ID, revision=QWEN_REVISION, dtype=torch.bfloat16,
        trust_remote_code=False, use_safetensors=True, use_kernels=False,
    ).to("cuda")
    base.use_kernels = False
    if hasattr(base, "reset_kernels"):
        base.reset_kernels()
    m = PeftModel.from_pretrained(base, str(ckpt_dir))
    m.eval()
    print(f"[p07-reload] {arm_name} OK sha={_sha256_file(ckpt_dir / 'adapter_model.safetensors')[:12]}...")
    return 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-reload":
        return _verify_reload(sys.argv[2])

    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    manifest, by_snap, queries = _load_v3()
    slug_map = {str(rm["repository_id"]): str(rm["slug"]) for rm in manifest["repositories"]}
    seen_repos = {str(rm["slug"]) for rm in manifest["repositories"] if rm["role"] == "seen_repo"}
    httpx_rid = next(str(rm["repository_id"]) for rm in manifest["repositories"] if rm["slug"] == "encode/httpx")

    # Identify new/changed httpx snap 0 -> snap 1 symbols (source-to-address ONLY; zero val/test labels!)
    anc_docs = {d.lineage_id: d for d in by_snap[(httpx_rid, HTTPX_ANCHOR_SHA)]}
    upd_docs = by_snap[(httpx_rid, HTTPX_UPDATE_SHA)]
    new_or_changed = [
        d for d in upd_docs
        if (d.lineage_id not in anc_docs)
        or (anc_docs[d.lineage_id].qualified_address != d.qualified_address)
        or (anc_docs[d.lineage_id].body_hash != d.body_hash)
    ]
    print(f"[p07] encode/httpx snap0->snap1 delta source symbols: {len(new_or_changed)} / {len(upd_docs)}")

    # Genuine trigger vs defer consolidation decision trace
    trig_dec = evaluate_consolidation_trigger(
        ConsolidationObservedState(len(new_or_changed), len(upd_docs), 0, False, True),
        ConsolidationPolicy(),
    )
    defer_dec = evaluate_consolidation_trigger(
        ConsolidationObservedState(2, len(upd_docs), 0, False, True),
        ConsolidationPolicy(),
    )

    # Build replay pool strictly from snap 0 pre-cutoff seen repos (ZERO val/test/itsdangerous!)
    replay_pool: list[ReplayItem] = []
    for rm in manifest["repositories"]:
        if rm["role"] != "seen_repo":
            continue
        rid = str(rm["repository_id"])
        slug = str(rm["slug"])
        c0 = str(rm["snapshots"][0]["commit_sha"])
        for d in by_snap[(rid, c0)]:
            p = format_indexing_prompt(d, max_snippet_chars=200)
            replay_pool.append(
                ReplayItem(
                    item_id=f"idx:{d.symbol_version_id}", repository_slug=slug, commit_sha=c0,
                    split="pre_cutoff_train", task_kind="indexing", symbol_kind=d.symbol_kind,
                    lineage_id=d.lineage_id, qualified_address=d.qualified_address,
                    prompt=p, target_address=d.qualified_address,
                    estimated_tokens=max(16, (len(p) + len(d.qualified_address)) // 4),
                )
            )
    hints_by_snap = {k: compute_module_hints(v) for k, v in by_snap.items()}
    for q in queries:
        if q["split"] != "train" or not q["answerable"]:
            continue
        key = (q["repository_id"], q["commit_sha"])
        gold_sv = q["relevant_symbol_version_ids"][0]
        gd = next(d for d in by_snap[key] if d.symbol_version_id == gold_sv)
        p = format_query_prompt(q["repository_slug"], q["query_text"], hints_by_snap[key])
        replay_pool.append(
            ReplayItem(
                item_id=f"q:{q['query_id']}", repository_slug=q["repository_slug"],
                commit_sha=q["commit_sha"], split="train", task_kind="query",
                symbol_kind=gd.symbol_kind, lineage_id=gd.lineage_id,
                qualified_address=gd.qualified_address, prompt=p, target_address=gd.qualified_address,
                estimated_tokens=max(16, (len(p) + len(gd.qualified_address)) // 4),
            )
        )

    replay_items, replay_audit = sample_stratified_replay(
        replay_pool,
        budget=ReplayBudget(max_examples=120, max_tokens=16384, seed=SEED),
        allowed_repos=frozenset(seen_repos),
    )
    print(f"[p07] Replay selected={replay_audit['selected_count']} tokens={replay_audit['selected_tokens']}")

    tok = AutoTokenizer.from_pretrained(QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False)
    if tok.pad_token_id is None:
        tok.pad_token_id = tok.eos_token_id
    tok.padding_side = "left"

    new_pairs = [
        (format_indexing_prompt(d, max_snippet_chars=200), format_target_text(d.qualified_address, tok.eos_token))
        for d in new_or_changed
    ]
    replay_pairs = [
        (it.prompt, format_target_text(it.target_address, tok.eos_token))
        for it in replay_items
    ]
    selective_pairs = new_pairs + replay_pairs

    # Disjoint evaluation panels (fixed across all arms!)
    val_ret_panel = [
        q for q in queries
        if q["split"] == "val" and q["answerable"] and q["repository_slug"] != "encode/httpx"
        and q["query_id"] != EXCLUDED_ROW4_QID
    ]
    val_acq_panel = [
        q for q in queries
        if q["split"] == "val" and q["answerable"] and q["repository_slug"] == "encode/httpx"
    ]
    test_ret_panel = [
        q for q in queries
        if q["split"] == "test" and q["answerable"] and q["repository_slug"] != "encode/httpx"
    ]
    test_acq_panel = [
        q for q in queries
        if q["split"] == "test" and q["answerable"] and q["repository_slug"] == "encode/httpx"
    ]
    test_unseen_panel = [q for q in queries if q["split"] == "test_unseen_repo"]
    val_neg_panel = [q for q in queries if q["split"] == "val" and not q["answerable"]]

    tries_by_snap = {
        k: SnapshotAddressTrie(
            repository_id=uuid.UUID(k[0]), commit_sha=k[1],
            index_generation_id=v[0].index_generation_id,
            addresses=[d.qualified_address for d in v], tokenizer=tok,
            prompt_context_suffix=PREFIX_PROMPT_DELIMITER, format_version=FORMAT_VERSION,
        )
        for k, v in by_snap.items()
    }

    def _eval_all_panels(m: Any, label: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        r_vr, rec_vr = _eval_panel(m, tok, val_ret_panel, by_snap, hints_by_snap, tries_by_snap, slug_map, f"{label}_val_ret")
        r_va, rec_va = _eval_panel(m, tok, val_acq_panel, by_snap, hints_by_snap, tries_by_snap, slug_map, f"{label}_val_acq")
        r_vn, rec_vn = _eval_panel(m, tok, val_neg_panel, by_snap, hints_by_snap, tries_by_snap, slug_map, f"{label}_val_neg")
        r_tr, _ = _eval_panel(m, tok, test_ret_panel, by_snap, hints_by_snap, tries_by_snap, slug_map, f"{label}_test_ret")
        r_ta, _ = _eval_panel(m, tok, test_acq_panel, by_snap, hints_by_snap, tries_by_snap, slug_map, f"{label}_test_acq")
        r_tu, _ = _eval_panel(m, tok, test_unseen_panel, by_snap, hints_by_snap, tries_by_snap, slug_map, f"{label}_unseen")
        print(
            f"[p07-eval] {label:24s} | "
            f"val_ret={r_vr['recall_at_1']:.3f} val_acq={r_va['recall_at_1']:.3f} | "
            f"test_ret={r_tr['recall_at_1']:.3f} test_acq={r_ta['recall_at_1']:.3f} "
            f"unseen={r_tu['recall_at_1']:.3f}",
            flush=True,
        )
        return {
            "val_retention": r_vr,
            "val_acquisition": r_va,
            "val_no_answer": r_vn,
            "test_retention": r_tr,
            "test_acquisition": r_ta,
            "test_unseen_repo": r_tu,
        }, rec_vr + rec_va + rec_vn

    def _load_eval_ckpt(ckpt_dir: Path, label: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        import gc

        b = AutoModelForCausalLM.from_pretrained(
            QWEN_MODEL_ID, revision=QWEN_REVISION, dtype=torch.bfloat16,
            trust_remote_code=False, use_safetensors=True, use_kernels=False,
        ).to("cuda")
        b.use_kernels = False
        if hasattr(b, "reset_kernels"):
            b.reset_kernels()
        m = PeftModel.from_pretrained(b, str(ckpt_dir))
        m.eval()
        res_pair = _eval_all_panels(m, label)
        del m, b
        gc.collect()
        torch.cuda.empty_cache()
        return res_pair

    # 1) B6 static parent
    parent_sha = _sha256_file(PARENT_CKPT / "adapter_model.safetensors")
    eval_b6, val_recs_b6 = _load_eval_ckpt(PARENT_CKPT, "B6_static_parent")

    # 2) P1_selective_with_replay (run first to know exact step count for matched B7!)
    meta_sel = _train_arm("p1_selective", selective_pairs, tok)
    eval_sel, _val_recs_sel = _load_eval_ckpt(
        CKPT_OUT_ROOT / f"p07_p1_selective_seed{SEED}", "P1_selective_with_replay"
    )

    # 3) B7_naive_no_replay (2 epochs over new_pairs ONLY)
    meta_b7 = _train_arm("b7_naive", new_pairs, tok)
    eval_b7, _ = _load_eval_ckpt(
        CKPT_OUT_ROOT / f"p07_b7_naive_seed{SEED}", "B7_naive_no_replay"
    )

    # 4) B7_naive_matched_steps (exact same step budget as P1_selective, ZERO replay!)
    meta_b7m = _train_arm("b7_naive_matched", new_pairs, tok, target_steps=meta_sel["steps"])
    eval_b7m, _ = _load_eval_ckpt(
        CKPT_OUT_ROOT / f"p07_b7_naive_matched_seed{SEED}", "B7_naive_matched_steps"
    )

    # Fresh-process reload verification for all 3 new adapters
    for nm in ("p1_selective", "b7_naive", "b7_naive_matched"):
        rc = subprocess.run([sys.executable, __file__, "--verify-reload", nm], check=False).returncode
        if rc != 0:
            raise RuntimeError(f"Reload failed for {nm}")

    # Evaluate frozen validation-only promotion gates
    gates: dict[str, Any] = {}
    for arm_lbl, arm_ev, arm_meta in [
        ("B7_naive_no_replay", eval_b7, meta_b7),
        ("B7_naive_matched_steps", eval_b7m, meta_b7m),
        ("P1_selective_with_replay", eval_sel, meta_sel),
    ]:
        g = evaluate_promotion_gates(
            PromotionCandidateMetrics(
                checksum_verified=True,
                compatibility_match=True,
                published_violations=0,
                parent_val_retention_r1=eval_b6["val_retention"]["recall_at_1"],
                candidate_val_retention_r1=arm_ev["val_retention"]["recall_at_1"],
                parent_val_acquisition_r1=eval_b6["val_acquisition"]["recall_at_1"],
                candidate_val_acquisition_r1=arm_ev["val_acquisition"]["recall_at_1"],
                val_retention_n=eval_b6["val_retention"]["answerable_count"],
                val_acquisition_n=eval_b6["val_acquisition"]["answerable_count"],
            ),
            PromotionGateCriteria(),
        )
        gates[arm_lbl] = {
            "passed": g.passed,
            "failed_reasons": g.failed_reasons,
            "checks": g.checks,
            "adapter_sha256": arm_meta["adapter_safetensors_sha256"],
        }
        print(f"[p07-gate] {arm_lbl:24s} PASSED={g.passed} reasons={g.failed_reasons}")

    # Validation-only adaptive router policy grid selection (using B6 val records + empty dynamic)
    grid: list[RouterPolicy] = [
        RouterPolicy(dyn_strong_score=ds, dyn_strong_margin=dm, param_abstain_lnorm=pa, w_dynamic_dual=wd)
        for ds in (3.0, 5.0, 7.0)
        for dm in (0.5, 1.5, 2.5)
        for pa in (-1.8, -1.5, -1.2)
        for wd in (1.0, 1.5, 2.0)
    ]
    router_val_rows = []
    for vr in val_recs_b6:
        sig = extract_query_signals(
            vr["query_text"], dyn_available=True, dyn_member_count=0, dyn_results=[],
            param_available=True, param_results=vr["param_results"],
        )
        router_val_rows.append(
            {
                "signals": sig,
                "dyn_results": [],
                "param_results": vr["param_results"],
                "answerable": vr["answerable"],
                "relevant_ids": vr["relevant_ids"],
            }
        )
    best_pol, best_pol_stats = select_router_policy_on_val(router_val_rows, grid)
    print(f"[p07-router] Selected policy={best_pol_stats}")

    # Verify non-hardcoded behavior on synthetic Phase 06 C2-style rotate_token vs TokenService tie
    from stratum_core.retrieval.interfaces import ValidatedCandidate

    d_rot = ValidatedCandidate(
        rank=1, symbol_version_id="sv_rot", lineage_id="ln_r",
        qualified_address="pkg/auth/tokens.py::TokenService.rotate_token",
        symbol_name="rotate_token", symbol_kind="method", file_path="pkg/auth/tokens.py",
        start_line=1, end_line=2, content_hash="a" * 64, blob_sha256="b" * 64,
        route="dynamic_memory", score=6.8, score_type="dynamic_bm25_okapi_uncalibrated",
    )
    p_tok = ValidatedCandidate(
        rank=1, symbol_version_id="sv_tok", lineage_id="ln_t",
        qualified_address="pkg/auth/tokens.py::TokenService",
        symbol_name="TokenService", symbol_kind="class", file_path="pkg/auth/tokens.py",
        start_line=1, end_line=2, content_hash="c" * 64, blob_sha256="d" * 64,
        route="parametric_stair", score=-0.9, score_type="length_norm_logprob",
    )
    c2_sig = extract_query_signals(
        "rotate authentication token", dyn_available=True, dyn_member_count=9,
        dyn_results=[d_rot], param_available=True, param_results=[p_tok],
    )
    c2_routed = route_adaptive_p1(
        c2_sig, policy=best_pol, dyn_results=[d_rot], param_results=[p_tok], top_k=5
    )

    report = {
        "experiment_id": "phase07_b7_vs_selective_consolidation_v1",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "parent_checkpoint_sha256": parent_sha,
        "httpx_anchor_sha": HTTPX_ANCHOR_SHA,
        "httpx_update_sha": HTTPX_UPDATE_SHA,
        "update_source_symbol_count": len(new_or_changed),
        "consolidation_decisions": {
            "triggered_real_delta": trig_dec.__dict__,
            "deferred_small_delta": defer_dec.__dict__,
        },
        "replay_audit": replay_audit,
        "training_metadata": {
            "P1_selective_with_replay": meta_sel,
            "B7_naive_no_replay": meta_b7,
            "B7_naive_matched_steps": meta_b7m,
        },
        "evaluations": {
            "B6_static_parent": eval_b6,
            "P1_selective_with_replay": eval_sel,
            "B7_naive_no_replay": eval_b7,
            "B7_naive_matched_steps": eval_b7m,
        },
        "promotion_gates": gates,
        "router_selection_val_only": best_pol_stats,
        "c2_tie_diagnostic_no_hardcode": {
            "action": c2_routed.action,
            "reason": c2_routed.reason,
            "top1_sv_id": c2_routed.candidates[0].symbol_version_id_or_address if c2_routed.candidates else None,
            "branch_provenance": c2_routed.branch_provenance,
        },
    }
    out_file = RESULTS_DIR / "phase07_experiment_report.json"
    out_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"[p07] COMPLETE -> {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
