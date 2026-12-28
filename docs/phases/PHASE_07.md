# Phase 07 Closure Report — Adaptive Routing, Selective Consolidation & Model Lifecycle

- **Status:** **`PASS`** (Phase 07 engineering & lifecycle gate met; Phase 08 **NOT STARTED**)
- **Date:** 2026-12-26
- **Governing Contract:** [README.md](../../README.md) (LF SHA-256 `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`, verified unchanged)
- **ADR & Pre-Registered Protocol:** [ADR-0012](../adr/ADR-0012-phase07-adaptive-routing-consolidation-lifecycle.md); [stratum_eval_v1_addendum_p07.yaml](../../experiments/protocols/stratum_eval_v1_addendum_p07.yaml) (`SHA-256: 32cdfd2f87e0beda8b3fbc89f3ebbd5a40fcf5bc5b9fd8bd10a8ef308ce6b73a`)
- **Experiment Artifact:** [phase07_experiment_report.json](../../experiments/results/phase07_consolidation/phase07_experiment_report.json)
- **Host Verification Log:** [phase07_verification_report.txt](../../artifacts/phase07_verification_report.txt)

## 1. Phase 06 Entry Verification & Preservation Baseline

Before implementing Phase 07, the Phase 06 entry items were confirmed from disk and live state:

- **Fixture `C0 → C4` measured timings confirmed** from [phase06_experiment_report.json](../../experiments/results/phase06_dynamic_memory/phase06_experiment_report.json) (not missing — previously summarized with dashes in `PHASE_06.md`):
  - `C0`: inc `0.0166 ms` vs full rebuild `0.0160 ms` (`eq=True`, `reused=0`, `computed=0`)
  - `C1`: inc `0.3617 ms` vs full rebuild `0.7030 ms` (`eq=True`, `reused=0`, `computed=6`)
  - `C2`: inc `0.3643 ms` vs full rebuild `0.5244 ms` (`eq=True`, `reused=4`, `computed=5`)
  - `C3`: inc `0.2463 ms` vs full rebuild `0.6469 ms` (`eq=True`, `reused=9`, `computed=3`, zero deletion leak)
  - `C4`: inc `0.4091 ms` vs full rebuild `1.0122 ms` (`eq=True`, `reused=12`, `computed=5`)
  - `encode/httpx` (`4fb9528c2f → e347fb5e93`, `9/556` delta): inc `1.2856 ms` vs full rebuild `1.2294 ms` (`eq=True`, ~4.6% slower on tiny delta; honestly reported)
- **Signed `v3` human review & protocol preserved:** [phase04_human_review_delta_signed_v3.json](../../data/manifests/phase04_human_review_delta_signed_v3.json) (`Prayas Kar`, `2026-12-26`, `19` ACCEPT / `1` REJECT Row 4 `q3_8a91ebd1b87f70ab`, Row 10 alternates verified, Rows 17–20 strictly out-of-domain; staged benchmark plan reserved for Phase 09).
- **Manifests & artifacts verified unchanged:**
  - `v1` `manifest_sha256`: `eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6`
  - `v2` `manifest_sha256`: `2f9c9a23bae0c38d3ca2024990f4ed287327bc708cc6bc33679c28219aea5e3b`
  - `v3` `manifest_sha256`: `ae43e07c...` (`ae43e07ce815e62143085439ed6960ca094e7687ac979722539bc06af69dc666`)
  - Phase 05 addendum `SHA-256`: `4ecfccbec8eaed397c56a3c846a1d6c5ded90922a73e59873b410b92b82ced65`
  - Parent `b6_stair_v3_seed42` `adapter_safetensors_sha256`: `5c85d21a6b0e2300746639b1b28db5a87d45d62aca4d589194c21edba12a217b`
  - Preserved untouched in PostgreSQL: `120` prior `evaluation_runs` (`15 v1 + 39 v2 + 39 v3 + 27 B6`), `4` original `model_checkpoints`, `1` `dynamic_memory_revisions` row, migrations `0001`–`0006`, `.env`, primary volumes, and unrelated host port `8000` service (`STRATUM_API_PORT=8001`, web `3000`, internal API `8000`).
- **Destructive test-reset guard hardened:** `test_phase05_registry_pg.py`, `test_phase06_dynamic_pg.py`, and `test_phase07_lifecycle_pg.py` refuse `DROP SCHEMA` unless `"test" in db_url.lower() or "127.0.0.1:5439" in db_url`.

## 2. Phase 07 Checklist (README Coverage)

| # | README Phase 07 Requirement | Implementation / Evidence | Status |
| --- | --- | --- | :---: |
| 1 | Adaptive router (`P1` / `stratum`) using strictly observable signals | [router.py](../../packages/core/stratum_core/retrieval/router.py) — all 6 actions (`dynamic_only`, `parametric_only`, `dual_rrf_weighted`, `abstain`, `degraded_dynamic_only`, `unavailable`), zero oracle/gold inputs | `PASS` |
| 2 | Validation-only router calibration & abstention thresholding | `select_router_policy_on_val` on `val` (ex Row 4), `policy_sha256=f03b8ade...`, zero test tuning | `PASS` |
| 3 | Bounded stratified replay sampler with leakage/consent guards | [replay.py](../../packages/core/stratum_core/memory/replay.py) — `max_examples=120`, `max_tokens=16384`, rejects `val`/`test`/`test_unseen_repo`/`pallets/itsdangerous`/revoked/deleted | `PASS` |
| 4 | Selective consolidation trigger policy (`trigger` / `defer`) | [consolidation.py](../../packages/core/stratum_core/memory/consolidation.py) — `triggered_real_delta=trigger` (`63/556`), `deferred_small_delta=defer` (`2/556`) | `PASS` |
| 5 | Matched continual comparison: `B6_static`, `B7_naive`, `B7_matched_steps`, `P1_selective` | [phase07_experiment_report.json](../../experiments/results/phase07_consolidation/phase07_experiment_report.json) — real RTX 5070 Ti BF16 LoRA runs + fresh-process reloads | `PASS` |
| 6 | Immutable checkpoint compatibility & frozen val-only promotion gates | [checkpoints.py](../../packages/core/stratum_core/training/checkpoints.py), [promotion.py](../../packages/core/stratum_core/training/promotion.py) — no force-promote | `PASS` |
| 7 | Atomic CAS active serving tuple promotion/rollback & audit log | [0007_phase07_model_lifecycle.py](../../db/migrations/versions/0007_phase07_model_lifecycle.py), [models.py](../../apps/api/stratum_api/routes/models.py) — `active_model_tuples`, `model_lifecycle_audits`, `expected_epoch` CAS | `PASS` |
| 8 | Cross-process single-GPU lease, durable `training_run` / `consolidation` jobs & cooperative cancel | [training.py (worker)](../../apps/worker/stratum_worker/handlers/training.py), [training.py (API)](../../apps/api/stratum_api/routes/training.py) — `gpu_resource_leases`, idempotency, CSRF, RBAC, truthful `ML_TRAINING_RUNTIME_REQUIRED` in CPU container | `PASS` |
| 9 | Live API + UI `stratum` (`P1`) integration (default honest `503` + ML GPU E2E) | [retrieval.py](../../apps/api/stratum_api/routes/retrieval.py), [SearchPage.tsx](../../apps/web/src/features/search/SearchPage.tsx) (`allow_degraded: false`, `p1_action=` trace), Playwright desktop + mobile | `PASS` |

## 3. Real GPU Experiments (`seed=42`, Matched Parent `b6_stair_v3_seed42`)

### 3.1 Update Data, Replay & Trigger Decisions

- **Adaptation setting:** `encode/httpx` (`BSD-3-Clause`), anchor `6212e8fa3bf90154b891c7721f6d29737caac861` → update `4fb9528c2f5ac000441c3634d297e77da23067cd`.
- **Update delta (`Task 1` source-to-address only; zero val/test labels):** `63 / 556` symbols (`change_ratio=0.113309`).
- **Replay audit (`stratified_replay_v1`, `seed=42`):** pool `1,509` → eligible `1,509` → selected **`120` examples (`8,790` tokens)** across `21` `(repo, task_kind, symbol_kind)` strata strictly from pre-cutoff seen repos (`encode/httpx`, `pallets/click`, `pytest-dev/pluggy`); `selected_sha256=8a77c66a491707b25efe1f5dbe735dbd94a7717120bd2d9f3de54d99f30439be`.
- **Trigger decisions (`consolidation_policy_v1`, `policy_sha256=092a406c...`):**
  - `triggered_real_delta`: **`trigger`** (`63 >= 5`, `0.1133 >= 0.01`, GPU lease free, consented repo).
  - `deferred_small_delta`: **`defer`** (`2 < 5`, `0.0036 < 0.01`).

### 3.2 Training Metadata (All `BF16`, `batch_size=4`, `lr=1e-4`, `use_kernels=False`, Fresh Reload Verified)

| Arm | Pairs | Steps | Tokens | Wall Time | Peak VRAM | Loss Curve | `adapter_safetensors_sha256` |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `P1_selective_with_replay` | `183` | `92` | `30,382` | `17.85 s` | `5,517.6 MB` | `0.0266 → 0.0055` | `d0518f0d…d6484` |
| `B7_naive_no_replay` | `63` | `32` | `10,946` | `6.24 s` | `5,049.3 MB` | `0.0223 → 0.0049` | `5e8cb0f4…28ee6` |
| `B7_naive_matched_steps` | `63` | `92` | `31,539` | `17.54 s` | `5,049.3 MB` | `0.0223 → 0.0003` | `f011b9d9…8ab8df` |

*(Full 64-char SHA-256 digests recorded in [phase07_experiment_report.json](../../experiments/results/phase07_consolidation/phase07_experiment_report.json).)*

### 3.3 Measured Retrieval Panels (Parametric-Only, `viol=0`, `raw_invalid_identifier_rate=0.0` Across All Arms)

| Arm | `val_ret` (`n=47`) R@1 / R@5 / MRR | `val_acq` (`n=23`) R@1 / R@5 / MRR | `test_ret` (`n=76`) R@1 / R@5 / MRR | `test_acq` (`n=35`) R@1 / R@5 / MRR | `test_unseen` (`30` ans / `6` neg) R@1 / R@5 / MRR |
| --- | :---: | :---: | :---: | :---: | :---: |
| `B6_static_parent` | `0.4681 / 0.5745 / 0.5160` | `0.5217 / 0.6957 / 0.6014` | `0.3947 / 0.5000 / 0.4408` | `0.3429 / 0.5714 / 0.4319` | `0.3333 / 0.4667 / 0.3889` |
| **`P1_selective_with_replay`** | `0.4468 / 0.6170 / 0.5184` | `0.5217 / 0.6957 / 0.6014` | **`0.4211 / 0.5395 / 0.4770`** | **`0.4000 / 0.6286 / 0.4924`** | `0.3333 / 0.5333 / 0.4167` |
| `B7_naive_no_replay` | `0.5106 / 0.5957 / 0.5443` | `0.5217 / 0.6957 / 0.5906` | `0.3421 / 0.4605 / 0.4013` | `0.3714 / 0.6857 / 0.5071` | `0.4000 / 0.5333 / 0.4528` |
| `B7_naive_matched_steps` | `0.4681 / 0.5532 / 0.5000` | `0.5217 / 0.6957 / 0.5906` | `0.3684 / 0.5000 / 0.4303` | `0.3714 / 0.6286 / 0.4724` | `0.3667 / 0.5333 / 0.4389` |

- **Retention & acquisition deltas vs. `B6_static_parent` (`test` panels):**
  - `P1_selective_with_replay`: **`+2.64 pp`** `test_ret` R@1 (`+7.90 pp` vs `B7_naive`, `+5.27 pp` vs `B7_matched`), **`+5.71 pp`** `test_acq` R@1.
  - `B7_naive_no_replay`: **`-5.26 pp`** `test_ret` R@1 (forgetting).
  - `B7_naive_matched_steps`: **`-2.63 pp`** `test_ret` R@1 (forgetting even at compute-matched step budget).
- **`val_no_answer` (`n=10`) parametric-only:** `no_answer_recall=0.0` before router abstention (all arms).

### 3.4 Promotion Gate Evaluation, Router Calibration & `C2` Tie Diagnostic

- **Frozen validation-only promotion gates (`promotion_gate_v1`, Row 4 excluded):** All 3 trained arms passed every check (`checksum_verified`, `compatibility_match`, `zero_published_violations`, `val_retention_loss_pp <= 5.0`, `val_acquisition_r1_delta_pp >= -2.0`).
  - `P1_selective_with_replay`: `val_retention_loss_pp = +2.13 pp` (PASS), `val_acquisition_r1_delta_pp = 0.00 pp` (PASS).
  - `B7_naive_no_replay`: `val_retention_loss_pp = -4.26 pp` (PASS), `val_acquisition_r1_delta_pp = 0.00 pp` (PASS).
  - `B7_naive_matched_steps`: `val_retention_loss_pp = 0.00 pp` (PASS), `val_acquisition_r1_delta_pp = 0.00 pp` (PASS).
  - **Honest finding:** `B7_naive_no_replay` passed the *validation* gate (`val_ret R@1=0.5106`) despite losing **`-5.26 pp`** on *test* retention (`0.3421`) — demonstrating finite-sample variance on small `n=47` validation panels and reinforcing why Phase 09 must use larger panels and 3 seeds.
- **Validation-only adaptive router (`router_policy_v1`):**
  - Selected policy: `dyn_strong_score=7.0`, `dyn_strong_margin=2.5`, `param_abstain_lnorm=-1.5`, `w_dynamic_dual=1.5`, `w_parametric_dual=1.0`, `rrf_k0=60`.
  - `policy_sha256`: `f03b8adeefb2cfb70bf8d44950d253c22dfc0d2b34b5a9cc0462b694ddd3cbfe`.
  - Validation utility: **`0.694048`** (`val_mrr_at_10=0.544048`, `val_no_answer_recall=0.60` on `n=10`, actions `{'parametric_only': 68, 'abstain': 12}`).
- **Non-hardcoded Phase 06 `C2` tie diagnostic:** `action='dual_rrf_weighted'`, `reason='balanced_dual_signal_weighted_rrf'`, **`top1_sv_id='sv_rot'`** (`dynamic_rank=1, score=6.8` vs. `sv_tok` `parametric_rank=1, score=-0.9`) — resolves the Phase 06 alphabetical tie cleanly through calibrated weighted RRF without special-casing `C2`.

## 4. Verification Summary

| Check | Result |
| --- | --- |
| `mypy packages apps` | **`Success: no issues found in 81 source files`** |
| `pytest tests/unit tests/contract` | **`121 passed, 1 warning` (`5.14s`)** |
| `apps/web` lint / typecheck / Vitest / build | **ALL PASS** (`3 passed`, `4.36s` build; OpenAPI `28` paths regenerated) |
| Real GPU Phase 07 experiment runner (`task-1858`) | **`exit 0`** (`18m50s`, `~5.5 GB` peak VRAM after explicit CUDA GC fix) |
| Docker forward upgrade `0006 → 0007_phase07_model_lifecycle` | **PASS** (recorded in [phase07_verification_report.txt](../../artifacts/phase07_verification_report.txt)) |
| Full isolated PostgreSQL integration suite (`6` files, `11` tests) | **`11/11 passed`** (`8` in `task-1803`, then `3` test-assertion fixes — head `0007` + cancel `202` — re-run `3/3 passed` in `task-1852`; initial raw log preserved untouched) |
| Live default-profile Playwright E2E (`phase07_stratum_p1.spec.ts`) | **`2 passed` (`5.0s`)** — `desktop-chrome` & `mobile-chrome` (honest `503 MODE_RUNTIME_UNAVAILABLE`) |
| Live GPU ML-profile Playwright E2E (`scripts/run_phase07_live_ml_e2e.sh`) | **`2 passed` (`13.6s`)** — `desktop-chrome` & `mobile-chrome` (`router_policy_v1`, `degraded=false`, default non-ML `api` restored; `.compose.p07_ml_e2e.override.yaml` absent) |
| Controlled restart persistence (`api` + `worker`) | **PASS** (`RUNS=120`, `CKPTS=4`, `DYN_REVS=1`) |
| Live final stack probe (`2026-12-26T19:11:24Z`) | **`HTTP 200`** `/health/ready` (`at_head:0007_phase07_model_lifecycle`, `active_workers:1`, `model_availability: false`); all 4 containers up/healthy |

## 5. Honest Limitations & Phase 08 Readiness

1. **Single engineering seed (`seed=42`):** The Phase 07 continual comparison establishes end-to-end mechanics and directional evidence; multi-seed (`[13, 42, 1337]`) statistical evaluation with confidence intervals belongs to Phase 09.
2. **Diagnostic `v3` benchmark:** `v3` (`373` queries) remains an engineering diagnostic dataset (not an untouched final hard-semantic or historical-deletion benchmark).
3. **Small validation gate sensitivity:** `B7_naive_no_replay` passed the `n=47` validation gate while regressing `-5.26 pp` on `test_ret` (`n=76`); gate sizing and paired bootstrap tests are deferred to Phase 09.
4. **Single-GPU serialization:** Training and consolidation jobs serialize on one `gpu_resource_leases` row; the lightweight CPU API/worker containers truthfully report `ML_TRAINING_RUNTIME_REQUIRED`.
5. **No production claim / no Git commit:** No commit or push was made.

- **Phase 08 Readiness:** **`READY`**. Stop strictly here per prompt scope — do not start Phase 08 until instructed.
