# STRATUM API and Full-Stack Integration Contract

> **Status:** Phase 00–03 contract specification. **Implemented in Phase 01–03:** `/health/live`, `/health/ready`, `/api/v1/auth/login`, `/api/v1/auth/logout`, `/api/v1/auth/me`, `POST /api/v1/repositories`, `GET /api/v1/repositories`, `GET /api/v1/repositories/{repo_id}`, `POST /api/v1/repositories/{repo_id}/sync`, `GET /api/v1/repositories/{repo_id}/snapshots`, `GET /api/v1/repositories/{repo_id}/snapshots/{commit_sha}/structure` (with lazy `parent_symbol_version_id` & `roots_only`), `GET /api/v1/repositories/{repo_id}/snapshots/{commit_sha}/symbols/{symbol_version_id}`, `GET /api/v1/repositories/{repo_id}/diff` ([ADR-0007](adr/ADR-0007-phase02-ingestion-policy-and-parser.md), [ADR-0008](adr/ADR-0008-phase03-lineage-generations-and-ssrf-pinning.md)), `GET /api/v1/jobs`, `POST /api/v1/jobs/diagnostics` ([ADR-0006](adr/ADR-0006-phase01-platform-diagnostic-job.md)), `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/cancel`. All other endpoints below remain **planned (Phases 04–09)** and are intentionally not stubbed. FastAPI-generated OpenAPI (`apps/web/openapi.json`, 16 paths) is compiled into `apps/web/src/api/generated/schema.d.ts` with CI drift detection.

## 1. Conventions, Auth & Error Envelope

- **Base path:** `/api/v1` (except unauthenticated minimal `/health/live` and `/health/ready`).
- **Authentication:** Local-first **opaque session token stored in `HttpOnly`, `SameSite=Lax`, `Secure` (in HTTPS deployments) cookie** for the browser SPA, with **CSRF double-submit / custom header (`X-STRATUM-CSRF`) protection** on state-changing cookie requests; CLI/SDK may use `Authorization: Bearer <opaque-session-token>`. Both validate against `sessions.token_hash` (SHA-256) in PostgreSQL. No default public credentials.
- **Authorization:** Fail-closed RBAC at repository scope: `viewer` (read/query/view evidence/list jobs), `maintainer` (+ register/sync/evaluate/train/consolidate), `owner` (+ delete repo/manage memberships), `admin` (+ global promote/rollback/system views).
- **Idempotency:** Async creation/sync endpoints accept `Idempotency-Key` header (max 128 ASCII chars); duplicate requests from the same owner with the same key return the existing job record (`200`/`202`).
- **Pagination:** Cursor or bounded offset pagination (`limit` default `25`, max `100`; `offset` ≥ 0 or opaque `cursor`). Response shape: `{ "items": [...], "total": int, "limit": int, "offset": int, "next_cursor": str|null }`.
- **Standard Error Envelope:**
  ```json
  {
    "error": {
      "code": "MODEL_UNAVAILABLE",
      "message": "No compatible trained checkpoint is active for mode 'stratum'.",
      "correlation_id": "<uuid>",
      "details": {}
    }
  }
  ```
  Never leak stack traces, internal file paths, SQL fragments, secrets, or unauthorized repository/symbol existence (return `404` or uniform `403` carefully per resource policy).

## 2. Versioned Endpoint Reference

| Method | Path | Auth Role / Scope | Sync / Async | Key Request / Query DTO | Key Response / Error Codes |
| --- | --- | --- | --- | --- | --- |
| `GET` | `/health/live` | Public | Sync `200` | — | `{status:"ok"}` (minimal metadata only) |
| `GET` | `/health/ready` | Public | Sync `200`/`503` | — | `{status, db, migrations, worker, model_availability:{status, active_count}}` (no secrets/paths) |
| `POST` | `/api/v1/auth/login` | Public (rate-limited) | Sync `200` | `{username, password}` | Sets session cookie (+ returns non-sensitive user profile & CSRF token; CLI mode optionally returns token); `401`, `429` |
| `POST` | `/api/v1/auth/logout` | Authenticated | Sync `204` | — | Revokes session hash in DB, clears cookie |
| `GET` | `/api/v1/auth/me` | Authenticated | Sync `200` | — | `{id, username, global_role, repo_scopes:[...]}` |
| `POST` | `/api/v1/repositories` | `user` (creates owner) | Async `202` | `{name, origin_url, origin_kind, default_ref, allow_parametric_training, license_id?}` | `{repository, job_id}`; rejects disallowed URLs/SSRF/transports (`400`/`422`) |
| `GET` | `/api/v1/repositories` | Authenticated (scoped) | Sync `200` | `?limit=&offset=&status=` | Paginated authorized repositories |
| `GET` | `/api/v1/repositories/{id}` | `viewer` | Sync `200` | — | Repo metadata, `ingestion_status`, `active_checkpoint_id`, `latest_snapshot_sha`, `404` |
| `DELETE` | `/api/v1/repositories/{id}` | `owner` / `admin` | Async `202` | `{confirm_name}` | `{job_id, deletion_note}` (explicitly notes retrieval deletion ≠ model unlearning) |
| `POST` | `/api/v1/repositories/{id}/sync` | `maintainer` | Async `202` | `{ref_or_sha, base_commit_sha?}` + `Idempotency-Key` | `{job_id, status:"queued"}`; rejects bad refs/limits (`400`/`409`) |
| `GET` | `/api/v1/repositories/{id}/snapshots` | `viewer` | Sync `200` | `?limit=&offset=&state=` | Paginated immutable commits, `first_parent_index`, `index_generation_id`, readiness |
| `GET` | `/api/v1/repositories/{id}/snapshots/{sha}/structure` | `viewer` | Sync `200` | `?parent_symbol_version_id=&limit=&offset=` | Lazy/paginated hierarchy tree (`module→class→method/function`), `parse_summary` |
| `GET` | `/api/v1/repositories/{id}/snapshots/{sha}/symbols/{symbol_version_id}` | `viewer` | Sync `200` | — | Version-bound metadata + inert UTF-8 source text (size-capped, default 64 KB), `blob_sha256`, `body_hash`, `start_line`, `end_line`, `commit_sha`; `404`/`409 HASH_MISMATCH` |
| `GET` | `/api/v1/repositories/{id}/diff` | `viewer` | Sync `200` | `?from=<sha>&to=<sha>&change_kind=&limit=&offset=` | Paginated structural diff (`added`/`modified`/`moved`/`renamed`/`deleted`/`ambiguous_match`) with old/new IDs & confidence |
| `POST` | `/api/v1/retrieval/query` | `viewer` | Sync `200` | `{repository_id, ref_or_sha, query, mode, top_k}` (`top_k` 1–50, `query` 1–2048 chars) | Pinned retrieval response (Section 3); `503 MODEL_UNAVAILABLE`, `503 MODEL_BUSY`, `409 SNAPSHOT_NOT_READY`, `400 UNSUPPORTED_MODE` |
| `GET` | `/api/v1/jobs` | Authenticated (scoped) | Sync `200` | `?repository_id=&job_type=&status=&limit=&offset=` | Paginated authorized jobs |
| `GET` | `/api/v1/jobs/{id}` | Job owner / repo `viewer` | Sync `200` | — | Durable state, `progress_pct`, `attempt`, timestamps, sanitized error, `artifact_refs` |
| `POST` | `/api/v1/jobs/{id}/cancel` | Job owner / `maintainer` | Sync `202` | — | Sets `cancel_requested=true`; returns updated job state (`409` if already terminal) |
| `POST` | `/api/v1/training/runs` | `maintainer` (opt-in repo) | Async `202` | `{repository_id, base_model_id, cutoff_commit_sha, mode, config_profile, seed}` | `{job_id}`; rejects if `allow_parametric_training=false` (`403 TRAINING_NOT_PERMITTED`) |
| `POST` | `/api/v1/training/consolidations` | `maintainer` (opt-in repo) | Async `202` | `{repository_id, base_checkpoint_id, cutoff_commit_sha, replay_ratio, seed}` | `{job_id}`; rejects incompatible base checkpoint (`409`) |
| `GET` | `/api/v1/models` | Authenticated (scoped) | Sync `200` | `?repository_id=&status=&limit=&offset=` | Checkpoint registry with hashes, cutoff SHA, tokenizer hash, compatibility, gate results |
| `POST` | `/api/v1/models/{id}/promote` | `admin` / `owner` | Sync `200` | `{repository_id, expected_current_checkpoint_id?}` | Atomic audited promotion; rejects if gate failed/incompatible (`409`) |
| `POST` | `/api/v1/models/{id}/rollback` | `admin` / `owner` | Sync `200` | `{repository_id, target_checkpoint_id}` | Atomic audited rollback after checksum verification (`409` if corrupt/incompatible) |
| `POST` | `/api/v1/evaluations` | `maintainer` | Async `202` | `{protocol_id, repository_id?, mode, checkpoint_id?, split, seeds}` | `{job_id}`; enforces frozen protocol allowlist |
| `GET` | `/api/v1/evaluations` | Authenticated (scoped) | Sync `200` | `?protocol_id=&split=&mode=&limit=&offset=` | Paginated run history (includes failed/incomplete runs) |
| `GET` | `/api/v1/evaluations/{id}` | Scoped `viewer` | Sync `200` | — | Real metrics, CIs, provenance hashes, hardware metadata, limitations note |

## 3. Retrieval Response Schema (Illustrative — No Fabricated Values)

```json
{
  "repository_id": "<uuid>",
  "resolved_commit_sha": "<40-char-full-sha>",
  "index_generation_id": "<uuid>",
  "mode": "stratum",
  "model_checkpoint_id": "<uuid-or-null-for-non-neural>",
  "latency_ms": null,
  "abstained": false,
  "abstention_reason": null,
  "rejected_count": 0,
  "trace": {
    "route": "fused",
    "dynamic_method": "versioned_bm25_structural",
    "dynamic_delta_symbols": null,
    "tokenizer_sha256": "<sha256-or-null>"
  },
  "results": [
    {
      "rank": 1,
      "symbol_version_id": "<sv_...>",
      "lineage_id": "<ln_...>",
      "qualified_address": "<path::qualified.symbol>",
      "file_path": "<posix-relative-path>",
      "start_line": null,
      "end_line": null,
      "content_hash": "<body_sha256>",
      "route": "parametric",
      "score": null,
      "score_type": "rrf_rank_fusion",
      "validation_status": "verified"
    }
  ]
}
```

Supported `mode` enum values: `bm25`, `dense`, `hybrid`, `dsi`, `zero_shot_structural`, `trained_stair`, `stratum`. Mode fallback is **prohibited**.

## 4. Frontend Screen → Backend Endpoint Mapping

| Screen / Route | Primary Endpoints Consumed | Critical UI/UX Requirements |
| --- | --- | --- |
| Login (`/login`) | `POST /api/v1/auth/login`, `GET /api/v1/auth/me` | Clear error messages, redirect on `401`, no hardcoded credentials. |
| Dashboard (`/`) | `GET /health/ready`, `GET /api/v1/repositories`, `GET /api/v1/jobs`, `GET /api/v1/models`, `GET /api/v1/evaluations` | Real counts, readiness badges (DB/worker/model separated), recent failures. |
| Repository Manager (`/repositories`) | `POST/GET/DELETE /api/v1/repositories`, `POST .../sync`, `GET /api/v1/jobs` | Register allowed origin, sync trigger with idempotency, failure detail, typed-name delete confirmation. |
| Snapshot Explorer (`/repositories/:id/snapshots`) | `GET .../snapshots`, `GET .../structure`, `GET .../diff` | Immutable commit selector, lazy tree, structural diff badges (`added`/`modified`/`moved`/`renamed`/`deleted`/`ambiguous_match`). |
| Retrieval Workspace (`/search`) | `POST /api/v1/retrieval/query`, `GET .../snapshots`, `GET /api/v1/models` | Explicit mode selector (no silent fallback), top-k, route/latency/checkpoint badge, abstention state, stale-query race guard (AbortController / TanStack Query key). |
| Evidence Viewer (panel / `/repositories/:id/snapshots/:sha/symbols/:svId`) | `GET .../symbols/{svId}` | Strictly read-only escaped `<pre><code>` text (zero `dangerouslySetInnerHTML`), exact file/line/hash/commit provenance. |
| Jobs Monitor (`/jobs`) | `GET /api/v1/jobs`, `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/cancel` | Bounded polling (stops on terminal state/unmount), sanitized error view, cancel action. |
| Model Management (`/models`) | `GET /api/v1/models`, `POST /api/v1/training/runs`, `POST /api/v1/training/consolidations`, `POST .../promote`, `POST .../rollback` | Compatibility metadata, gate status, role-gated promote/rollback with audit confirmation. |
| Benchmark Lab (`/evaluations`) | `POST/GET /api/v1/evaluations`, `GET /api/v1/evaluations/{id}` | Run approved protocol, compare real mode/commit metrics with CIs, display incomplete/failed runs transparently. |

## 5. Planned Phase 08 Acceptance Scenarios

### 5.1 Real Browser End-to-End Scenario (Playwright, No Mocks)
1. Boot full Compose smoke stack (`postgres`, `api`, `worker`, `web`) with real small-model demo checkpoint prepared.
2. Open `http://localhost:3000`, authenticate as seeded local test user (credentials generated by bootstrap script, never committed).
3. Register the deterministic fixture repo at **commit A** (`C0`), wait via UI polling for ingestion job `succeeded`.
4. Open Snapshot Explorer, verify nested/duplicate symbols exist and display exact line spans.
5. Open Retrieval Workspace, execute query in `trained_stair` and `stratum` modes; assert `abstained=false` or documented valid result, non-null `model_checkpoint_id`, `validation_status="verified"`, real latency.
6. Click top result to open Evidence Viewer; assert source text matches commit `C0` and hash.
7. Trigger sync to **commit B** (`C1`–`C3`), wait for `succeeded`. Verify diff shows additions, modifications, renames/moves, and deletions.
8. Query deleted symbol at commit B → assert NOT returned (excluded/abstained). Switch snapshot back to commit A → assert historical symbol IS still retrievable with commit A source evidence.
9. Launch an evaluation job in Benchmark Lab, wait for completion, inspect real metrics rendered from DB/artifact JSON.
10. Restart API, worker, and DB containers; reload browser and confirm session/data/evaluations persist without loss.

### 5.2 Clean Docker Startup Scenario
Target command (not yet implemented in Phase 00): `docker compose --profile smoke up --build -d` must bring up all 4 services, apply Alembic migrations cleanly, report `/health/ready` 200 with DB/worker ready and demo checkpoint loaded (or explicit `MODEL_UNAVAILABLE` if checkpoint step skipped), and pass `bash scripts/smoke_test.sh`.
