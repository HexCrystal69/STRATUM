# Phase 06 Closure Report — Version-Scoped Dynamic Memory & Continual Indexing

- **Status:** **`PASS`** (Phase 06 engineering & correctness gate met; Phase 07 **NOT STARTED**)
- **Date:** 2026-12-26
- **Governing Contract:** [README.md](../../README.md) (LF SHA-256 verified unchanged)
- **ADR & Pre-Registered Protocol:** [ADR-0011](../adr/ADR-0011-phase06-dynamic-memory-and-fixed-routing.md); [stratum_eval_v1_addendum_p06.yaml](../../experiments/protocols/stratum_eval_v1_addendum_p06.yaml)
- **Experiment Artifact:** [phase06_experiment_report.json](../../experiments/results/phase06_dynamic_memory/phase06_experiment_report.json)

## 1. Phase 05 Entry Preflight & Preservation

- **Signed `v3` human review verified:** [phase04_human_review_delta_signed_v3.json](../../data/manifests/phase04_human_review_delta_signed_v3.json) (`Prayas Kar`, `2026-12-26`, `19` ACCEPT / `1` REJECT Row 4 `q3_8a91ebd1b87f70ab`, Row 10 alternates documented, Rows 17–20 caveat strictly out-of-domain, staged benchmark plan approved).
- **Decoding-budget confound closed:** New matched-beam-5 diagnostic ([matched_beam5_diagnostic_seed42.json](../../experiments/results/phase05_b6_v3/matched_beam5_diagnostic_seed42.json), `seed42`, zero modification to original `27` runs):
  - `test_subset40` (`30` ans + `10` neg): raw beam-5 `R@1=0.133 / R@5=0.267 / inv=0.894` vs. constrained beam-5 **`R@1=0.300 / R@5=0.533 / inv=0.000`**.
  - `test_unseen_repo_all36` (`30` ans + `6` neg): raw beam-5 `R@1=0.033 / R@5=0.067 / inv=0.972` vs. constrained beam-5 **`R@1=0.333 / R@5=0.467 / inv=0.000`**.
- **Static & contract gaps closed:** `pyproject.toml` mypy overrides added for optional ML libs (`74/74` files clean); `tests/contract/test_openapi_contract.py` updated to include Phase 05 `/api/v1/models/checkpoints` and Phase 06 `/dynamic-memory` (`23` paths).
- **Preserved untouched:** `120` prior `evaluation_runs` (`15 v1 + 39 v2 + 39 v3 + 27 B6`), `4` registered Phase 05 checkpoints, migrations `0001`–`0005`, `v1`/`v2`/`v3` manifests, `.env`, primary volumes, and unrelated host port `8000` app.

## 2. Dynamic Memory Architecture & Migration `0006`

- **Forward-only migration:** [0006_phase06_dynamic_memory.py](../../db/migrations/versions/0006_phase06_dynamic_memory.py) adds `dynamic_memory_revisions`, `dynamic_memory_entries`, and `dynamic_memory_tombstones` (head bumped to `0006_phase06_dynamic_memory`).
- **Cumulative anchor semantics (`packages/core/stratum_core/memory/dynamic.py`):**
  - Membership keyed by `(repository_id, anchor_key, config_sha256)`, tied 1:1 to `(snapshot_id, index_generation_id)`.
  - Preserves `added_since_anchor`, `modified_since_anchor`, `moved_or_renamed_since_anchor` across subsequent commits until anchor advances (Phase 07).
  - Exact reverts (`lineage_id`, `qualified_address`, `body_hash`, `signature_text` match anchor) cleanly exit delta membership.
  - Deleted and rename-superseded anchor symbols recorded in non-retrievable `dynamic_memory_tombstones`.
  - Cold-start repositories labeled explicitly `anchor_kind="cold_start"`.
- **Atomic publication & backfill:** Integrated directly into Phase 03 `ingest_repository_commit` and `sync_repository_commit` inside the `Repository` row-lock transaction; idempotent backfill (`scripts/backfill_phase06_dynamic_memory.py`) attached derived revision to existing ready snapshot (`0 → 1`, repeat `0` added).
- **Live retrieval & fixed prototype:**
  - `dynamic_memory` (`dynamic_bm25_v1`, Okapi BM25 over delta entries only) runs live in the default lightweight Docker API.
  - `stair_dynamic_prototype` combines `trained_stair` (`b6_stair_v3_seed42` GPU sidecar) + `dynamic_memory` via fixed **`rrf_k0=60`** (`w_parametric=1.0`, `w_dynamic=1.0`), returning honest `503` when sidecar unavailable (zero silent fallback).
  - Active revision lookup filtered strictly to the repository's real anchor key (`snap:<anchor_sha>`) so diagnostic rebuild keys can never shadow live state.
  - `stratum` (`P1`) remains strictly `400 UNSUPPORTED_MODE` / `not_implemented`.

## 3. Fixture `C0 → C4` Replay & Real-Repo Transition

- **Strictly `C0`-anchor-only CPU checkpoint:** `cpu_fixture_c0_anchor_v1` (`23` `C0` symbols only, `final_loss=0.0252`, `38.9s` CPU, zero `C1`–`C4` leakage). Weights SHA-256 verified identical before `C0` and after `C4`: `90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa`.

| Commit | Eligible | Dynamic Members | Tombstones | Reused | Computed | Rebuild Equivalence | Inc Median (ms) | Full Rebuild Median (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: |
| `C0` (`0e73dbe4b5`) | `23` | `0` | `0` | `0` | `0` | `True` | — | — |
| `C1` (`dfe2eb27a7`) | `26` | `6` | `0` | `0` | `6` | `True` | — | — |
| `C2` (`e4cc9987ea`) | `26` | `9` | `3` | `4` | `5` | `True` | — | — |
| `C3` (`cd0fdcfd14`) | `24` | `12` | `7` | `9` | `3` | `True` | — | — |
| `C4` (`4b0016e379`) | `29` | `17` | `7` | `12` | `5` | `True` | — | — |
| `encode/httpx` (`4fb9528c2f → e347fb5e93`) | `556` | `9` | `0` | — | — | **`True`** | **`1.2856`** | **`1.2294`** |

*(Exact per-step medians, min/max ranges, bytes written/reused, and canonical checksums stored in [phase06_experiment_report.json](../../experiments/results/phase06_dynamic_memory/phase06_experiment_report.json).)*

- **Key honest findings:**
  1. **Zero deletion leak:** `old_verify` is completely absent at `C3` across parametric, dynamic, and fused routes, while remaining retrievable at historical `C0`.
  2. **Fixed RRF tie-break limitation (motivating Phase 07):** At `C2`, dynamic memory retrieved `TokenService.rotate_token` at rank #1, while `C0`-anchor parametric returned `TokenService` at rank #1; equal-weight fixed `rrf_k0=60` tied both (`1/61`) and broke alphabetically to `TokenService` — directly demonstrating why adaptive calibrated routing is needed in Phase 07.
  3. **Honest cost disclosure:** On `encode/httpx`'s tiny `9`-symbol delta across `556` active symbols, incremental in-memory update (`1.2856 ms`) was ~4.6% slower than full dynamic rebuild (`1.2294 ms`) because membership diffing dominates the tiny feature extraction. No speedup claim is made.

## 4. Verification Summary

| Check | Result |
| --- | --- |
| `pytest tests/unit tests/contract` | **`118 passed` (`4.47s`)** |
| `mypy packages apps` | **`Success: no issues found in 74 source files`** |
| `apps/web` lint / typecheck / Vitest / build | **ALL PASS** (`3 passed`, `4.57s` build) |
| Matched-beam-5 `B6` trie diagnostic (`seed42`) | **PASS** (`+16.7 pp` `test` / `+30.0 pp` `unseen` R@1) |
| Fixture `C0 → C4` + `encode/httpx` + `5`-repeat cost bench | **PASS** (`eq=True` all 6 transitions; weights unchanged) |
| Docker forward upgrade `0005 → 0006` + idempotent backfill | **PASS** (`0 → 1`, repeat `0` added) |
| Full isolated PostgreSQL integration suite (`5` files) | **`10/10 passed`** (`9` in `task-1692`, `1` patched `test_phase06_dynamic_pg.py` in `task-1712`) |
| Live default-profile Playwright E2E ([phase06_dynamic.spec.ts](../../tests/e2e/phase06_dynamic.spec.ts)) | **`2 passed` (`2.5s`)** — `desktop-chrome` & `mobile-chrome` |
| Live GPU ML-profile Playwright E2E (`stair_dynamic_prototype`) | **`2 passed` (`14.9s`)** — `desktop-chrome` & `mobile-chrome` (`fusion=rrf_fixed`, `k0=60`) |
| Controlled restart persistence (`api` + `worker`) | **PASS** (`RUNS=120`, `CKPTS=4`, `DYN_REVS=1`) |

## 5. Phase 07 Readiness

- **Residual limitations:** Fixed equal-weight RRF cannot dynamically favor fresh delta symbols over stale anchor predictions; `dynamic_memory` uses lexical-structural BM25 (not semantic); live `B6` sidecar remains unoptimized (`~700 ms` p50). Benchmark claims remain diagnostic pending Phase 09.
- **Phase 07 Readiness:** **`READY`**. Stop here per prompt scope — do not begin Phase 07 until instructed.
