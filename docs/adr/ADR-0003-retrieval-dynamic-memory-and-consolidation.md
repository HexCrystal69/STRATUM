# ADR-0003: Retrieval Architecture, Dynamic Memory & Consolidation

- **Status:** Proposed
- **Date:** 2026-12-24
- **Related:** `README.md` §§3.2–3.3, 8; [docs/algorithms.md](../algorithms.md) §§4–8

## Context

Pure parametric generative retrieval (STAIR, DSI) requires retraining on every commit, whereas pure in-context approaches (ICICLE) grow prompt size linearly with delta volume, and specialized memory heads (PAMT) add custom architecture complexity beyond standard `transformers`/`peft` tooling.

## Decision

1. **Dual-Path `STRATUM` (`P1`) Architecture:**
   - **Parametric Path:** Fine-tuned STAIR-style `Qwen2.5-Coder-1.5B-Instruct` LoRA adapter generating `qualified_address` tokens under a **snapshot-scoped prefix trie** (constrained beam search). Independently runnable as mode `trained_stair` (`B6`).
   - **Dynamic Memory Path:** External, PostgreSQL-backed, **version-scoped** (`valid_from_generation_seq`, `valid_to_generation_seq`, `model_namespace_id`) delta store holding added/modified/moved/renamed symbols since the checkpoint's cutoff SHA. Uses transparent `versioned_bm25_structural` scoring disclosed in every trace.
2. **Score Fusion & Abstention:** Never sum raw LM log-probs with raw BM25 scores. Combine candidate lists via **Reciprocal Rank Fusion (RRF, $k_0 = 60$)** with weights tuned strictly on `val`. Calibrate abstention thresholds on `val` only; abstain explicitly on empty namespaces, zero valid candidates, or score `< tau_abstain`.
3. **Selective Consolidation:** Periodic, budgeted **LoRA + stratified replay** updates (`replay_ratio` default `1:1`–`2:1` from permitted pre-cutoff `train` pool; deleted symbols excluded). Candidate checkpoints pass **validation-only** gates before explicit, audited promotion; previous active checkpoints remain retained for atomic rollback.
4. **No Silent Fallback & Mandatory Post-Validation:** Every candidate from any mode (B1–B8, P1) passes `validate_candidate` (repo scope, auth, exact `commit_sha`, active membership in pinned `index_generation_id`, artifact slice `body_hash`). Missing model returns `503 MODEL_UNAVAILABLE`.
5. **Private Namespace Isolation:** Dynamic memory and LoRA adapters trained on private repos are strictly isolated by `model_namespace_id`; never share private adapters across repositories.

## Consequences

- **Positive:** Immediate consistency on new commits without retraining every commit; transparent hybrid attribution; compatible with standard `transformers`+`peft`+`safetensors`; deterministic rollback.
- **Negative:** Dynamic memory relies on lexical/structural matching (not a learned product-key memory head); P1 latency is higher than pure BM25/FAISS due to autoregressive beam decoding.
