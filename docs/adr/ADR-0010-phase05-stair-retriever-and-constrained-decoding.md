# ADR-0010: Phase 05 STAIR-Style Structure-Conditioned Retriever (`B6`), Prefix Trie & CPU Demo

- **Status:** Accepted (Phase 05 implementation; Phase 04 closed `PASS` with signed `v3` human review on `2026-12-26`)
- **Date:** 2026-12-26
- **Related:** [ADR-0001](ADR-0001-model-selection-and-hardware-strategy.md); [ADR-0003](ADR-0003-retrieval-dynamic-memory-and-consolidation.md); [ADR-0009](ADR-0009-phase04-dataset-baselines-and-ml-runtime.md); [experiments/protocols/stratum_eval_v1_addendum_p05.yaml](../../experiments/protocols/stratum_eval_v1_addendum_p05.yaml)

## Context

Phase 04 closed with `stratum_py_real_v3` verified as the common engineering diagnostic benchmark (`93` preserved DB rows across `v1`/`v2`/`v3`, `13` preserved LoRA checkpoints). Phase 05 implements **B6 (`trained_stair`)**: a genuinely trained, structure-conditioned generative retriever emitting canonical version-scoped structural symbol addresses with exact tokenizer-aligned prefix-trie constrained beam top-k decoding and mandatory post-validation. Dynamic memory (`Phase 06`), adaptive routing/replay consolidation (`Phase 07`), and `B7`/`B8`/`P1` are strictly out of scope.

## Decisions

1. **Research Base Model (`B6` — Matched to `B4`/`B5`):**
   - Pinned **`Qwen/Qwen2.5-Coder-1.5B-Instruct`** @ revision **`2e1fd397ee46e1388853d2af2c993145b0f1098a`** (`Apache-2.0`, `safetensors`, `trust_remote_code=False`).
   - BF16 LoRA (`r=16`, `lora_alpha=32`, `target_modules=["q_proj","k_proj","v_proj","o_proj"]`, `dropout=0.05`), native PyTorch SDPA with `use_kernels=False` + `reset_kernels()` (verified Windows Blackwell `sm_120` workaround), `batch_size=4`.
   - Seeds `[13, 42, 1337]` per frozen `stratum_eval_v1.yaml`.

2. **Target Representation (STAIR-Style Adaptation, Not Opaque DSI IDs):**
   - Canonical target: **STRATUM's authoritative `qualified_address`** (e.g., `src/pluggy/_manager.py::PluginManager.register`), including existing occurrence/overload disambiguators (`#def-1`, `#overload-2`, …).
   - Resolved strictly within `(repository_id, exact commit_sha, index_generation_id)` to the active `symbol_version_id` and SHA-256 verified source evidence.
   - Delimited explicitly in prompt context (`ADDRESS: <qualified_address><eos>`); prompt tokens and pad tokens are masked (`-100`) so cross-entropy loss supervises **only target address tokens + EOS**.
   - **No** bare opaque `DOC_XXXXX` IDs (`B4`) and **no** label-aware candidate lookup or dynamic memory (`Phase 06`).

3. **Structure-Conditioned Supervised Tasks (Pre-Cutoff `train` Commits ONLY):**
   - **Task 1 — Source-to-Address Indexing:** `CODE:\nFILE: <rel_path>\nHIERARCHY: <parent_chain>\nKIND: <kind>\n<source_excerpt>\nADDRESS:` → ` <qualified_address><eos>` for all `1,374` active symbols in pre-cutoff seen-repo `train` commits (identical set to `B4 dsi_lineage_indexed`).
   - **Task 2 — Query-to-Address Retrieval:** `REPO: <repo_slug>\nHIERARCHY_HINTS: <bounded_top_module_dirs>\nQUERY: <query_text>\nADDRESS:` → ` <qualified_address><eos>` for all `135` clean `v3` `train` queries (note: `REPO` + top-level module directory list is **label-free** structural context, never gold-selected!).
   - Strictly excludes `val`, `test`, `test_unseen_repo` (`allow_parametric_training: false`), and post-cutoff commits. Adversarial tests assert rejection of forbidden rows.

4. **Version-Scoped Prefix Trie & Constrained Beam Top-k Decoding:**
   - Exact tokenizer token sequences computed **inside the actual generation prompt suffix context** (`"ADDRESS:"` boundary verified!).
   - Handles overlapping prefixes (terminal + outgoing continuation allowed simultaneously), EOS strictly at complete terminals, empty namespace → abstention, invalid prefix → empty continuation.
   - Cache key: `(repository_id, commit_sha, index_generation_id, tokenizer_sha256, format_version)`.
   - Real model logits drive bounded beam search (`num_beams=5`, `top_k=5`, `max_new_tokens=64`). Reports **both raw unmasked log-prob sum AND length-normalized beam score** distinctly.
   - Independent **raw/unconstrained** decoding runs with the exact same checkpoint/prompt to measure real raw invalid-ID rates by category vs. `0` published violations after trie + `validate_candidates(...)`.

5. **Tiny CPU Fixture-Only Checkpoint (Zero External Download):**
   - Original `Apache-2.0` tiny character-level causal Transformer (`~150K–300K` params, PyTorch, `safetensors` weights + tokenizer JSON saved under `artifacts/checkpoints/cpu_fixture_demo/`), trained strictly on `stratum-fixture-py` (`C0`–`C4`) indexing + fixture queries.
   - Proves real weight-driven constrained trie decoding & reload on CPU without network access and without mixing into research metrics. Includes untrained-model comparison to prove learned weights contribute.

6. **Forward Migration `0005_phase05_model_checkpoints`:**
   - Adds `model_checkpoints` registry table (content-addressed metadata, hashes, compatibility pin, license/consent, status, training provenance). Never rewrites migrations `0001`–`0004` or touches the `93` existing `evaluation_runs` rows.
   - Live `trained_stair` (`B6`) mode served via the existing authenticated loopback ML sidecar (`scripts/serve_ml_sidecar.py`); default lightweight Docker `api` continues to return honest `503 MODE_RUNTIME_UNAVAILABLE` with zero fallback.

## Consequences

- **Positive:** Real supervised structure-conditioned generative retrieval with exact trie constraints, raw-vs-constrained diagnostics, fair `v3` comparison against `B1`–`B5`, genuine CPU demo, and durable checkpoint registry.
- **Limitations:** `v3` remains a diagnostic repeated-public-repo benchmark (`copied_docstring_wrapped` + `lexical_structural`); final scientific claims await the separately frozen hard semantic & version-absence benchmark in Phase 09. Staged as STAIR-style adaptation (`arXiv:2609.03874` artifacts unavailable).
