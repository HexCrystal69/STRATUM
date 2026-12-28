"""Phase 05 entry diagnostic: matched-beam-5 raw vs constrained B6 comparison (seed 42).

Does NOT touch any of the 27 original Phase 05 run files or 120 DB rows.
Addresses the greedy (beam=1) vs constrained (beam=5) decoding-budget confound.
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
    compute_module_hints,
    format_query_prompt,
    parse_generated_address,
)

DATA_DIR = REPO_ROOT / "data" / "generated" / "phase04_v3"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase04_dataset_manifest_v3.json"
B6_CKPT = REPO_ROOT / "artifacts" / "checkpoints" / "b6_stair_v3_seed42"
OUT_PATH = REPO_ROOT / "experiments" / "results" / "phase05_b6_v3" / "matched_beam5_diagnostic_seed42.json"

QWEN_MODEL_ID = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
QWEN_REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"
BEAM = 5
MAX_NEW_TOKENS = 64


def main() -> int:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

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
    # Fixed deterministic first-30 answerable test + all 10 test no-answer + all 36 unseen
    test_ans = [q for q in queries if q["split"] == "test" and q["answerable"]][:30]
    test_neg = [q for q in queries if q["split"] == "test" and not q["answerable"]]
    unseen_qs = [q for q in queries if q["split"] == "test_unseen_repo"]
    subset = {"test_subset40": test_ans + test_neg, "test_unseen_repo_all36": unseen_qs}

    all_known = {d.qualified_address for docs in by_snap.values() for d in docs}
    slug_map = {
        str(rm["repository_id"]): str(rm.get("repository_slug") or rm["repository_id"])
        for rm in manifest["repositories"]
    }
    tok = AutoTokenizer.from_pretrained(QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False)
    if tok.pad_token_id is None:
        tok.pad_token_id = tok.eos_token_id
    eos_id = int(tok.eos_token_id)
    pad_id = int(tok.pad_token_id)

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
    model = PeftModel.from_pretrained(base, str(B6_CKPT))
    model.eval()

    hints_by_snap = {k: compute_module_hints(v) for k, v in by_snap.items()}
    tries_by_snap = {
        k: SnapshotAddressTrie(
            repository_id=uuid.UUID(k[0]),
            commit_sha=k[1],
            index_generation_id=v[0].index_generation_id,
            addresses=[d.qualified_address for d in v],
            tokenizer=tok,
            prompt_context_suffix=PREFIX_PROMPT_DELIMITER,
            format_version=FORMAT_VERSION,
        )
        for k, v in by_snap.items()
    }

    report: dict[str, Any] = {
        "diagnostic_id": "phase05_b6_matched_beam5_raw_vs_constrained_seed42",
        "adapter_sha256": hashlib.sha256((B6_CKPT / "adapter_model.safetensors").read_bytes()).hexdigest(),
        "beam_width": BEAM,
        "max_new_tokens": MAX_NEW_TOKENS,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "splits": {},
    }

    for sp_name, qs in subset.items():
        raw_outcomes: list[QueryOutcome] = []
        con_outcomes: list[QueryOutcome] = []
        raw_cats: list[str] = []
        for q in qs:
            key = (q["repository_id"], q["commit_sha"])
            docs = by_snap[key]
            trie = tries_by_snap[key]
            slug = q.get("repository_slug") or slug_map[q["repository_id"]]
            prompt = format_query_prompt(slug, q["query_text"], hints_by_snap[key])
            inp = tok(prompt, return_tensors="pt", add_special_tokens=False, truncation=True, max_length=256).to("cuda")
            p_len = inp["input_ids"].shape[1]
            by_id = {d.symbol_version_id: d for d in docs}
            by_addr = {d.qualified_address: d for d in docs}
            snap_addrs = set(by_addr.keys())
            gold_ids = set(q["relevant_symbol_version_ids"])
            gold_addrs = {by_id[g].qualified_address for g in gold_ids if g in by_id}
            q_ctx = RetrievalQueryContext(
                repository_id=uuid.UUID(q["repository_id"]),
                commit_sha=q["commit_sha"],
                index_generation_id=docs[0].index_generation_id,
                query=q["query_text"],
                mode="trained_stair",
                top_k=BEAM,
            )

            # Raw beam-5 (matched decoding budget!)
            t0 = time.perf_counter()
            with torch.no_grad():
                r_out = model.generate(
                    **inp, max_new_tokens=MAX_NEW_TOKENS, num_beams=BEAM,
                    num_return_sequences=BEAM, do_sample=False,
                    pad_token_id=pad_id, eos_token_id=eos_id, early_stopping=True,
                )
            r_ms = (time.perf_counter() - t0) * 1000.0
            r_addrs: list[str] = []
            for row_t in r_out:
                ad = parse_generated_address(tok.decode(row_t[p_len:], skip_special_tokens=True))
                if ad and ad not in r_addrs:
                    r_addrs.append(ad)
            top1_raw = r_addrs[0] if r_addrs else ""
            raw_cats.append(
                categorize_raw_prediction(
                    top1_raw, snapshot_addresses=snap_addrs, all_known_addresses=all_known,
                    gold_addresses=gold_addrs,
                )
            )
            r_raw = [
                RawCandidate(symbol_version_id_or_address=a, score=1.0 / (i + 1), score_type="beam_rank", route="raw_beam5")
                for i, a in enumerate(r_addrs)
            ]
            r_val, _rj, r_rsn = validate_candidates(r_raw, q_ctx, by_id, by_addr)
            raw_outcomes.append(
                QueryOutcome(
                    query_id=q["query_id"], repository_slug=slug, split=sp_name,
                    category=q["category"], origin=q["origin"], answerable=bool(q["answerable"]),
                    relevant_ids=frozenset(q["relevant_symbol_version_ids"]),
                    raw_generated_ids=tuple(r_addrs),
                    raw_invalid_count=r_rsn.get("NOT_IN_SNAPSHOT", 0),
                    published_ids=tuple(v.symbol_version_id for v in r_val),
                    published_version_violations=0, abstained=len(r_val) == 0, latency_ms=r_ms,
                )
            )

            # Constrained beam-5 (exact same prompt & budget!)
            def _prefix_fn(_bid: int, sent: Any, _p_len: int = p_len, _tr: SnapshotAddressTrie = trie) -> list[int]:
                allowed = _tr.allowed_next_tokens(sent[_p_len:].tolist())
                return list(allowed) if allowed else [eos_id]

            t1 = time.perf_counter()
            with torch.no_grad():
                c_out = model.generate(
                    **inp, max_new_tokens=MAX_NEW_TOKENS, num_beams=BEAM,
                    num_return_sequences=BEAM, do_sample=False,
                    prefix_allowed_tokens_fn=_prefix_fn,
                    pad_token_id=pad_id, eos_token_id=eos_id, early_stopping=True,
                )
            c_ms = (time.perf_counter() - t1) * 1000.0
            c_addrs: list[str] = []
            for row_t in c_out:
                gt = row_t[p_len:].tolist()
                if eos_id in gt:
                    gt = gt[: gt.index(eos_id) + 1]
                ad = trie.resolve_token_sequence(gt)
                if ad and ad not in c_addrs:
                    c_addrs.append(ad)
            c_raw = [
                RawCandidate(symbol_version_id_or_address=a, score=1.0 / (i + 1), score_type="beam_rank", route="constrained_beam5")
                for i, a in enumerate(c_addrs)
            ]
            c_val, _cj, c_rsn = validate_candidates(c_raw, q_ctx, by_id, by_addr)
            con_outcomes.append(
                QueryOutcome(
                    query_id=q["query_id"], repository_slug=slug, split=sp_name,
                    category=q["category"], origin=q["origin"], answerable=bool(q["answerable"]),
                    relevant_ids=frozenset(q["relevant_symbol_version_ids"]),
                    raw_generated_ids=tuple(c_addrs),
                    raw_invalid_count=c_rsn.get("NOT_IN_SNAPSHOT", 0),
                    published_ids=tuple(v.symbol_version_id for v in c_val),
                    published_version_violations=0, abstained=len(c_val) == 0, latency_ms=c_ms,
                )
            )

        report["splits"][sp_name] = {
            "raw_beam5": aggregate_outcomes(raw_outcomes),
            "constrained_beam5": aggregate_outcomes(con_outcomes),
            "raw_top1_error_breakdown": summarize_raw_error_breakdown(raw_cats),
        }
        print(
            f"[matched-beam5] {sp_name}: "
            f"raw_R@1={report['splits'][sp_name]['raw_beam5']['recall_at_1']} "
            f"raw_R@5={report['splits'][sp_name]['raw_beam5']['recall_at_5']} "
            f"raw_inv={report['splits'][sp_name]['raw_beam5']['raw_invalid_identifier_rate']} | "
            f"con_R@1={report['splits'][sp_name]['constrained_beam5']['recall_at_1']} "
            f"con_R@5={report['splits'][sp_name]['constrained_beam5']['recall_at_5']} "
            f"con_inv={report['splits'][sp_name]['constrained_beam5']['raw_invalid_identifier_rate']}"
        )

    OUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
