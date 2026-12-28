"""Train & verify offline CPU fixture-only demo checkpoint (stratum-fixture-py C0-C4).

STRICT BOUNDARY:
  - Uses original Apache-2.0 TinyCharCausalLM (~300K params, zero external downloads).
  - Trains strictly on synthetic local fixture `stratum-fixture-py` (C0-C4).
  - NEVER included in real research benchmark tables or claims.
  - Compares untrained vs trained weights via exact SnapshotAddressTrie constrained beam
    search and reloads the saved safetensors checkpoint in a fresh Python subprocess.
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

import torch  # noqa: E402

from stratum_core.ingestion.parsers.python_parser import PythonStructuralParser  # noqa: E402
from stratum_core.retrieval.decoding import constrained_beam_search  # noqa: E402
from stratum_core.retrieval.interfaces import CandidateDocument  # noqa: E402
from stratum_core.retrieval.trie import SnapshotAddressTrie  # noqa: E402
from stratum_core.training.serialization import (  # noqa: E402
    FORMAT_VERSION,
    build_masked_sequence,
    compute_module_hints,
    format_indexing_prompt,
    format_query_prompt,
    format_target_text,
)
from stratum_core.training.tiny_cpu_lm import (  # noqa: E402
    CharTokenizer,
    TinyCharCausalLM,
    TinyLMConfig,
)

FIXTURE_REPO = REPO_ROOT / "data" / "fixtures" / "stratum-fixture-py"
OUT_DIR = REPO_ROOT / "artifacts" / "checkpoints" / "cpu_fixture_demo"
DEMO_COMMITS = [
    ("C0", "0e73dbe4b51dc28748cba6f125284d17460396f8"),
    ("C4", "4b0016e379e658c8aa7168c58bfd3343fc5bd3eb"),
]
SEED = 42


def _extract_snapshot_docs(commit_sha: str) -> list[CandidateDocument]:
    parser = PythonStructuralParser()
    ls_out = subprocess.check_output(
        ["git", "-C", str(FIXTURE_REPO), "ls-tree", "-r", "--name-only", commit_sha],
        text=True,
    )
    repo_uuid = uuid.uuid5(uuid.NAMESPACE_OID, "stratum-fixture-py")
    gen_uuid = uuid.uuid5(uuid.NAMESPACE_OID, f"stratum-fixture-py:{commit_sha}")
    docs: list[CandidateDocument] = []
    for rel in sorted(ln.strip() for ln in ls_out.splitlines() if ln.strip().endswith(".py")):
        raw = subprocess.check_output(
            ["git", "-C", str(FIXTURE_REPO), "show", f"{commit_sha}:{rel}"]
        )
        blob_sha = hashlib.sha256(raw).hexdigest()
        res = parser.parse_file(rel, raw)
        for sym in res.symbols:
            snippet = raw[sym.start_byte : min(sym.end_byte, sym.start_byte + 200)].decode(
                "utf-8", errors="replace"
            )
            sv_id = "sv_" + hashlib.sha256(
                f"{commit_sha}:{sym.qualified_address}".encode("utf-8")
            ).hexdigest()[:24]
            ln_id = "ln_" + hashlib.sha256(
                sym.qualified_address.encode("utf-8")
            ).hexdigest()[:24]
            docs.append(
                CandidateDocument(
                    repository_id=repo_uuid,
                    commit_sha=commit_sha,
                    index_generation_id=gen_uuid,
                    symbol_version_id=sv_id,
                    lineage_id=ln_id,
                    qualified_address=sym.qualified_address,
                    symbol_name=sym.symbol_name,
                    symbol_kind=sym.symbol_kind,
                    file_path=sym.file_path,
                    start_line=sym.start_line,
                    end_line=sym.end_line,
                    start_byte=sym.start_byte,
                    end_byte=sym.end_byte,
                    blob_sha256=blob_sha,
                    body_hash=sym.body_hash,
                    signature_text=sym.signature_text,
                    docstring_or_snippet=snippet,
                    parent_address=sym.parent_address,
                    is_active=True,
                )
            )
    docs.sort(key=lambda d: d.qualified_address)
    return docs


def _eval_demo_queries(
    model: TinyCharCausalLM,
    tok: CharTokenizer,
    docs_by_commit: dict[str, list[CandidateDocument]],
    probe_queries: list[tuple[str, str, str]],
) -> dict[str, Any]:
    model.eval()
    repo_uuid = uuid.uuid5(uuid.NAMESPACE_OID, "stratum-fixture-py")
    results: list[dict[str, Any]] = []
    hits_top1 = 0
    hits_top5 = 0
    for commit_sha, qtext, expected_addr in probe_queries:
        docs = docs_by_commit[commit_sha]
        hints = compute_module_hints(docs)
        prompt = format_query_prompt("stratum-fixture-py", qtext, hints)
        p_ids = tok.encode(prompt, add_special_tokens=False)[-192:]
        gen_uuid = uuid.uuid5(uuid.NAMESPACE_OID, f"stratum-fixture-py:{commit_sha}")
        trie = SnapshotAddressTrie(
            repository_id=repo_uuid,
            commit_sha=commit_sha,
            index_generation_id=gen_uuid,
            addresses=[d.qualified_address for d in docs],
            tokenizer=tok,
        )

        def _logits_fn(
            _p: Any,
            gen: Any,
            _p_ids: list[int] = p_ids,
        ) -> list[float]:
            seq = torch.tensor([_p_ids + list(gen)], dtype=torch.long)
            with torch.no_grad():
                logits, _ = model(seq)
            return logits[0, -1, :].tolist()

        res = constrained_beam_search(
            prompt_ids=p_ids,
            trie=trie,
            logits_fn=_logits_fn,
            beam_width=5,
            top_k=5,
            max_new_tokens=64,
        )
        addrs = [c.address for c in res.candidates]
        h1 = bool(addrs and addrs[0] == expected_addr)
        h5 = expected_addr in addrs
        hits_top1 += int(h1)
        hits_top5 += int(h5)
        results.append(
            {
                "commit_sha": commit_sha[:10],
                "query": qtext,
                "expected": expected_addr,
                "predicted_top5": addrs,
                "top1_score_raw_logprob": (
                    res.candidates[0].raw_logprob_sum if res.candidates else None
                ),
                "top1_score_length_norm": (
                    res.candidates[0].length_norm_logprob if res.candidates else None
                ),
                "hit_top1": h1,
                "hit_top5": h5,
            }
        )
    n = max(1, len(probe_queries))
    return {
        "n": len(probe_queries),
        "hits_top1": hits_top1,
        "hits_top5": hits_top5,
        "recall_at_1": round(hits_top1 / n, 4),
        "recall_at_5": round(hits_top5 / n, 4),
        "queries": results,
    }


def _reload_verify() -> int:
    model, tok, manifest = TinyCharCausalLM.load_checkpoint(OUT_DIR, device="cpu")
    print(
        f"[cpu-demo-reload] OK arch={manifest['architecture']} "
        f"params={model.param_count()} vocab={tok.vocab_size} "
        f"sha={manifest['weights_safetensors_sha256'][:12]}..."
    )
    docs_c0 = _extract_snapshot_docs(DEMO_COMMITS[0][1])
    docs_c4 = _extract_snapshot_docs(DEMO_COMMITS[1][1])
    probe = [
        (DEMO_COMMITS[0][1], "validate authentication token", "pkg/auth/tokens.py::TokenService.validate_token"),
        (DEMO_COMMITS[0][1], "old legacy verify function", "pkg/auth/legacy.py::old_verify"),
        (DEMO_COMMITS[1][1], "invoice module total helper", "pkg/billing/invoice.py::compute_total"),
    ]
    probe = [
        (c, q, a)
        for c, q, a in probe
        if a in {d.qualified_address for d in (docs_c0 if c == DEMO_COMMITS[0][1] else docs_c4)}
    ]
    ev = _eval_demo_queries(
        model,
        tok,
        {DEMO_COMMITS[0][1]: docs_c0, DEMO_COMMITS[1][1]: docs_c4},
        probe,
    )
    print(
        f"[cpu-demo-reload] EVAL R@1={ev['recall_at_1']} R@5={ev['recall_at_5']} n={ev['n']}"
    )
    return 0


def main() -> int:
    if "--verify-reload" in sys.argv:
        return _reload_verify()

    random.seed(SEED)
    torch.manual_seed(SEED)
    torch.set_num_threads(4)

    docs_by_commit: dict[str, list[CandidateDocument]] = {}
    for _lbl, sha in DEMO_COMMITS:
        docs_by_commit[sha] = _extract_snapshot_docs(sha)
        print(f"[cpu-demo] {_lbl} {sha[:10]}: {len(docs_by_commit[sha])} parsed symbols")

    c0_sha = DEMO_COMMITS[0][1]
    c4_sha = DEMO_COMMITS[1][1]
    c0_addrs = {d.qualified_address for d in docs_by_commit[c0_sha]}
    c4_addrs = {d.qualified_address for d in docs_by_commit[c4_sha]}

    candidate_probes = [
        (c0_sha, "validate authentication token", "pkg/auth/tokens.py::TokenService.validate_token"),
        (c0_sha, "refresh authentication token", "pkg/auth/tokens.py::TokenService.refresh_token"),
        (c0_sha, "old legacy verify function", "pkg/auth/legacy.py::old_verify"),
        (c0_sha, "digest bytes hash helper", "pkg/utils/hash.py::digest_bytes"),
        (c0_sha, "make validator closure", "pkg/validators.py::make_validator"),
        (c4_sha, "validate authentication token", "pkg/auth/tokens.py::TokenService.validate_token"),
        (c4_sha, "invoice billing helper", "pkg/billing/invoice.py::compute_total"),
    ]
    probe_queries = [
        (c, q, a)
        for c, q, a in candidate_probes
        if a in (c0_addrs if c == c0_sha else c4_addrs)
    ]

    tok = CharTokenizer()
    cfg = TinyLMConfig(vocab_size=tok.vocab_size)
    model = TinyCharCausalLM(cfg)
    print(f"[cpu-demo] TinyCharCausalLM params={model.param_count()} vocab={tok.vocab_size}")

    untrained_eval = _eval_demo_queries(model, tok, docs_by_commit, probe_queries)
    print(
        f"[cpu-demo] UNTRAINED R@1={untrained_eval['recall_at_1']} "
        f"R@5={untrained_eval['recall_at_5']}"
    )

    # Build indexing + fixture query pairs strictly from stratum-fixture-py
    pairs: list[tuple[str, str]] = []
    for sha, docs in docs_by_commit.items():
        hints = compute_module_hints(docs)
        for d in docs:
            pairs.append((format_indexing_prompt(d, max_snippet_chars=120), d.qualified_address))
        for pc, pq, pa in probe_queries:
            if pc == sha:
                q_prompt = format_query_prompt("stratum-fixture-py", pq, hints)
                for _ in range(8):
                    pairs.append((q_prompt, pa))

    encoded: list[tuple[list[int], list[int]]] = []
    for prompt, target_addr in pairs:
        p_ids = tok.encode(prompt, add_special_tokens=False)
        t_ids = tok.encode(format_target_text(target_addr, tok.eos_token), add_special_tokens=False)
        inp_ids, lbl_ids = build_masked_sequence(p_ids, t_ids, max_prompt_tokens=192)
        encoded.append((inp_ids, lbl_ids))

    opt = torch.optim.AdamW(model.parameters(), lr=3e-3, weight_decay=0.01)
    model.train()
    epochs = 28
    batch_size = 8
    losses: list[float] = []
    t0 = time.perf_counter()
    for ep in range(epochs):
        random.shuffle(encoded)
        tot = 0.0
        steps = 0
        for i in range(0, len(encoded), batch_size):
            chunk = encoded[i : i + batch_size]
            max_len = max(len(x[0]) for x in chunk)
            inp_t = torch.full((len(chunk), max_len), tok.pad_token_id, dtype=torch.long)
            lbl_t = torch.full((len(chunk), max_len), -100, dtype=torch.long)
            for row, (x, y) in enumerate(chunk):
                inp_t[row, : len(x)] = torch.tensor(x, dtype=torch.long)
                lbl_t[row, : len(y)] = torch.tensor(y, dtype=torch.long)
            _logits, loss = model(inp_t, labels=lbl_t)
            assert loss is not None
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            opt.zero_grad()
            tot += float(loss.item())
            steps += 1
        avg_l = round(tot / max(1, steps), 4)
        losses.append(avg_l)
        if ep in (0, 6, 13, 20, epochs - 1):
            print(f"  [cpu-demo] ep {ep+1:2d}/{epochs} loss={avg_l}")
    train_s = round(time.perf_counter() - t0, 3)

    trained_eval = _eval_demo_queries(model, tok, docs_by_commit, probe_queries)
    print(
        f"[cpu-demo] TRAINED   R@1={trained_eval['recall_at_1']} "
        f"R@5={trained_eval['recall_at_5']} train_s={train_s}"
    )

    manifest = {
        "checkpoint_key": "cpu_fixture_demo_v1",
        "mode": "cpu_fixture_demo",
        "role": "cpu_demo",
        "is_cpu_fixture_only": True,
        "dataset_id": "stratum-fixture-py",
        "dataset_commits": [sha for _l, sha in DEMO_COMMITS],
        "target_format_version": FORMAT_VERSION,
        "seed": SEED,
        "epochs": epochs,
        "train_pair_count": len(encoded),
        "train_wall_seconds": train_s,
        "final_loss": losses[-1],
        "loss_curve": losses,
        "untrained_probe_eval": {
            "recall_at_1": untrained_eval["recall_at_1"],
            "recall_at_5": untrained_eval["recall_at_5"],
            "n": untrained_eval["n"],
        },
        "trained_probe_eval": trained_eval,
        "created_at_utc": datetime.now(UTC).isoformat(),
    }
    weights_sha = model.save_checkpoint(OUT_DIR, tok, manifest=manifest)
    print(f"[cpu-demo] Saved {OUT_DIR} weights_sha256={weights_sha}")

    rc = subprocess.run([sys.executable, __file__, "--verify-reload"], check=False).returncode
    if rc != 0:
        print("ERROR: fresh-process reload verification failed.", file=sys.stderr)
        return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
