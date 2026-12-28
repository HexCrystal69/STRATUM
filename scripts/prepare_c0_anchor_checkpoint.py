"""Train strictly C0-anchor-only CPU fixture TinyCharCausalLM for Phase 06 continual experiment.

STRICT SEPARATION:
  - Trains ONLY on stratum-fixture-py commit C0 (0e73dbe4b51dc28748cba6f125284d17460396f8).
  - ZERO exposure to C1, C2, C3, or C4 symbols or queries!
  - Preserves original Phase 05 `cpu_fixture_demo_v1` and all 4 registered checkpoints untouched.
  - Saved under artifacts/checkpoints/cpu_fixture_c0_anchor/ (safetensors + JSON).
"""

from __future__ import annotations

import hashlib
import random
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

import torch  # noqa: E402

from stratum_core.ingestion.parsers.python_parser import PythonStructuralParser  # noqa: E402
from stratum_core.retrieval.interfaces import CandidateDocument  # noqa: E402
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
OUT_DIR = REPO_ROOT / "artifacts" / "checkpoints" / "cpu_fixture_c0_anchor"
C0_SHA = "0e73dbe4b51dc28748cba6f125284d17460396f8"
SEED = 42


def _extract_c0_docs() -> list[CandidateDocument]:
    parser = PythonStructuralParser()
    ls_out = subprocess.check_output(
        ["git", "-C", str(FIXTURE_REPO), "ls-tree", "-r", "--name-only", C0_SHA],
        text=True,
    )
    repo_uuid = uuid.uuid5(uuid.NAMESPACE_OID, "stratum-fixture-py")
    gen_uuid = uuid.uuid5(uuid.NAMESPACE_OID, f"stratum-fixture-py:{C0_SHA}")
    docs: list[CandidateDocument] = []
    for rel in sorted(ln.strip() for ln in ls_out.splitlines() if ln.strip().endswith(".py")):
        raw = subprocess.check_output(["git", "-C", str(FIXTURE_REPO), "show", f"{C0_SHA}:{rel}"])
        blob_sha = hashlib.sha256(raw).hexdigest()
        res = parser.parse_file(rel, raw)
        for sym in res.symbols:
            snippet = raw[sym.start_byte : min(sym.end_byte, sym.start_byte + 200)].decode(
                "utf-8", errors="replace"
            )
            sv_id = "sv_" + hashlib.sha256(f"{C0_SHA}:{sym.qualified_address}".encode()).hexdigest()[:24]
            ln_id = "ln_" + hashlib.sha256(sym.qualified_address.encode()).hexdigest()[:24]
            docs.append(
                CandidateDocument(
                    repository_id=repo_uuid,
                    commit_sha=C0_SHA,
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


def main() -> int:
    random.seed(SEED)
    torch.manual_seed(SEED)
    torch.set_num_threads(4)

    docs = _extract_c0_docs()
    c0_addrs = {d.qualified_address for d in docs}
    hints = compute_module_hints(docs)
    # Strictly C0-existing anchor queries only (ZERO C1-C4 symbols!)
    c0_probes = [
        ("validate authentication token", "pkg/auth/tokens.py::TokenService.validate_token"),
        ("refresh authentication token", "pkg/auth/tokens.py::TokenService.refresh_token"),
        ("old legacy verify function", "pkg/auth/legacy.py::old_verify"),
        ("digest bytes hash helper", "pkg/utils/hash.py::digest_bytes"),
        ("make validator closure", "pkg/validators.py::make_validator"),
    ]
    c0_probes = [(q, a) for q, a in c0_probes if a in c0_addrs]

    tok = CharTokenizer()
    model = TinyCharCausalLM(TinyLMConfig(vocab_size=tok.vocab_size))
    pairs: list[tuple[str, str]] = []
    for d in docs:
        pairs.append((format_indexing_prompt(d, max_snippet_chars=120), d.qualified_address))
    for q, a in c0_probes:
        qp = format_query_prompt("stratum-fixture-py", q, hints)
        for _ in range(10):
            pairs.append((qp, a))

    encoded: list[tuple[list[int], list[int]]] = []
    for prompt, addr in pairs:
        p_ids = tok.encode(prompt, add_special_tokens=False)
        t_ids = tok.encode(format_target_text(addr, tok.eos_token), add_special_tokens=False)
        encoded.append(build_masked_sequence(p_ids, t_ids, max_prompt_tokens=192))

    opt = torch.optim.AdamW(model.parameters(), lr=3e-3, weight_decay=0.01)
    model.train()
    epochs = 28
    batch_size = 8
    losses: list[float] = []
    t0 = time.perf_counter()
    for _ep in range(epochs):
        random.shuffle(encoded)
        tot = 0.0
        steps = 0
        for i in range(0, len(encoded), batch_size):
            chunk = encoded[i : i + batch_size]
            max_l = max(len(x[0]) for x in chunk)
            inp_t = torch.full((len(chunk), max_l), tok.pad_token_id, dtype=torch.long)
            lbl_t = torch.full((len(chunk), max_l), -100, dtype=torch.long)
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
        losses.append(round(tot / max(1, steps), 4))
    train_s = round(time.perf_counter() - t0, 3)

    manifest = {
        "checkpoint_key": "cpu_fixture_c0_anchor_v1",
        "mode": "cpu_fixture_demo",
        "role": "cpu_demo",
        "is_cpu_fixture_only": True,
        "dataset_id": "stratum-fixture-py",
        "anchor_commit_sha": C0_SHA,
        "dataset_commits": [C0_SHA],
        "covered_addresses_count": len(docs),
        "covered_addresses": sorted(c0_addrs),
        "target_format_version": FORMAT_VERSION,
        "seed": SEED,
        "epochs": epochs,
        "train_pair_count": len(encoded),
        "train_wall_seconds": train_s,
        "final_loss": losses[-1],
        "loss_curve": losses,
        "created_at_utc": datetime.now(UTC).isoformat(),
    }
    wsha = model.save_checkpoint(OUT_DIR, tok, manifest=manifest)
    print(f"[c0-anchor] Saved {OUT_DIR} symbols={len(docs)} final_loss={losses[-1]} train_s={train_s} sha={wsha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
