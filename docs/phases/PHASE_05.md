# Phase 05 Closure Report — Trained STAIR Retriever (`B6`), Constrained Decoding & Live Inference

- **Status:** **`PASS`** (Phase 05 engineering & diagnostic `B6` gate met; Phase 06 **NOT STARTED**)
- **Date:** 2026-12-26
- **Governing Contract:** [README.md](../../README.md) (LF SHA-256 verified unchanged)
- **ADR & Pre-Registered Protocol:** [ADR-0010](../adr/ADR-0010-phase05-stair-retriever-and-constrained-decoding.md); [stratum_eval_v1_addendum_p05.yaml](../../experiments/protocols/stratum_eval_v1_addendum_p05.yaml) (`SHA-256: 4ecfccbec8eaed397c56a3c846a1d6c5ded90922a73e59873b410b92b82ced65`)
- **Model Card:** [docs/model-card.md](../model-card.md)

## 1. Prior Gate Closure & Preservation

- **Phase 04 diagnostic gate closed `PASS`:** Human reviewer **Prayas Kar** (`2026-12-26`) signed the 20-row `v3` delta review (`data/manifests/phase04_human_review_delta_signed_v3.json`, `SHA-256: 9cf604f91be1705e2a2d0c67973e27ab7b482f7843d0be0ee0806489aa42c539`): `19` ACCEPT (Rows `1–3`, `5–16` incl. Row `10` alternate check, Rows `17–20` strictly as out-of-domain negatives), `1` REJECT (Row `4`: `q3_8a91ebd1b87f70ab`). Approved staged benchmark plan (`v3` diagnostic for Phase 05; separate hard semantic & version-absence benchmark before Phase 09 claims).
- **Preserved untouched:** All `v1`/`v2`/`v3` datasets, all `93` prior `evaluation_runs` (`15 v1 + 39 v2 + 39 v3`), all `13` prior LoRA checkpoints, migrations `0001`–`0004`, `.env`, volumes, and unrelated host port `8000` app (`STRATUM_API_PORT=8001`).

## 2. Implemented Deliverables

1. **STAIR Training & Serialization Core (`packages/core/stratum_core/training/`):**
   - `serialization.py`: canonical `stratum_addr_v1` `qualified_address` serializer, bijection/collision checker, control-char rejection, label-free module hints, `\nADDRESS:` delimiter, left-truncation + prompt masking (`-100`).
   - `tasks.py`: deterministic leak-proof Task 1 (`1,374` pre-cutoff indexing symbols) + Task 2 (`135 × 3 = 405` upsampled `v3` train queries) with adversarial guards against `val`/`test`/`test_unseen_repo`, post-cutoff commits, unconsented repos, and bad manifest SHA.
   - `tiny_cpu_lm.py`: original `Apache-2.0` `TinyCharCausalLM` (`317,664` params, `safetensors` + JSON tokenizer, zero external download) for offline CPU fixture demo (`stratum-fixture-py` `C0`–`C4`).
2. **Version-Scoped Prefix Trie & Constrained Decoding (`packages/core/stratum_core/retrieval/`):**
   - `trie.py`: exact in-prompt-context token-ID prefix trie (`bmerge_fb=0` across all `10` `v3` snapshots!), overlapping prefixes, EOS strictly at complete terminals, empty namespace → abstention, invalid prefix → empty tuple, bounded LRU cache keyed by `(repo, commit, index_generation, tokenizer_sha256, format_version)`.
   - `decoding.py`: model-logits-driven constrained beam top-k returning **both** unmasked `raw_logprob_sum` and `length_norm_logprob`, deduplication, deterministic tie-break, timeout, and raw error categorizer.
3. **Offline CPU Fixture Demo (`scripts/prepare_demo_checkpoint.py`):**
   - Saved under `artifacts/checkpoints/cpu_fixture_demo/` (`weights_sha256: 01bc69aa3ed3f1eeed6c6f7b4b2126eb17393fd14207b47be933bbf1ebbdb991`).
   - **Untrained vs. Trained (`n=7`, constrained trie beam-5):** `R@1 = 0.000 / R@5 = 0.000` → **`R@1 = 1.000 / R@5 = 1.000`** (`loss: 2.8241 → 0.0228`, `38.8s` CPU).
   - **Fresh-process reload (`n=3`, incl. 1 unseen paraphrase):** `R@1 = 0.6667 / R@5 = 1.000`.
4. **3-Seed GPU `B6` Training & Evaluation (`scripts/train_phase05_stair.py`):**
   - RTX 5070 Ti (`sm_120`, `torch 2.11.0+cu128`, `BF16`, `use_kernels=False`), `Qwen/Qwen2.5-Coder-1.5B-Instruct@2e1fd397ee46e1388853d2af2c993145b0f1098a`, `batch_size=4`, LoRA `r=16`, seeds `[13, 42, 1337]`, `27` runs under `experiments/results/phase05_b6_v3/` + `models/manifests/b6_stair_v3.json`.
   - All 3 seeds passed fresh-process reload verification; `5.58 GB` peak VRAM, `115–137s` training per seed.
   - **Key results (`stratum_py_real_v3`, repeated public-repo diagnostic):**
     - `B6` raw unconstrained (`test`): `R@1 = 0.147 ± 0.019`, `raw_invalid = 0.752 ± 0.035`; (`test_unseen_repo`): `R@1 = 0.000`, `raw_invalid = 0.991 ± 0.013`.
     - `B6` constrained trie `uncal` (`test`): **`R@1 = 0.375 ± 0.011`, `R@5 = 0.538 ± 0.011`, `MRR@10 = 0.442 ± 0.011`, `0` violations**; (`test_unseen_repo`): **`R@1 = 0.344 ± 0.042`, `R@5 = 0.556 ± 0.069`**.
     - `B6` constrained trie `val-cal` (Row 4 excluded): `test R@1 = 0.369 ± 0.007`, `no_answer_recall = 0.267 ± 0.125`; `test_unseen_repo R@1 = 0.333 ± 0.047`, `no_answer_recall = 0.556 ± 0.283`.
     - Comparison vs. `v3` baselines: vastly exceeds `B4 dsi_lineage_indexed` (`0.006 R@1`), while honestly trailing non-parametric `B1 bm25` (`0.937`), `B2 dense` (`0.811`), and `B3 hybrid` (`0.901`) — motivating Phase 06 (dynamic memory) and Phase 07 (adaptive routing & consolidation).
5. **Persistence, API, Sidecar & Frontend:**
   - Forward-only migration `0005_phase05_model_checkpoints.py` + `ModelCheckpoint` ORM model.
   - Read-only `GET /api/v1/models/checkpoints` & `/{checkpoint_key}` (`apps/api/stratum_api/routes/models.py`).
   - `scripts/serve_ml_sidecar.py`: loads `b4_dsi` & `b6_stair` adapters on **shared base weights** (zero extra VRAM) with strict checksum verification, `TrieCache`, constrained beam top-k, unmasked log-prob rescore, and raw unconstrained diagnostic trace.
   - `apps/api/stratum_api/routes/retrieval.py`: routes `trained_stair` to optional authenticated sidecar (honest `503 MODE_RUNTIME_UNAVAILABLE` when disabled); keeps `stratum` (`P1`) strictly `400 UNSUPPORTED_MODE` / `not_implemented`.
   - `apps/web/src/features/search/SearchPage.tsx` updated + OpenAPI schema (`22` paths) & TypeScript client regenerated.

## 3. Verification Evidence

| Check | Result |
| --- | --- |
| Unit tests (`pytest tests/unit`) | **`112 passed` (`1.58s`)** |
| `mypy` (7 Phase 05 core/API files) | **`Success: no issues found`** |
| `apps/web` lint / typecheck / Vitest / build | **ALL PASS** (`3 passed`, `2.04s` build) |
| CPU fixture demo (`prepare_demo_checkpoint.py`) | **PASS** (untrained `0.0` → trained `1.0`, reload verified) |
| 3-seed GPU `B6` training & eval (`train_phase05_stair.py`) | **PASS** (`27` runs, `3` fresh-process reloads, `exit 0`) |
| Docker forward upgrade `0004 → 0005` + idempotent load (`verify_phase05_host.sh`) | **PASS** (`93 → 120` runs, `4` checkpoints, repeat load `0` added) |
| Isolated PostgreSQL integration (`test_phase05_registry_pg.py`) | **`1 passed` (`11.27s`)** |
| Controlled restart persistence (`api` + `worker`) | **PASS** (`120` runs, `4` checkpoints preserved) |
| Live GPU ML-profile Playwright E2E (`phase05_stair.spec.ts`) | **`2 passed` (`17.0s`)** — `desktop-chrome` & `mobile-chrome` (`hash_verified=true` / honest abstention) |
| Default non-ML stack restored & clean | Verified (`api` healthy, no leftover override file) |

## 4. Residual Limitations & Phase 06 Readiness

- `stratum_py_real_v3` remains an engineering diagnostic benchmark (`copied_docstring_wrapped` + `lexical_structural` + out-of-domain negatives); final scientific claims await the separately frozen hard semantic & version-absence benchmark in Phase 09.
- CPU fixture demo uses an original Apache-2.0 `317K`-param `TinyCharCausalLM` (`ADR-0010`) because `Qwen2.5-Coder-0.5B-Instruct` was not locally cached and zero external download was required.
- Live `B6` inference latency is unoptimized (`~680–820 ms` p50 with beam-5 + raw diagnostic greedy pass).
- **Phase 06 Readiness:** **`READY`**. Stop here per prompt scope — do not begin Phase 06 until instructed.

## 5. Phase 06 Entry Preflight Addendum (2026-12-26)

- **Matched-beam-5 raw vs. constrained diagnostic (`seed42`, [matched_beam5_diagnostic_seed42.json](../../experiments/results/phase05_b6_v3/matched_beam5_diagnostic_seed42.json)):** Eliminated the greedy (`beam=1`) vs. constrained (`beam=5`) decoding-budget confound without modifying any of the `27` original Phase 05 runs:
  - `test_subset40` (`30` ans + `10` neg): raw beam-5 `R@1=0.133 / R@5=0.267 / inv=0.894` → constrained beam-5 **`R@1=0.300 / R@5=0.533 / inv=0.000`**.
  - `test_unseen_repo_all36` (`30` ans + `6` neg): raw beam-5 `R@1=0.033 / R@5=0.067 / inv=0.972` → constrained beam-5 **`R@1=0.333 / R@5=0.467 / inv=0.000`**.
- **Static check closure:** Whole-project `mypy packages apps` passes **`74/74` files** cleanly after adding optional-ML overrides for `torch`/`safetensors`.
