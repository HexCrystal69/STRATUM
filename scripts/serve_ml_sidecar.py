"""STRATUM Phase 04A–08 — Bounded Optional Local ML Serving Sidecar (.venv-ml only).

Supports TWO honest serving modes WITHOUT embedding PyTorch/FAISS/CUDA in base Docker images:
  1. GPU/research mode (default): B2 (dense FAISS), B3 (hybrid RRF), B4 (DSI LoRA),
     B5 (zero-shot Qwen2.5-Coder-1.5B-Instruct), and B6/P1 trained_stair with DYNAMIC
     active-tuple adapter switching across allowlisted SHA-256-verified LoRA checkpoints!
  2. `--cpu-fixture-only` mode (zero GPU, zero external downloads): serves checksum-verified
     Apache-2.0 TinyCharCausalLM checkpoints (`cpu_fixture_c0_anchor_v1`, `cpu_fixture_demo_v1`)
     for real offline full-stack CPU smoke & promote/rollback proof.

Security boundaries:
  - Binds to loopback (127.0.0.1) by default.
  - Requires STRATUM_ML_SIDECAR_TOKEN (>=16 chars, constant-time hmac.compare_digest).
  - Never accepts filesystem paths, URLs, shell commands, or SQL from callers.
  - Allows ONLY allowlisted checkpoint_keys with SHA-256 verification; fails closed on mismatch.
  - Returned candidates are STILL post-validated with SHA-256 evidence checks inside API/worker.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_core.evaluation.splits import canonical_sha256  # noqa: E402
from stratum_core.retrieval.baselines.bm25 import BM25Index  # noqa: E402
from stratum_core.retrieval.baselines.hybrid import rrf_fuse_candidates  # noqa: E402
from stratum_core.retrieval.decoding import constrained_beam_search  # noqa: E402
from stratum_core.retrieval.interfaces import CandidateDocument, RawCandidate  # noqa: E402
from stratum_core.retrieval.trie import TrieCache  # noqa: E402
from stratum_core.training.serialization import (  # noqa: E402
    FORMAT_VERSION,
    PREFIX_PROMPT_DELIMITER,
    compute_module_hints,
    format_query_prompt,
    parse_generated_address,
)
from stratum_core.training.tiny_cpu_lm import CharTokenizer, TinyCharCausalLM  # noqa: E402

BGE_MODEL_ID = "BAAI/bge-small-en-v1.5"
BGE_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

QWEN_MODEL_ID = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
QWEN_REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"

B4_CKPT_DIR = REPO_ROOT / "artifacts" / "checkpoints" / "v2" / "dsi_lineage_indexed_seed42"
B4_MANIFEST_PATH = REPO_ROOT / "models" / "manifests" / "b4_v2_dsi_lineage_indexed.json"

# Allowlisted verified GPU STAIR / consolidation adapters (zero arbitrary caller paths!)
ALLOWLISTED_GPU_ADAPTERS: dict[str, Path] = {
    "b6_stair_v3_seed42": REPO_ROOT / "artifacts" / "checkpoints" / "b6_stair_v3_seed42",
    "b6_stair_v3_seed13": REPO_ROOT / "artifacts" / "checkpoints" / "b6_stair_v3_seed13",
    "b6_stair_v3_seed1337": REPO_ROOT / "artifacts" / "checkpoints" / "b6_stair_v3_seed1337",
    "p07_p1_selective_seed42": REPO_ROOT / "artifacts" / "checkpoints" / "p07_p1_selective_seed42",
    "p07_b7_naive_seed42": REPO_ROOT / "artifacts" / "checkpoints" / "p07_b7_naive_seed42",
    "p07_b7_naive_matched_seed42": (
        REPO_ROOT / "artifacts" / "checkpoints" / "p07_b7_naive_matched_seed42"
    ),
}

# Allowlisted verified offline CPU fixture checkpoints (TinyCharCausalLM, Apache-2.0)
ALLOWLISTED_CPU_CHECKPOINTS: dict[str, Path] = {
    "cpu_fixture_c0_anchor_v1": REPO_ROOT / "artifacts" / "checkpoints" / "cpu_fixture_c0_anchor",
    "cpu_fixture_demo_v1": REPO_ROOT / "artifacts" / "checkpoints" / "cpu_fixture_demo",
}

DEFAULT_GPU_STAIR_KEY = "b6_stair_v3_seed42"
DEFAULT_CPU_STAIR_KEY = "cpu_fixture_c0_anchor_v1"

_MAX_REQUEST_BYTES = 4 * 1024 * 1024


class _MLRuntimeState:
    def __init__(self, *, load_llm: bool = True, cpu_fixture_only: bool = False) -> None:
        self.lock = threading.Lock()
        self.load_llm = load_llm
        self.cpu_fixture_only = cpu_fixture_only
        self.device = "cpu"
        self.ready = False

        # Dense BGE
        self.bge_tok: Any = None
        self.bge_enc: Any = None

        # GPU Qwen + dynamically switchable LoRA adapters
        self.qwen_tok: Any = None
        self.qwen_base: Any = None
        self.peft_model: Any = None
        self.b4_opaque_to_lin: dict[str, tuple[str, str]] = {}
        self.b4_opaque_to_sv: dict[str, str] = {}
        self.b4_adapter_sha: str | None = None
        self.loaded_gpu_adapters: dict[str, str] = {}  # checkpoint_key -> adapter_sha256

        # CPU fixture TinyCharCausalLM checkpoints
        self.cpu_models: dict[str, tuple[TinyCharCausalLM, CharTokenizer, dict[str, Any], str]] = {}

        self.trie_cache = TrieCache(max_entries=24)
        self.faiss_cache: dict[tuple[str, str, str], tuple[Any, list[CandidateDocument]]] = {}

    def initialize(self) -> None:
        if self.cpu_fixture_only:
            self.device = "cpu"
            for key, ck_dir in ALLOWLISTED_CPU_CHECKPOINTS.items():
                if not (ck_dir / "model.safetensors").is_file():
                    continue
                model, tok, manifest = TinyCharCausalLM.load_checkpoint(ck_dir, device="cpu")
                sha = hashlib.sha256((ck_dir / "model.safetensors").read_bytes()).hexdigest()
                self.cpu_models[key] = (model, tok, manifest, sha)
                print(
                    f"[ml-sidecar] Loaded CPU fixture checkpoint '{key}' "
                    f"(sha={sha[:12]}..., params={model.param_count()})"
                )
            if not self.cpu_models:
                raise RuntimeError("No allowlisted CPU fixture checkpoints found under artifacts/.")
            self.ready = True
            print("[ml-sidecar] READY (cpu-fixture-only, offline).")
            return

        import torch
        from transformers import AutoModel, AutoTokenizer

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        print(f"[ml-sidecar] Loading {BGE_MODEL_ID}@{BGE_REVISION[:10]} on {self.device}...")
        self.bge_tok = AutoTokenizer.from_pretrained(
            BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False
        )
        self.bge_enc = AutoModel.from_pretrained(
            BGE_MODEL_ID, revision=BGE_REVISION, trust_remote_code=False, use_safetensors=True
        ).to(self.device)
        self.bge_enc.eval()

        if self.load_llm and self.device == "cuda":
            from peft import PeftModel
            from transformers import AutoModelForCausalLM

            print(f"[ml-sidecar] Loading {QWEN_MODEL_ID}@{QWEN_REVISION[:10]} in BF16...")
            self.qwen_tok = AutoTokenizer.from_pretrained(
                QWEN_MODEL_ID, revision=QWEN_REVISION, trust_remote_code=False
            )
            if self.qwen_tok.pad_token_id is None:
                self.qwen_tok.pad_token_id = self.qwen_tok.eos_token_id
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
            base.eval()
            self.qwen_base = base

            if (B4_CKPT_DIR / "adapter_model.safetensors").is_file() and (
                B4_CKPT_DIR / "opaque_id_map.json"
            ).is_file():
                actual_sha = hashlib.sha256(
                    (B4_CKPT_DIR / "adapter_model.safetensors").read_bytes()
                ).hexdigest()
                if B4_MANIFEST_PATH.is_file():
                    mdata = json.loads(B4_MANIFEST_PATH.read_text(encoding="utf-8"))
                    expected_sha = mdata.get("seeds", {}).get("42", {}).get(
                        "adapter_safetensors_sha256"
                    )
                    if expected_sha and actual_sha != expected_sha:
                        raise RuntimeError(
                            f"B4 adapter checksum mismatch: expected {expected_sha}, got {actual_sha}"
                        )
                omap = json.loads((B4_CKPT_DIR / "opaque_id_map.json").read_text(encoding="utf-8"))
                self.b4_opaque_to_sv = dict(omap.get("opaque_to_sv", {}))
                self.b4_opaque_to_lin = {
                    k: (str(v[0]), str(v[1])) for k, v in omap.get("opaque_to_lineage", {}).items()
                }
                self.b4_adapter_sha = actual_sha
                self.peft_model = PeftModel.from_pretrained(
                    base, str(B4_CKPT_DIR), adapter_name="b4_dsi"
                )
                self.peft_model.eval()
                print(
                    f"[ml-sidecar] Loaded B4 dsi_lineage_indexed adapter (sha={actual_sha[:12]}...)"
                )

            # Preload default B6 adapter cleanly onto shared base weights
            default_dir = ALLOWLISTED_GPU_ADAPTERS[DEFAULT_GPU_STAIR_KEY]
            if (default_dir / "adapter_model.safetensors").is_file():
                self._ensure_gpu_adapter(DEFAULT_GPU_STAIR_KEY, expected_sha=None)

        self.ready = True
        print("[ml-sidecar] READY.")

    def _ensure_gpu_adapter(
        self, checkpoint_key: str, expected_sha: str | None
    ) -> tuple[str, str]:
        """Lazily load & checksum-verify an allowlisted LoRA adapter; switch active adapter."""
        from peft import PeftModel

        if checkpoint_key not in ALLOWLISTED_GPU_ADAPTERS:
            raise RuntimeError(f"CHECKPOINT_INCOMPATIBLE: '{checkpoint_key}' not allowlisted.")
        ckpt_dir = ALLOWLISTED_GPU_ADAPTERS[checkpoint_key]
        weights_file = ckpt_dir / "adapter_model.safetensors"
        if not weights_file.is_file():
            raise RuntimeError(f"CHECKPOINT_MISSING: '{checkpoint_key}' weights unavailable.")
        actual_sha = self.loaded_gpu_adapters.get(checkpoint_key)
        if actual_sha is None:
            actual_sha = hashlib.sha256(weights_file.read_bytes()).hexdigest()
            if expected_sha and actual_sha != expected_sha:
                raise RuntimeError(
                    f"CHECKPOINT_INCOMPATIBLE: SHA mismatch for '{checkpoint_key}'."
                )
            if self.peft_model is None:
                self.peft_model = PeftModel.from_pretrained(
                    self.qwen_base, str(ckpt_dir), adapter_name=checkpoint_key
                )
            else:
                self.peft_model.load_adapter(str(ckpt_dir), adapter_name=checkpoint_key)
            self.peft_model.eval()
            self.loaded_gpu_adapters[checkpoint_key] = actual_sha
            print(
                f"[ml-sidecar] Loaded GPU adapter '{checkpoint_key}' (sha={actual_sha[:12]}...)"
            )
        elif expected_sha and actual_sha != expected_sha:
            raise RuntimeError(
                f"CHECKPOINT_INCOMPATIBLE: SHA mismatch for '{checkpoint_key}'."
            )
        self.peft_model.set_adapter(checkpoint_key)
        return checkpoint_key, actual_sha

    def health_payload(self) -> dict[str, Any]:
        if self.cpu_fixture_only:
            def_key = (
                DEFAULT_CPU_STAIR_KEY
                if DEFAULT_CPU_STAIR_KEY in self.cpu_models
                else next(iter(self.cpu_models.keys()), None)
            )
            def_sha = self.cpu_models[def_key][3] if def_key else None
            return {
                "status": "ready" if self.ready else "loading",
                "device": "cpu",
                "cpu_fixture_only": True,
                "available_checkpoints": {k: v[3] for k, v in self.cpu_models.items()},
                "modes": {
                    "dense": {"available": False},
                    "hybrid": {"available": False},
                    "dsi": {"available": False},
                    "zero_shot_structural": {"available": False},
                    "trained_stair": {
                        "available": bool(self.cpu_models),
                        "model_id": "stratum_tiny_char_causal_lm_v1",
                        "model_revision": "local_first_party_v1",
                        "adapter_sha256": def_sha,
                        "target_format_version": FORMAT_VERSION,
                        "variant": def_key,
                    },
                },
                "cached_faiss_snapshots": 0,
                "cached_tries": len(self.trie_cache),
            }

        llm_ok = self.qwen_base is not None
        def_b6_sha = self.loaded_gpu_adapters.get(DEFAULT_GPU_STAIR_KEY)
        return {
            "status": "ready" if self.ready else "loading",
            "device": self.device,
            "cpu_fixture_only": False,
            "available_checkpoints": dict(self.loaded_gpu_adapters),
            "allowlisted_gpu_adapters": sorted(
                k for k, p in ALLOWLISTED_GPU_ADAPTERS.items()
                if (p / "adapter_model.safetensors").is_file()
            ),
            "modes": {
                "dense": {
                    "available": self.bge_enc is not None,
                    "model_id": BGE_MODEL_ID,
                    "model_revision": BGE_REVISION,
                },
                "hybrid": {
                    "available": self.bge_enc is not None,
                    "model_id": BGE_MODEL_ID,
                    "model_revision": BGE_REVISION,
                },
                "zero_shot_structural": {
                    "available": llm_ok,
                    "model_id": QWEN_MODEL_ID if llm_ok else None,
                    "model_revision": QWEN_REVISION if llm_ok else None,
                },
                "dsi": {
                    "available": self.b4_opaque_to_sv != {} and self.peft_model is not None,
                    "model_id": QWEN_MODEL_ID if self.b4_adapter_sha else None,
                    "model_revision": QWEN_REVISION if self.b4_adapter_sha else None,
                    "adapter_sha256": self.b4_adapter_sha,
                    "variant": "dsi_lineage_indexed_seed42" if self.b4_adapter_sha else None,
                },
                "trained_stair": {
                    "available": bool(self.loaded_gpu_adapters) and self.peft_model is not None,
                    "model_id": QWEN_MODEL_ID if self.loaded_gpu_adapters else None,
                    "model_revision": QWEN_REVISION if self.loaded_gpu_adapters else None,
                    "adapter_sha256": def_b6_sha,
                    "target_format_version": FORMAT_VERSION,
                    "variant": DEFAULT_GPU_STAIR_KEY if def_b6_sha else None,
                },
            },
            "cached_faiss_snapshots": len(self.faiss_cache),
            "cached_tries": len(self.trie_cache),
        }

    def _embed(self, texts: list[str], batch_size: int = 64) -> Any:
        import numpy as np
        import torch

        vecs: list[Any] = []
        with torch.no_grad():
            for i in range(0, len(texts), batch_size):
                inp = self.bge_tok(
                    texts[i : i + batch_size],
                    padding=True,
                    truncation=True,
                    max_length=256,
                    return_tensors="pt",
                ).to(self.device)
                emb = self.bge_enc(**inp).last_hidden_state[:, 0]
                emb = torch.nn.functional.normalize(emb, p=2, dim=1)
                vecs.append(emb.detach().cpu().numpy().astype("float32"))
        return np.vstack(vecs) if vecs else np.zeros((0, 384), dtype="float32")

    def _get_faiss(
        self, repo_id: str, commit_sha: str, docs: list[CandidateDocument]
    ) -> tuple[Any, list[CandidateDocument]]:
        import faiss

        cand_hash = canonical_sha256([(d.symbol_version_id, d.body_hash) for d in docs])
        cache_key = (repo_id, commit_sha, cand_hash)
        if cache_key in self.faiss_cache:
            return self.faiss_cache[cache_key]
        emb = self._embed([d.embedding_text() for d in docs])
        fi = faiss.IndexFlatIP(384)
        fi.add(emb)
        if len(self.faiss_cache) >= 16:
            self.faiss_cache.pop(next(iter(self.faiss_cache)))
        self.faiss_cache[cache_key] = (fi, docs)
        return fi, docs

    def _retrieve_cpu_fixture(
        self,
        *,
        repo_id: str,
        repo_slug: str,
        commit_sha: str,
        gid: uuid.UUID,
        query: str,
        docs: list[CandidateDocument],
        top_k: int,
        checkpoint_key: str | None,
        expected_sha: str | None,
        t0: float,
    ) -> dict[str, Any]:
        import torch

        ck_key = checkpoint_key or (
            DEFAULT_CPU_STAIR_KEY
            if DEFAULT_CPU_STAIR_KEY in self.cpu_models
            else next(iter(self.cpu_models.keys()))
        )
        if ck_key not in self.cpu_models:
            raise RuntimeError(f"CHECKPOINT_INCOMPATIBLE: CPU fixture '{ck_key}' not loaded.")
        model, tok, manifest, actual_sha = self.cpu_models[ck_key]
        if expected_sha and actual_sha != expected_sha:
            raise RuntimeError(f"CHECKPOINT_INCOMPATIBLE: SHA mismatch for '{ck_key}'.")

        hints = compute_module_hints(docs)
        prompt = format_query_prompt(repo_slug, query, hints)
        trie = self.trie_cache.get_or_build(
            repository_id=uuid.UUID(repo_id),
            commit_sha=commit_sha,
            index_generation_id=gid,
            addresses=[d.qualified_address for d in docs],
            tokenizer=tok,
            prompt_context_suffix=PREFIX_PROMPT_DELIMITER,
            format_version=FORMAT_VERSION,
        )
        prompt_ids = tok.encode(prompt, add_special_tokens=False)[-192:]

        def _logits_fn(p_ids: Any, g_ids: Any) -> list[float]:
            seq = list(p_ids) + list(g_ids)
            inp_t = torch.tensor([seq], dtype=torch.long)
            with torch.no_grad():
                logits, _ = model(inp_t)
            return [float(x) for x in logits[0, -1, :].tolist()]

        bw = min(max(top_k, 5), 5)
        res = constrained_beam_search(
            prompt_ids=prompt_ids,
            trie=trie,
            logits_fn=_logits_fn,
            beam_width=bw,
            top_k=top_k,
            max_new_tokens=96,
            timeout_seconds=12.0,
        )
        raw_cands = [
            RawCandidate(
                symbol_version_id_or_address=c.address,
                score=c.length_norm_logprob,
                score_type="length_norm_logprob",
                route="stair_constrained_trie",
            )
            for c in res.candidates
        ]
        return {
            "candidates": [
                {
                    "symbol_version_id_or_address": c.symbol_version_id_or_address,
                    "score": c.score,
                    "score_type": c.score_type,
                    "route": c.route,
                    "is_opaque_id": False,
                }
                for c in raw_cands
            ],
            "model_id": "stratum_tiny_char_causal_lm_v1",
            "model_revision": "local_first_party_v1",
            "trace": {
                "served_by": "local_cpu_fixture_sidecar",
                "device": "cpu",
                "cpu_fixture_only": True,
                "variant": ck_key,
                "checkpoint_key": ck_key,
                "adapter_sha256": actual_sha,
                "target_format_version": FORMAT_VERSION,
                "trie_sha256": trie.trie_sha256,
                "trie_address_count": trie.address_count,
                "beam_width": bw,
                "anchor_commit_sha": manifest.get("anchor_commit_sha"),
                "abstained": res.abstained,
                "abstention_reason": res.abstention_reason,
            },
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }

    def retrieve(self, req: dict[str, Any]) -> dict[str, Any]:
        import torch

        mode = str(req.get("mode", ""))
        query = str(req.get("query", "")).strip()
        repo_id = str(req.get("repository_id", ""))
        repo_slug = str(req.get("repository_slug") or repo_id)
        commit_sha = str(req.get("commit_sha", ""))
        top_k = max(1, min(int(req.get("top_k", 10)), 50))
        req_ckpt_key = req.get("checkpoint_key")
        req_expected_sha = req.get("expected_adapter_sha256")
        raw_docs = req.get("candidates", [])
        if not isinstance(raw_docs, list) or not query or mode not in (
            "dense",
            "hybrid",
            "dsi",
            "zero_shot_structural",
            "trained_stair",
        ):
            raise ValueError("Invalid retrieval request payload.")

        gid = uuid.uuid5(uuid.NAMESPACE_OID, f"{repo_id}:{commit_sha}")
        docs = [
            CandidateDocument(
                repository_id=uuid.UUID(repo_id),
                commit_sha=commit_sha,
                index_generation_id=gid,
                symbol_version_id=str(c["symbol_version_id"]),
                lineage_id=str(c["lineage_id"]),
                qualified_address=str(c["qualified_address"]),
                symbol_name=str(c["symbol_name"]),
                symbol_kind=str(c["symbol_kind"]),
                file_path=str(c["file_path"]),
                start_line=int(c.get("start_line", 1)),
                end_line=int(c.get("end_line", 1)),
                start_byte=int(c.get("start_byte", 0)),
                end_byte=int(c.get("end_byte", 0)),
                blob_sha256=str(c.get("blob_sha256", "")),
                body_hash=str(c.get("body_hash", "")),
                signature_text=str(c.get("signature_text", "")),
                docstring_or_snippet=str(c.get("docstring_or_snippet", ""))[:1000],
                is_active=True,
            )
            for c in raw_docs
        ]
        docs.sort(key=lambda d: d.qualified_address)

        t0 = time.perf_counter()
        raw_cands: list[RawCandidate] = []
        trace: dict[str, Any] = {"served_by": "local_ml_sidecar", "device": self.device}
        model_id: str | None = None
        model_rev: str | None = None

        with self.lock:
            if not docs:
                return {
                    "candidates": [],
                    "model_id": None,
                    "model_revision": None,
                    "trace": {**trace, "empty_snapshot": True},
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                }

            if self.cpu_fixture_only:
                if mode != "trained_stair":
                    raise RuntimeError(
                        f"Mode '{mode}' not available in --cpu-fixture-only sidecar."
                    )
                return self._retrieve_cpu_fixture(
                    repo_id=repo_id,
                    repo_slug=repo_slug,
                    commit_sha=commit_sha,
                    gid=gid,
                    query=query,
                    docs=docs,
                    top_k=top_k,
                    checkpoint_key=str(req_ckpt_key) if req_ckpt_key else None,
                    expected_sha=str(req_expected_sha) if req_expected_sha else None,
                    t0=t0,
                )

            if mode == "dense":
                fi, ordered = self._get_faiss(repo_id, commit_sha, docs)
                qv = self._embed([BGE_QUERY_PREFIX + query], batch_size=1)
                scs, idxs = fi.search(qv, min(top_k * 2, len(ordered)))
                raw_cands = [
                    RawCandidate(
                        symbol_version_id_or_address=ordered[int(j)].symbol_version_id,
                        score=float(sc),
                        score_type="cosine_ip_uncalibrated",
                        route="dense_faiss",
                    )
                    for sc, j in zip(scs[0], idxs[0], strict=True)
                    if int(j) >= 0
                ]
                model_id, model_rev = BGE_MODEL_ID, BGE_REVISION
                trace["index_type"] = "faiss.IndexFlatIP"

            elif mode == "hybrid":
                bm = BM25Index(
                    repository_id=uuid.UUID(repo_id),
                    commit_sha=commit_sha,
                    index_generation_id=gid,
                    documents=docs,
                )
                rb, bm_trace = bm.search(query, top_k=top_k * 2)
                fi, ordered = self._get_faiss(repo_id, commit_sha, docs)
                qv = self._embed([BGE_QUERY_PREFIX + query], batch_size=1)
                scs, idxs = fi.search(qv, min(top_k * 2, len(ordered)))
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
                raw_cands = rrf_fuse_candidates(
                    rb, rd, rrf_k0=60, w_bm25=1.0, w_dense=1.0, top_k=top_k * 2
                )
                model_id, model_rev = BGE_MODEL_ID, BGE_REVISION
                trace["fusion"] = "rrf_k0_60"
                trace["bm25_hits"] = len(rb)
                trace["dense_hits"] = len(rd)
                trace["bm25_trace"] = bm_trace

            elif mode == "zero_shot_structural":
                if self.qwen_base is None:
                    raise RuntimeError("LLM runtime unavailable on sidecar.")
                cap = 120
                outline = "\n".join(d.qualified_address for d in docs[:cap])
                prompt = (
                    "You are a code symbol retriever. Given the repository symbol list and a "
                    "query, output up to 5 exact matching symbol addresses, one per line, "
                    "nothing else.\n\n"
                    f"SYMBOLS ({min(cap, len(docs))}/{len(docs)}):\n{outline}\n\n"
                    f"QUERY: {query}\nMATCHES:\n"
                )
                inp = self.qwen_tok(
                    prompt, return_tensors="pt", truncation=True, max_length=2048
                ).to("cuda")
                if self.peft_model is not None and hasattr(self.peft_model, "disable_adapter"):
                    with self.peft_model.disable_adapter(), torch.no_grad():
                        out = self.peft_model.generate(
                            **inp,
                            max_new_tokens=96,
                            do_sample=False,
                            pad_token_id=self.qwen_tok.eos_token_id,
                        )
                else:
                    with torch.no_grad():
                        out = self.qwen_base.generate(
                            **inp,
                            max_new_tokens=96,
                            do_sample=False,
                            pad_token_id=self.qwen_tok.eos_token_id,
                        )
                txt = self.qwen_tok.decode(
                    out[0][inp["input_ids"].shape[1] :], skip_special_tokens=True
                )
                lines = [
                    ln.strip().lstrip("-*0123456789. ")
                    for ln in txt.splitlines()
                    if ln.strip()
                ][:5]
                raw_cands = [
                    RawCandidate(
                        symbol_version_id_or_address=ln,
                        score=round(1.0 / (i + 1), 6),
                        score_type="zero_shot_rank_inverse",
                        route="zero_shot_structural",
                    )
                    for i, ln in enumerate(lines)
                ]
                model_id, model_rev = QWEN_MODEL_ID, QWEN_REVISION
                trace["max_ctx_symbols"] = cap
                trace["raw_generated_lines"] = lines

            elif mode == "trained_stair":
                if self.qwen_base is None:
                    raise RuntimeError("GPU LLM runtime unavailable on sidecar.")
                import torch.nn.functional as F

                target_key = str(req_ckpt_key) if req_ckpt_key else DEFAULT_GPU_STAIR_KEY
                loaded_key, loaded_sha = self._ensure_gpu_adapter(
                    target_key,
                    expected_sha=str(req_expected_sha) if req_expected_sha else None,
                )
                hints = compute_module_hints(docs)
                prompt = format_query_prompt(repo_slug, query, hints)
                eos_id = int(self.qwen_tok.eos_token_id)
                pad_id = int(self.qwen_tok.pad_token_id)
                trie = self.trie_cache.get_or_build(
                    repository_id=uuid.UUID(repo_id),
                    commit_sha=commit_sha,
                    index_generation_id=gid,
                    addresses=[d.qualified_address for d in docs],
                    tokenizer=self.qwen_tok,
                    prompt_context_suffix=PREFIX_PROMPT_DELIMITER,
                    format_version=FORMAT_VERSION,
                )
                inp = self.qwen_tok(
                    prompt,
                    return_tensors="pt",
                    add_special_tokens=False,
                    truncation=True,
                    max_length=256,
                ).to("cuda")
                prompt_ids = inp["input_ids"][0].tolist()
                p_len = len(prompt_ids)

                with torch.no_grad():
                    r_out = self.peft_model.generate(
                        **inp,
                        max_new_tokens=64,
                        do_sample=False,
                        pad_token_id=pad_id,
                        eos_token_id=eos_id,
                    )
                raw_diag_addr = parse_generated_address(
                    self.qwen_tok.decode(r_out[0][p_len:], skip_special_tokens=True)
                )

                bw = min(max(top_k, 5), 5)

                def _prefix_fn(_batch_id: int, sent: Any) -> list[int]:
                    allowed = trie.allowed_next_tokens(sent[p_len:].tolist())
                    return list(allowed) if allowed else [eos_id]

                c_seqs: list[list[int]] = []
                if not trie.is_empty:
                    with torch.no_grad():
                        c_out = self.peft_model.generate(
                            **inp,
                            max_new_tokens=64,
                            num_beams=bw,
                            num_return_sequences=bw,
                            do_sample=False,
                            prefix_allowed_tokens_fn=_prefix_fn,
                            pad_token_id=pad_id,
                            eos_token_id=eos_id,
                            early_stopping=True,
                        )
                    for row_t in c_out:
                        gt = row_t[p_len:].tolist()
                        if eos_id in gt:
                            gt = gt[: gt.index(eos_id) + 1]
                        c_seqs.append(gt)

                scored_map: dict[str, tuple[float, float]] = {}
                if c_seqs:
                    full_seqs = [prompt_ids + g for g in c_seqs]
                    max_l = max(len(s) for s in full_seqs)
                    inp_s = torch.full(
                        (len(full_seqs), max_l), pad_id, dtype=torch.long, device="cuda"
                    )
                    att_s = torch.zeros((len(full_seqs), max_l), dtype=torch.long, device="cuda")
                    for r_i, s in enumerate(full_seqs):
                        inp_s[r_i, : len(s)] = torch.tensor(s, dtype=torch.long, device="cuda")
                        att_s[r_i, : len(s)] = 1
                    with torch.no_grad():
                        logits = self.peft_model(input_ids=inp_s, attention_mask=att_s).logits.float()
                    for r_i, g in enumerate(c_seqs):
                        addr = trie.resolve_token_sequence(g)
                        if addr is None or not g:
                            continue
                        sl = logits[r_i, p_len - 1 : p_len - 1 + len(g), :]
                        lp = F.log_softmax(sl, dim=-1)
                        tok_t = torch.tensor(g, dtype=torch.long, device="cuda").unsqueeze(1)
                        raw_sum = float(lp.gather(1, tok_t).squeeze(1).sum().item())
                        lnorm = raw_sum / max(1, len(g))
                        prev = scored_map.get(addr)
                        if prev is None or (lnorm, raw_sum) > prev:
                            scored_map[addr] = (round(lnorm, 6), round(raw_sum, 6))

                ranked = sorted(
                    scored_map.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0])
                )[:top_k]
                raw_cands = [
                    RawCandidate(
                        symbol_version_id_or_address=addr,
                        score=lnorm,
                        score_type="length_norm_logprob",
                        route="stair_constrained_trie",
                    )
                    for addr, (lnorm, _raw_sum) in ranked
                ]
                model_id, model_rev = QWEN_MODEL_ID, QWEN_REVISION
                trace["variant"] = loaded_key
                trace["checkpoint_key"] = loaded_key
                trace["adapter_sha256"] = loaded_sha
                trace["target_format_version"] = FORMAT_VERSION
                trace["trie_sha256"] = trie.trie_sha256
                trace["trie_address_count"] = trie.address_count
                trace["beam_width"] = bw
                trace["raw_unconstrained_addr"] = raw_diag_addr
                trace["raw_logprob_sums"] = {a: rs for a, (_ln, rs) in ranked}

            else:  # dsi
                if not self.b4_adapter_sha or self.peft_model is None:
                    raise RuntimeError("B4 DSI adapter unavailable on sidecar.")
                self.peft_model.set_adapter("b4_dsi")
                prompt = f"QUERY: {query}\nDOC_ID:"
                inp = self.qwen_tok(
                    prompt, return_tensors="pt", truncation=True, max_length=256
                ).to("cuda")
                with torch.no_grad():
                    out = self.peft_model.generate(
                        **inp,
                        max_new_tokens=16,
                        do_sample=False,
                        pad_token_id=self.qwen_tok.eos_token_id,
                    )
                txt = self.qwen_tok.decode(
                    out[0][inp["input_ids"].shape[1] :], skip_special_tokens=True
                ).strip()
                pred_tok = txt.split()[0] if txt else ""
                trace["raw_opaque_id"] = pred_tok
                trace["variant"] = "dsi_lineage_indexed_seed42"
                by_lin = {d.lineage_id: d.symbol_version_id for d in docs}
                if pred_tok in self.b4_opaque_to_lin:
                    pr_repo, pr_lin = self.b4_opaque_to_lin[pred_tok]
                    cand_sv = (
                        by_lin[pr_lin]
                        if (pr_repo == repo_id and pr_lin in by_lin)
                        else self.b4_opaque_to_sv.get(pred_tok, pred_tok)
                    )
                    raw_cands = [
                        RawCandidate(
                            symbol_version_id_or_address=cand_sv,
                            score=1.0,
                            score_type="dsi_greedy_opaque_id",
                            route="dsi_lineage_indexed",
                            is_opaque_id=True,
                        )
                    ]
                elif pred_tok:
                    raw_cands = [
                        RawCandidate(
                            symbol_version_id_or_address=pred_tok,
                            score=1.0,
                            score_type="dsi_greedy_opaque_id",
                            route="dsi_lineage_indexed",
                            is_opaque_id=True,
                        )
                    ]
                model_id, model_rev = QWEN_MODEL_ID, QWEN_REVISION
                trace["adapter_sha256"] = self.b4_adapter_sha

        return {
            "candidates": [
                {
                    "symbol_version_id_or_address": c.symbol_version_id_or_address,
                    "score": c.score,
                    "score_type": c.score_type,
                    "route": c.route,
                    "is_opaque_id": c.is_opaque_id,
                }
                for c in raw_cands
            ],
            "model_id": model_id,
            "model_revision": model_rev,
            "trace": trace,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }


def _make_handler(state: _MLRuntimeState, expected_token: str) -> type[BaseHTTPRequestHandler]:
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _check_auth(self) -> bool:
            if not expected_token:
                return False
            auth = self.headers.get("Authorization", "")
            prefix = "Bearer "
            if not auth.startswith(prefix):
                return False
            return hmac.compare_digest(
                auth[len(prefix) :].encode("utf-8"), expected_token.encode("utf-8")
            )

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path != "/health":
                self._send_json(404, {"error": "not_found"})
                return
            if not self._check_auth():
                self._send_json(401, {"error": "unauthorized"})
                return
            self._send_json(200 if state.ready else 503, state.health_payload())

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/retrieve":
                self._send_json(404, {"error": "not_found"})
                return
            if not self._check_auth():
                self._send_json(401, {"error": "unauthorized"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "invalid_content_length"})
                return
            if length <= 0 or length > _MAX_REQUEST_BYTES:
                self._send_json(413, {"error": "payload_size_rejected"})
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                result = state.retrieve(payload)
                self._send_json(200, result)
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except RuntimeError as exc:
                self._send_json(503, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": type(exc).__name__})

    return _Handler


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--cpu-fixture-only", action="store_true")
    args = ap.parse_args()

    token = os.environ.get("STRATUM_ML_SIDECAR_TOKEN", "").strip()
    if len(token) < 16:
        print("ERROR: STRATUM_ML_SIDECAR_TOKEN (>= 16 chars) must be set.", file=sys.stderr)
        return 1

    state = _MLRuntimeState(load_llm=not args.no_llm, cpu_fixture_only=args.cpu_fixture_only)
    state.initialize()
    srv = ThreadingHTTPServer((args.host, args.port), _make_handler(state, token))
    print(f"[ml-sidecar] Listening on http://{args.host}:{args.port} (auth required)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
