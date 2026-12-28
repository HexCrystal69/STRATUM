# ADR-0013: Phase 08 Full-Stack Integration, Active-Tuple Serving, Evaluation Jobs & CLI/SDK

- **Status:** Accepted
- **Date:** 2026-12-27
- **Related:** [ADR-0010](ADR-0010-phase05-stair-retriever-and-constrained-decoding.md); [ADR-0011](ADR-0011-phase06-dynamic-memory-and-fixed-routing.md); [ADR-0012](ADR-0012-phase07-adaptive-routing-consolidation-lifecycle.md)

## Phase 07 Entry Audit Findings (Transparent)

1. **Dynamic serving gap identified:** `scripts/serve_ml_sidecar.py` previously pinned `b6_stair_v3_seed42` unconditionally and did not honor `active_model_tuples` after promotion or rollback. Phase 08 resolves this by passing the active compatible `(checkpoint_key, adapter_sha256)` from PostgreSQL to the sidecar, dynamically switching/loading only allowlisted SHA-256-verified checkpoints, and exposing exact loaded checkpoint metadata in every retrieval trace.
2. **Phase 07 candidate records:** Primary DB preserved `120` prior `evaluation_runs` and `4` original `model_checkpoints` (`active_model_tuples=0`); Phase 07 lifecycle tests ran in isolated PG. Phase 08 provides an idempotent registration helper (`scripts/register_p07_candidates.py`) with distinct provenance (`role=research_candidate` / `cpu_demo`), without auto-promoting or touching the `120` historical runs.
3. **Evaluation terminology clarified:** Phase 07 `P1_selective_with_replay` comparative metrics measured the *consolidated parametric candidate* under constrained decoding (`viol=0`, distinct from raw unconstrained validity), not the full adaptive dual-route policy. Router validation actions were `68` `parametric_only` / `12` `abstain`; the `C2` dual-weighted case demonstrates calibrated tie resolution, not universal GPU savings.
4. **Protocol scope preserved:** `v3` (`373` queries) remains a repeated engineering diagnostic benchmark. Final 3-seed `[13, 42, 1337]` runs on the independently reviewed hard-semantic and version-absence benchmark remain strictly in Phase 09.

## Decisions

1. **Forward-only migration `0008_phase08_evaluation_jobs`:**
   - Widens `jobs.ck_jobs_job_type` to permit `'evaluation'`.
   - Adds nullable `evaluation_runs.job_id` FK (`jobs.id`, `ON DELETE SET NULL`) linking durable background evaluation jobs to persisted metric runs.
   - Preserves migrations `0001`–`0007`, all `120` historical `evaluation_runs`, and all `4` original `model_checkpoints`.

2. **Allowlisted Evaluation Jobs & Safe Export:**
   - `POST /api/v1/evaluations` enqueues a durable `evaluation` job strictly for allowlisted protocols (`fixture_smoke_v1`), verified repository/snapshot SHA, mode, seed, and optional compatible `checkpoint_key` (no arbitrary scripts/paths/commands).
   - Worker handler (`apps/worker/stratum_worker/handlers/evaluation.py`) invokes the real retrieval engine (`BM25Index`, `dynamic_memory`, or authenticated ML sidecar for `trained_stair`/`stratum`), runs `validate_candidates(..., verify_artifact_hash=True)`, computes metrics via `stratum_core.evaluation.metrics`, writes an immutable SHA-256-verified JSON artifact, and persists `EvaluationRun` + `EvaluationMetric` rows linked to `job_id`.
   - `GET /api/v1/evaluations/{run_id}/export?format=json|csv` enforces ACL scope, sets safe download headers, excludes raw source/secrets, and neutralizes CSV spreadsheet formula injection (`=`, `+`, `-`, `@`, tab, CR).

3. **Repository Deletion, Job Retry & Audit Trail:**
   - `DELETE /api/v1/repositories/{repo_id}` requires `owner` (or admin), CSRF, and exact `confirm_name` matching the repository name. Soft-deletes the repository (`deleted_at` + `ingestion_status='deleting'`), cancels active queued/running jobs for that repo, records an `AuditEvent`, and explicitly documents that retrieval deletion **does not** erase memorized information in trained model weights.
   - `POST /api/v1/jobs/{job_id}/retry` creates a **new** durable `queued` job referencing `retried_from_job_id` strictly for terminal `failed`/`cancelled` retryable jobs (never mutates historical rows).
   - `GET /api/v1/models/audits` exposes append-only lifecycle audit records scoped to authorized repositories.

4. **Active-Tuple Serving & Offline CPU Smoke Sidecar:**
   - `serve_ml_sidecar.py` accepts `--cpu-fixture-only` to serve checksum-verified `TinyCharCausalLM` checkpoints (`cpu_fixture_c0_anchor_v1`, `cpu_fixture_demo_v1`) offline with zero GPU and zero external downloads using the exact same version-scoped prefix trie and constrained beam decoding.
   - In GPU mode, `serve_ml_sidecar.py` supports dynamic switching among allowlisted SHA-256-verified LoRA adapters (`b6_stair_v3_seed{13,42,1337}`, `p07_p1_selective_seed42`, `p07_b7_naive_seed42`, `p07_b7_naive_matched_seed42`).
   - Retrieval resolves the active compatible checkpoint from `active_model_tuples` (or explicit `checkpoint_key` override if authorized) and fails closed with `503`/`409` on mismatch or unavailability.

5. **Nine-Screen Web Workbench, OpenAPI Client & Minimal SDK/CLI:**
   - All 9 screens (Login, Dashboard, Repositories, Snapshot Explorer/Diff, Evidence Viewer, Retrieval Workspace, Jobs Monitor, Model Management, Benchmark Lab) consume typed DTOs generated from `apps/web/openapi.json`.
   - `SearchPage` uses `AbortController` to prevent slow stale responses from overwriting newer evidence.
   - `packages/sdk/stratum_sdk` and `packages/cli/stratum_cli` reuse `/api/v1` with identical cookie/CSRF auth (never `--password` CLI flag, TLS enforced on non-loopback, zero direct DB/sidecar access).

## Nine-Screen Acceptance Matrix

| # | Screen | Route | Primary APIs | Persisted State | Tests |
| --- | --- | --- | --- | --- | --- |
| 1 | Authentication | `/login` | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | `users`, `sessions` | `phase01.spec.ts`, `phase08_full_workflow.spec.ts` |
| 2 | Dashboard | `/` | `GET /health/ready`, `GET /repositories`, `GET /jobs`, `GET /models`, `GET /evaluations` | Live aggregates | `phase01.spec.ts`, `phase08_full_workflow.spec.ts` |
| 3 | Repository Manager | `/repositories` | `GET/POST /repositories`, `DELETE /repositories/{id}`, `POST /repositories/{id}/sync` | `repositories`, `jobs`, `audit_events` | `phase02.spec.ts`, `phase08_full_workflow.spec.ts` |
| 4 | Snapshot Explorer & Diff | `/repositories/:repoId/snapshots` | `GET /snapshots`, `GET /structure`, `GET /diff`, `GET /dynamic-memory` | `snapshots`, `symbol_versions`, `changes`, `dynamic_memory_*` | `phase03.spec.ts`, `phase08_full_workflow.spec.ts` |
| 5 | Evidence Viewer | Embedded in Explorer & Search | `GET /snapshots/{sha}/symbols/{sv_id}` | SHA-256 verified blob slices | `phase02/03/08` E2E + XSS inert test |
| 6 | Retrieval Workspace | `/search` | `GET /retrieval/modes`, `POST /retrieval/query` | Active tuple, trie, dynamic mem | `phase04/05/06/07/08` E2E |
| 7 | Jobs Monitor | `/jobs` | `GET /jobs`, `POST /jobs/diagnostics`, `POST /jobs/{id}/cancel`, `POST /jobs/{id}/retry` | `jobs` | `phase01.spec.ts`, `phase08_full_workflow.spec.ts` |
| 8 | Model Management | `/models` | `GET /models`, `GET /models/audits`, `POST /training/{runs,consolidations}`, `POST /models/{id}/{promote,rollback}` | `model_checkpoints`, `active_model_tuples`, `model_lifecycle_audits` | `test_phase07/08_pg.py`, `phase08_full_workflow.spec.ts` |
| 9 | Benchmark Lab | `/benchmarks` | `GET/POST /evaluations`, `GET /evaluations/{id}`, `GET /evaluations/{id}/export` | `evaluation_runs`, `metrics`, JSON artifact | `test_phase08_fullstack_pg.py`, `phase08_full_workflow.spec.ts` |
