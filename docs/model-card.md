# STRATUM Model Card — Phase 05 (`B6` STAIR-Style Retriever & CPU Fixture Demo)

> **Status:** Phase 05 implemented and evaluated on `stratum_py_real_v3` (repeated public-repository diagnostic benchmark). **Not a final scientific benchmark claim.** Separate hard semantic and version-absence evaluation is scheduled under the staged benchmark plan before Phase 09 claims.

## 1. Research Candidate: `b6_stair_v3` (`trained_stair`)

- **Method:** STAIR-style structure-conditioned generative retrieval (adaptation; original STAIR / SearchTome artifacts unavailable per [ADR-0005](adr/ADR-0005-dataset-evaluation-and-licensing.md)).
- **Base Model:** `Qwen/Qwen2.5-Coder-1.5B-Instruct` @ revision `2e1fd397ee46e1388853d2af2c993145b0f1098a` (`Apache-2.0`, `safetensors`, `trust_remote_code=False`).
- **Adapter Architecture:** BF16 LoRA (`r=16`, `alpha=32`, `dropout=0.05`, `q_proj/k_proj/v_proj/o_proj`), native PyTorch SDPA (`use_kernels=False` + `reset_kernels()` on Windows RTX 5070 Ti `sm_120`).
- **Target Format (`stratum_addr_v1`):** Authoritative STRATUM `qualified_address` strings including disambiguation suffixes (`#def-N`, `#overload-N`), conditioned on `\nADDRESS:` delimiter with prompt tokens masked (`-100`).
- **Frozen Protocol:** [stratum_eval_v1_addendum_p05.yaml](../experiments/protocols/stratum_eval_v1_addendum_p05.yaml) (`SHA-256: 4ecfccbec8eaed397c56a3c846a1d6c5ded90922a73e59873b410b92b82ced65`).
- **Dataset:** `stratum_py_real_v3` (`SHA-256: ae43e07ce815e62143085439ed6960ca094e7687ac979722539bc06af69dc666`), pre-cutoff seen-repo commits ONLY:
  - Task 1 (indexing): `1,374` active symbols (`source + path/hierarchy/kind -> qualified_address`).
  - Task 2 (query): `135 × 3 = 405` upsampled clean `train` queries (`repo + label-free module hints + query -> qualified_address`).
  - Zero `val`, `test`, `test_unseen_repo`, or post-cutoff data (`heldout_query_count_checked = 238`).
- **Tokenizer SHA-256:** `a07164fc5de42e61fcc73aa1fea5204789c2b526439912fdb022a8a7ad24c320`.

### Registered Checkpoints (`models/manifests/b6_stair_v3.json`)

| Seed | Status | `adapter_model.safetensors` SHA-256 | Train Time | Peak VRAM | Loss (ep1 → ep2) | Train-Anchor R@1 / R@5 | Val Cal Threshold (`ex-Row4`) |
| ---: | --- | --- | ---: | ---: | --- | --- | ---: |
| `13` | `verified` | `c8bdc1cbd7502a97b8b4878240f4add1eaa113057abeed639aa0c64d2764f696` | `136.9s` | `5,581.5 MB` | `0.2175 → 0.0596` | `0.900 / 0.950` | `-1.578480` |
| `42` | `active` | `5c85d21a6b0e2300746639b1b28db5a87d45d62aca4d589194c21edba12a217b` | `116.8s` | `5,580.5 MB` | `0.2226 → 0.0616` | `0.975 / 1.000` | `-1.337695` |
| `1337` | `verified` | `4171c05ae157200c8a82d69cfb0539c595e983146f589413c98018bca2770ace` | `115.1s` | `5,579.8 MB` | `0.2230 → 0.0587` | `0.875 / 0.950` | `-1.609984` |

### Measured 3-Seed Performance (`stratum_py_real_v3`, Diagnostic Benchmark)

| Variant | Split | R@1 (mean ± std) | R@5 (mean ± std) | MRR@10 (mean ± std) | Raw Invalid Rate | Violations | Coverage | No-Ans Recall |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Raw unconstrained (greedy) | `val` | `0.136 ± 0.033` | `0.136 ± 0.033` | `0.136 ± 0.033` | `0.761 ± 0.051` | `0` | `0.239` | `1.000` |
| Raw unconstrained (greedy) | `test` | `0.147 ± 0.019` | `0.147 ± 0.019` | `0.147 ± 0.019` | `0.752 ± 0.035` | `0` | `0.248` | `1.000` |
| Raw unconstrained (greedy) | `test_unseen_repo` | `0.000 ± 0.000` | `0.000 ± 0.000` | `0.000 ± 0.000` | `0.991 ± 0.013` | `0` | `0.009` | `1.000` |
| Constrained trie (`uncal`) | `val` | `0.437 ± 0.070` | `0.587 ± 0.018` | `0.497 ± 0.053` | **`0.000`** | **`0`** | `1.000` | `0.000` |
| Constrained trie (`uncal`) | `test` | **`0.375 ± 0.011`** | **`0.538 ± 0.011`** | **`0.442 ± 0.011`** | **`0.000`** | **`0`** | `1.000` | `0.000` |
| Constrained trie (`uncal`) | `test_unseen_repo` | **`0.344 ± 0.042`** | **`0.556 ± 0.069`** | **`0.425 ± 0.042`** | **`0.000`** | **`0`** | `1.000` | `0.000` |
| Constrained trie (`val-cal`) | `val` | `0.437 ± 0.070` | `0.582 ± 0.024` | `0.495 ± 0.057` | **`0.000`** | **`0`** | `0.889` | `0.467 ± 0.206` |
| Constrained trie (`val-cal`) | `test` | `0.369 ± 0.007` | `0.529 ± 0.011` | `0.435 ± 0.006` | **`0.000`** | **`0`** | `0.904` | `0.267 ± 0.125` |
| Constrained trie (`val-cal`) | `test_unseen_repo` | `0.333 ± 0.047` | `0.544 ± 0.083` | `0.414 ± 0.053` | **`0.000`** | **`0`** | `0.833` | `0.556 ± 0.283` |

*(Reference `v3` diagnostic baselines: `B4 dsi_lineage_indexed = 0.006 R@1`, `B1 bm25 = 0.937 R@1`, `B2 dense = 0.811 R@1`, `B3 hybrid = 0.901 R@1`.)*

### Known Limitations & Risks
1. **Diagnostic dataset composition:** `v3` consists of `293 copied_docstring_wrapped`, `54 lexical_structural`, and `26` out-of-domain negatives. It does not substantiate semantic generalization or historical symbol-deletion abstention.
2. **Parametric-only ceiling:** Although `B6` vastly outperforms opaque-ID `B4` (`0.375` vs `0.006` R@1) and generalizes structurally to an unseen repo (`0.344` R@1, `0.556` R@5), it trails non-parametric `B1`/`B2`/`B3` and struggles with abstention (`test` no-answer recall `0.267` with raw `length_norm_logprob`). This directly motivates Phase 06 (dynamic memory) and Phase 07 (adaptive routing & consolidation).
3. **Constrained trie is not authorization:** All live candidates still undergo mandatory server-side repository scope, snapshot, generation, active-state, and SHA-256 byte-span validation.
4. **Latency:** Unoptimized per-query beam-5 + raw diagnostic greedy decoding has `p50 ~ 680–820 ms` on RTX 5070 Ti.

## 2. Offline CPU Fixture Demo: `cpu_fixture_demo_v1`

- **Architecture:** `stratum_tiny_char_causal_lm_v1` (`317,664` parameters, original first-party PyTorch code, `Apache-2.0`, zero external downloads).
- **Dataset:** Strictly synthetic local fixture `stratum-fixture-py` (`C0`–`C4`); **excluded from all research tables**.
- **Weights SHA-256:** `01bc69aa3ed3f1eeed6c6f7b4b2126eb17393fd14207b47be933bbf1ebbdb991` (`safetensors`).
- **Tokenizer SHA-256:** `61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c`.
- **Untrained vs. Trained (constrained trie beam-5, `n=7`):** `R@1 = 0.000 / R@5 = 0.000` (untrained) → `R@1 = 1.000 / R@5 = 1.000` (trained; `final_loss = 0.0228`, `38.8s` CPU).
- **Fresh-process reload (`n=3`, incl. 1 unseen paraphrase):** `R@1 = 0.667 / R@5 = 1.000`.
