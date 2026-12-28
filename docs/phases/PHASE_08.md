# Phase 08 Closure Report — Complete Full-Stack Application Integration & End-to-End Proof

- **Status:** **`PASS`** (Phase 08 full-stack integration & browser E2E gate met; Phase 09 **NOT STARTED**)
- **Date:** 2026-12-27 (`2026-12-26T21:12:57Z` final stack check)
- **Governing Contract:** [README.md](../../README.md) (LF SHA-256 `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`, verified unchanged)
- **ADR & Screen Matrix:** [ADR-0013](../adr/ADR-0013-phase08-fullstack-integration-and-serving.md)
- **Host Verification Report:** [phase08_verification_report.txt](../../artifacts/phase08_verification_report.txt)

## 1. Phase 07 Entry Verification & Genuine Fixes Applied

- **Dynamic serving gap closed:** `scripts/serve_ml_sidecar.py` previously pinned `b6_stair_v3_seed42` unconditionally. It now supports:
  - Dynamic allowlisted SHA-256-verified GPU LoRA adapter switching (`b6_stair_v3_seed{13,42,1337}`, `p07_p1_selective_seed42`, `p07_b7_naive_seed42`, `p07_b7_naive_matched_seed42`) honoring PostgreSQL `active_model_tuples` or explicit `checkpoint_key`.
  - Offline `--cpu-fixture-only` mode serving verified Apache-2.0 `TinyCharCausalLM` checkpoints (`cpu_fixture_c0_anchor_v1`, `cpu_fixture_demo_v1`) with zero GPU and zero external downloads using the same version-scoped prefix trie and constrained beam search.
- **Worker job-claim bug caught by live E2E & fixed:** [queue.py](../../apps/worker/stratum_worker/queue.py) previously only claimed `platform_diagnostic`, `ingest`, and `sync`. Added `training_run`, `consolidation`, and `evaluation`, rebuilt `worker`, and verified real async execution end-to-end.
- **Terminology clarified:** Phase 07 `P1_selective_with_replay` comparative metrics measured the consolidated parametric candidate under constrained decoding (`viol=0`, distinct from raw unconstrained validity); router validation actions were `68` `parametric_only` / `12` `abstain`; `v3` remains an engineering diagnostic benchmark pending Phase 09.
- **Preserved untouched:** All `120` prior `evaluation_runs` (`15 v1 + 39 v2 + 39 v3 + 27 B6`), all `4` original Phase 05 checkpoints, `repositories=1` (`pytest-dev/pluggy`), `snapshots=1`, `jobs=73`, `dynamic_memory_revisions=1`, `v1`/`v2`/`v3` manifests (`eff7ba0d…60b6`, `2f9c9a23…5e3b`, `ae43e07c…666`), Phase 05 addendum (`4ecfccbe…ed65`), Phase 07 addendum (`32cdfd2f…b73a`), `.env`, primary volumes, and unrelated host port `8000` app (`STRATUM_API_PORT=8001`, web `3000`).
- **Registered new candidates (not auto-promoted):** `4 → 8` `model_checkpoints` (`cpu_fixture_c0_anchor_v1`, `p07_p1_selective_seed42`, `p07_b7_naive_seed42`, `p07_b7_naive_matched_seed42`), all verified with exact disk SHA-256 and `tokenizer_sha256` (`a07164fc5de42e61fcc73aa1fea5204789c2b526439912fdb022a8a7ad24c320` for Qwen adapters).

## 2. Nine-Screen Full-Stack Matrix (31 OpenAPI Paths)

OpenAPI schema ([openapi.json](../../apps/web/openapi.json), `31` paths) → generated TypeScript client ([schema.d.ts](../../apps/web/src/api/generated/schema.d.ts)) via `scripts/generate_api_types.ps1`. Contract drift tested in `tests/contract/test_openapi_contract.py`.

| # | Screen | Route | Key API Endpoints | Status |
| --- | --- | --- | --- | :---: |
| 1 | Authentication | `/login` | `POST /api/v1/auth/login`, `/logout`, `GET /me` | `PASS` |
| 2 | Dashboard | `/` | `GET /health/ready`, `/repositories`, `/jobs`, `/models`, `/evaluations`, `/retrieval/modes` | `PASS` |
| 3 | Repository Manager | `/repositories` | `GET/POST /api/v1/repositories`, `DELETE /{id}?confirm_name=...` (with retention caveat), `POST /{id}/sync` | `PASS` |
| 4 | Snapshot Explorer & Diff | `/repositories/:repoId/snapshots` | `GET /snapshots`, `/structure`, `/diff`, `/dynamic-memory` | `PASS` |
| 5 | Evidence Viewer | Embedded in Explorer & Search | `GET /snapshots/{sha}/symbols/{sv_id}` (SHA-256 verified escaped text) | `PASS` |
| 6 | Retrieval Workspace | `/search` | `GET /retrieval/modes`, `POST /retrieval/query` (`AbortController`, `checkpoint_key`, active-tuple trace) | `PASS` |
| 7 | Jobs Monitor | `/jobs` | `GET /jobs?status=`, `POST /jobs/diagnostics`, `POST /jobs/{id}/cancel`, `POST /jobs/{id}/retry` | `PASS` |
| 8 | Model Management | `/models` | `GET /models`, `GET /models/audits`, `POST /training/{runs,consolidations}`, `POST /models/{id}/{promote,rollback}` | `PASS` |
| 9 | Benchmark Lab | `/benchmarks` | `GET/POST /evaluations` (`fixture_smoke_v1`), `GET /evaluations/{id}`, `GET /evaluations/{id}/export?format=json\|csv` | `PASS` |

## 3. Minimal Python SDK & CLI

- **SDK:** [packages/sdk/stratum_sdk](../../packages/sdk/stratum_sdk) (`StratumClient`, `StratumClientError`) — reuses `/api/v1`, cookie/CSRF in memory, enforces HTTPS on non-loopback hosts, zero direct DB or sidecar access.
- **CLI:** [packages/cli/stratum_cli](../../packages/cli/stratum_cli) (`python -m stratum_cli`, commands: `health`, `auth-check`, `repos`, `import`, `sync`, `query`, `job`, `evaluate`, `models`; **no `--password` CLI flag**, uses `STRATUM_PASSWORD` or `getpass`; valid abstention exits `0`).
- **Live CLI/SDK proof:** Verified post-restart inside [run_phase08_live_e2e.sh](../../scripts/run_phase08_live_e2e.sh) (`PERSISTENCE_OK repo=c130a40e-80f1-4739-bce4-3a2336b83023 epoch=3 evals=1 top1=pkg/auth/tokens.py::TokenService`).

## 4. Mandatory End-to-End Proofs (Real Backend, DB, Worker & Models)

### 4.1 Isolated Full-Stack CPU Fixture Browser E2E + Restart Persistence (`scripts/run_phase08_live_e2e.sh` — `exit 0`)

- **Disposable Compose project:** `-p stratum-p08-e2e` (`api=127.0.0.1:8011`, `web=127.0.0.1:3010`, offline CPU sidecar `127.0.0.1:8091`; torn down cleanly on exit; primary stack untouched).
- **Fresh migrations:** `0001 → 0008_phase08_evaluation_jobs` succeeded on empty PostgreSQL.
- **Playwright workflow (`phase08_full_workflow.spec.ts` — `1 passed, 22.1s`, `desktop-chrome`):**
  1. Login & Dashboard real counts (stale Phase 01 banner removed).
  2. Browser import `stratum-fixture-py` at `C0` (`0e73dbe4b51dc28748cba6f125284d17460396f8`) with training consent → worker `ingest` succeeded.
  3. Snapshot Explorer hierarchy browsed at `C0`.
  4. Real CPU `trained_stair` query via `cpu_fixture_c0_anchor_v1` (`90c602eb89a1…`) returned `pkg/auth/tokens.py::TokenService.validate_token`.
  5. XSS inert check (`<img src=x onerror="window.__xss=1">`) rendered safely (`__xss === undefined`).
  6. Sequential UI sync `C1 → C2 → C3` (`dfe2eb27a7`, `e4cc9987ea`, `cd0fdcfd14`) succeeded via live worker.
  7. Deleted `pkg/auth/legacy.py::old_verify` absent at `C3` (honest abstention); still retrievable at historical `C0`.
  8. **Live promote/rollback adapter swap:** Promote `cpu_fixture_c0_anchor_v1` (`epoch #1`) → promote `cpu_fixture_demo_v1` (`epoch #2`, Retrieval Workspace confirmed `adapter_sha=01bc69aa3ed3…`, `active_epoch=2`) → rollback to `cpu_fixture_c0_anchor_v1` (`epoch #3`, Retrieval Workspace confirmed `adapter_sha=90c602eb89a1…`, `active_epoch=3`).
  9. **Benchmark Lab real evaluation job:** `fixture_smoke_v1` (`bm25` at `C3`) ran via real worker (`0.38s`), rendered SVG bar chart, and exported JSON (`HTTP 200`, `protocol_id=fixture_smoke_v1`) & CSV.
  10. **Responsive overflow checks:** Zero horizontal document overflow at tablet (`768×1024`) and mobile (`390×844`).
- **Controlled `api` + `worker` restart:** Exact same repository, active tuple `epoch=3` (`cpu_fixture_c0_anchor_v1`), `evals=1`, and live `trained_stair` query persisted and passed via live CLI & SDK.

### 4.2 Live RTX 5070 Ti GPU Dynamic LoRA Adapter Switch (`scripts/run_phase08_gpu_switch_check.sh` — `exit 0`)

- Primary Docker API (`8001`) + authenticated loopback GPU sidecar (`127.0.0.1:8090`):
  - `b6_stair_v3_seed42` (`trained_stair`): `sha=5c85d21a6b0e`, `lat=4697.011ms` (cold trie + warmup), `top1=src/pluggy/_manager.py::PluginManager.add_hookspecs`.
  - `p07_p1_selective_seed42` (`stratum` `P1`): `sha=d0518f0d3e85`, `action=parametric_only`, `lat=2089.461ms`, `top1=src/pluggy/_manager.py::PluginManager.add_hookspecs`.
- Default non-ML `api` restored cleanly; both `.compose.p08_e2e.override.yaml` and `.compose.p08_gpu_check.override.yaml` verified absent.

## 5. Verification Summary

| Check | Result |
| --- | --- |
| `mypy packages/core apps/api apps/worker` | **`Success: no issues found in 83 source files` (`exit 0`)** |
| `pytest tests/unit tests/contract` | **`127 passed, 1 warning` (`6.84s`, `exit 0`)** |
| `ruff check` (Phase 08 modules/SDK/CLI/tests) | **`All checks passed!` (`exit 0`)** |
| `apps/web` lint / typecheck / Vitest / build | **ALL PASS** (`3 passed`, `5.87s` build, `309.95 kB` JS) |
| Primary DB forward upgrade `0007 → 0008_phase08_evaluation_jobs` | **PASS** (all counts preserved; `model_checkpoints` `4 → 8` after explicit candidate registration) |
| Full isolated PostgreSQL integration suite (`7` files) | **`12/12 passed`** (`268.88s`, `exit 0`) |
| `scripts/smoke_test.sh` (primary stack) | **`PASS`** (`HTTP 200` `/health/ready` & `WEB /`) |
| `scripts/run_phase08_live_e2e.sh` (isolated CPU E2E + restart + CLI/SDK) | **`PASS` (`exit 0`, Playwright `1 passed, 22.1s`)** |
| `scripts/run_phase08_gpu_switch_check.sh` (RTX 5070 Ti LoRA switch) | **`PASS` (`exit 0`)** |
| Final live check (`2026-12-26T21:12:57Z`) | **`HTTP 200`** `/health/ready` (`at_head:0008_phase08_evaluation_jobs`, `active_workers:1`, `model_availability: false`); `repositories=1`, `snapshots=1`, `jobs=73`, `evaluation_runs=120`, `model_checkpoints=8`, `dynamic_memory_revisions=1` |

## 6. Honest Limitations & Phase 09 Readiness

1. **No final research claims:** `v3` remains a repeated engineering diagnostic dataset and Phase 07 consolidation used a single engineering seed (`seed=42`). Phase 09 owns the frozen multi-seed (`[13, 42, 1337]`) hard-semantic & version-absence benchmark and ablations.
2. **Default lightweight stack stays CPU-only:** Optional GPU/CPU neural serving runs via the authenticated loopback sidecar (`scripts/serve_ml_sidecar.py`); `GET /health/ready` honestly reports `model_availability: false (not_configured)` when unattached.
3. **Browser matrix note:** Full workflow ran on `desktop-chrome` with explicit responsive viewport assertions at `768×1024` (tablet) and `390×844` (mobile); full security/reliability/accessibility certification & backup/restore drills belong to Phase 10.
4. **No Git commit/push** performed.

- **Phase 09 Readiness:** **`YES / READY`**. Stop strictly here per prompt scope — do not begin Phase 09 until instructed.
