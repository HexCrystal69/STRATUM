# Phase 03 Closure Report — Versioned Indexing and Symbol Lineage

- **Phase 00 status:** **`PASS`** (confirmed intact; `README.md` LF-normalized SHA-256 **exact match**: `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`).
- **Phase 01 regression status:** **`PASS`** (`PHASE_01_SMOKE_PASS` at `0003_phase03_versioned_indexing`, job `8125a727-881e-49ac-bf4e-a8e79c33753c`, `repos_total=1`; `test_foundation_pg.py` 3/3; `phase01.spec.ts` desktop + mobile 2/2).
- **Phase 02 regression & inherited SSRF closure:** **`PASS`** (`pluggy` backfilled intact as `generation_seq=1` with `1,041` active symbols; `phase02.spec.ts` desktop + mobile 2/2; live `http.curloptResolve` pinned HTTPS fetch verified inside `git 2.39.5` worker container against `github.com`).
- **Phase 03 status:** **`PASS`** *(Verified end-to-end on `2026-12-25T14:19Z` via `STRATUM_API_PORT=8001 bash scripts/verify_phase03_host.sh`: **`100/100`** pytest passed with **`88%` total line coverage**, **`6/6`** primary-stack Playwright E2E passed, **`2/2`** isolated `C0→C4` fixture Playwright E2E passed across desktop & mobile, and controlled restart persistence passed.)*
- **Phase 04 readiness:** **`YES`** *(Stopped at Phase 03 — no dataset generation, BM25/dense/hybrid baselines, model training, or generative retrieval implemented.)*
- **Date:** `2026-12-25`
- **Repository root:** `E:\STRATUM`
- **Git state:** Branch `master`, unborn HEAD (`0` commits; no commit or push performed).

---

## 1. README Phase 03 Checklist (8/8 Verified)

| # | Requirement | Status | Evidence |
| --- | --- | --- | --- |
| 1 | Immutable snapshots, commit ancestry, and selected first-parent history | `VERIFIED` | `verify_first_parent_ancestry` in `packages/core/stratum_core/ingestion/git_reader.py`, `snapshots.first_parent_sha`/`first_parent_index`/`is_on_first_parent_chain`, branch rejection test in `test_phase03_versioned_pg.py` |
| 2 | Separate stable lineage identity from commit-specific symbol version and address | `VERIFIED` | `packages/core/stratum_core/structure/identifiers.py`, `0003_phase03_versioned_indexing.py` backfill preserving exact Phase 02 `sv_` & `ln_` IDs |
| 3 | Additions, modifications, moves, renames, deletions; conservative matching with explicit ambiguities | `VERIFIED` | `packages/core/stratum_core/structure/{hierarchy,lineage}.py`, `tests/unit/test_lineage_and_diff.py` (6 tests incl. fuzzy margin, reordered duplicates, partial→`indeterminate`, shuffled order independence) |
| 4 | Version-bound structural trie inputs & active-symbol sets; preserve historical membership | `VERIFIED` | `index_generations` (`manifest_sha256`, `manifest_artifact_sha256`), `build_generation_manifest` stored via `ArtifactStore.put_json_manifest` |
| 5 | Staged incremental sync, generation pinning, transactional CAS publication, idempotency & recovery | `VERIFIED` | `packages/core/stratum_core/structure/incremental.py`, `apps/worker/stratum_worker/handlers/sync.py`, fault-injection tests (`before_publish`, `after_publish`) & `RESTART_PERSISTENCE_OK` |
| 6 | Authorized snapshot, structure, symbol evidence, and diff endpoints with pagination | `VERIFIED` | `apps/api/stratum_api/routes/repositories.py` (16 OpenAPI paths → `apps/web/src/api/generated/schema.d.ts`), cross-user `404` & reverse/stale `409` tests |
| 7 | Snapshot explorer and real diff display | `VERIFIED` | `apps/web/src/features/snapshots/SnapshotExplorerPage.tsx`, `RepositoriesPage.tsx`, `tests/e2e/phase03.spec.ts` (`desktop-chrome` + `mobile-chrome` passed on both `pluggy` and `C0→C4` fixture) |
| 8 | Test duplicate names, nested functions, rename/delete, branching constraints, re-ingestion & interrupted publication | `VERIFIED` | `100/100` pytest (`88%` total cov) + `8/8` live Playwright E2E runs (`0` skipped) |

## 2. Inherited SSRF Security Closure (`T-01`)

- **Remediation implemented:**
  - `is_disallowed_ip` in `packages/core/stratum_core/ingestion/policy.py` rejects non-global, private, loopback, link-local/metadata (`169.254.169.254`), CGNAT (`100.64.0.0/10`), multicast, reserved, unspecified, and **IPv4-mapped IPv6** (`::ffff:127.0.0.1`, `::ffff:169.254.169.254`) addresses.
  - `format_curlopt_resolve` validates port `443`, canonical lowercase host, and rejects empty or mixed safe+unsafe DNS responses fail-closed.
  - `acquire_bare_repo` re-resolves DNS right before `git fetch` and pins libcurl via `-c http.curloptResolve=+<host>:443:<ip>[,<ip>...]` with `-c http.sslVerify=true`, `-c http.followRedirects=false`, `-c http.proxy=`, `-c https.proxy=`, `-c credential.helper=`, and isolated env.
  - **Phase 04 correction addendum (`2026-12-25`):** Removed the leading `+` prefix from `format_curlopt_resolve` because libcurl documents `+HOST:PORT:IP` as an *expiring* cache entry that permits DNS fallback after expiry. Format is now non-expiring per-process `HOST:PORT:IP[,IP...]`. Re-verified in `test_ssrf_pinning.py` and live `git 2.39.5` worker probe.
  - **Fixture `safe.directory` isolation (bug caught in live Linux worker container):** Bind-mounted `./data/fixtures/stratum-fixture-py` triggered Git 2.39.5 `dubious ownership` inside non-root worker container; fixed with an ephemeral job-scoped `GIT_CONFIG_GLOBAL` file written strictly inside `.staging/<job_id>/` referencing **only** the resolved fixture path and its `.git` subdir (never `*`, never used for HTTPS origins, cleaned up in `finally`).
- **Verification:**
  - `tests/unit/test_ssrf_pinning.py`: **30 parametrized/unit assertions passed** (IPv4/IPv6/CGNAT/IPv4-mapped/mixed DNS/no-subprocess-on-rejection/flags).
  - Live `git 2.39.5` worker probe: `PINNED_HTTPS_FETCH_OK: host=github.com pinned_ip_count=1 sha=0484f3b0ac17c056a1ddcb0edf1cde924146b63f`.
- **Honest residual boundary:** Transport-level pinning closes the application DNS-rebinding TOCTOU window while preserving TLS hostname/cert verification. It does **not** replace host/kernel egress firewalling or defend against a compromised OS/Git binary.

## 3. Migration, Schema, API & Frontend Summary

- **ADR:** [ADR-0008-phase03-lineage-generations-and-ssrf-pinning.md](../adr/ADR-0008-phase03-lineage-generations-and-ssrf-pinning.md)
- **Forward-only migration (`0001` & `0002` untouched):** [0003_phase03_versioned_indexing.py](../../db/migrations/versions/0003_phase03_versioned_indexing.py)
  - Extends `snapshots` (`first_parent_sha`, `first_parent_index`, `is_on_first_parent_chain`, `base_snapshot_id`), `symbol_lineages` (`origin_rule`, `lineage_status`), `symbol_versions` (`normalized_ast_hash`, `normalized_ast_nodes`, `normalized_tokens_json`, `docstring_stripped_hash`), `repositories` (`current_generation_id`, `anchor_snapshot_id`).
  - Widens `jobs.ck_jobs_job_type` to `('platform_diagnostic', 'ingest', 'sync')`.
  - Creates `index_generations` and `changes`.
  - Backfills existing Phase 02 ready snapshots (`generation_seq=1`, `state='published'`) **without altering** any existing `sv_`, `ln_`, `blob_sha256`, `body_hash`, or `qualified_address`.
- **OpenAPI / Types:** Exported **16 paths** to `apps/web/openapi.json` → `apps/web/src/api/generated/schema.d.ts` (added `POST /api/v1/repositories/{repo_id}/sync`, `GET /api/v1/repositories/{repo_id}/snapshots`, `GET /api/v1/repositories/{repo_id}/diff`; enhanced `/structure` with `roots_only` + `parent_symbol_version_id` + `has_children`, and `/symbols/{id}` with `generation_id`/`generation_seq`/`normalized_ast_hash`).
- **Frontend:** Added [SnapshotExplorerPage.tsx](../../apps/web/src/features/snapshots/SnapshotExplorerPage.tsx) (`/repositories/:repoId/snapshots`) with incremental sync form, snapshot history table (`current` vs `historical`), lazy collapsible hierarchy tree, escaped inert SHA-256-verified source viewer, and filterable structural diff table with `Old`/`New` evidence buttons.

## 4. Fixture Chronology, Expected vs. Observed Changes & Incremental Reuse

### Deterministic Fixture (`stratum-fixture-py`, verified across consecutive runs)
- `C0`: `0e73dbe4b51dc28748cba6f125284d17460396f8` (gen `#1`, `fp:0`, `23` active symbols, **`0 reused / 8 reparsed`**)
- `C1`: `dfe2eb27a7fda76e784d8154038c4a689263d0f0` (gen `#2`, `fp:1`, `26` active symbols, **`7 reused / 2 reparsed`**)
- `C2`: `e4cc9987ea1d0c2dd2978294884c62118f37d0f2` (gen `#3`, `fp:2`, `26` active symbols, **`7 reused / 2 reparsed`**)
- `C3`: `cd0fdcfd1433a5d761525e0913124cbca37c4306` (gen `#4`, `fp:3`, `24` active symbols, **`7 reused / 1 reparsed`**)
- `C4`: `4b0016e379e658c8aa7168c58bfd3343fc5bd3eb` (gen `#5`, `fp:4`, `29` active symbols, **`8 reused / 3 reparsed`**)

| Transition | Expected (`fixture_spec_v1.yaml`) | Observed | Lineage / Rule |
| --- | --- | --- | --- |
| `C0 → C1` | Add `pkg/billing/invoice.py`, `compute_total`, `apply_tax`; modify `TokenService.validate_token` | Exact match (`added`: 3, `modified`: `validate_token` + enclosing `TokenService` & `tokens.py`) | `exact_addr_kind` (`lineage_preserved=True`); `reused_bytes=815`, `reparsed_bytes=827` |
| `C1 → C2` | Move `digest_bytes` (`pkg/utils/hash.py` → `pkg/security/crypto.py`); rename `refresh_token` → `rotate_token` | Exact match (`moved`: `digest_bytes`; `renamed`: `refresh_token` → `rotate_token`)* | `unique_norm_ast` (`lineage_preserved=True`; own-name masked CST) |
| `C2 → C3` | Delete `old_verify`; conservative `ambiguous_match` on `noop_a`/`noop_b` ↔ `stub_x`/`stub_y` | Exact match (`deleted`: 2 incl. `legacy.py` & `old_verify`; `ambiguous_match`: 4; `modified`: 1; `unchanged`: 21) | `unmatched_old` / `ambiguous_trivial_body` (`lineage_preserved=False`, fresh `ln_` IDs) |
| `C3 → C4` | Malformed `pkg/broken.py` (`partial`), binary `sample.bin`, `lfs_stub.py`, dup `choose#def-1`/`#def-2` | Exact match (`partial` does not abort snapshot; `choose#def-1`/`#def-2` disambiguated; `old_verify` remains absent at `C3`/`C4` and exact/verified at `C0`) | Partial-file absence emits `indeterminate`, not `deleted` (unit-verified) |

*\*Note on `C1→C2` rename rule:* `scripts/generate_fixture.py` kept `refresh_token`'s body identical except for the method name, so with own-name masking `unique_norm_ast` linked it deterministically (`lineage_preserved=True`). The Pass 4 fuzzy rule (`Jaccard >= 0.85, margin >= 0.15`, plus near-tie → `ambiguous_match`) is independently verified in `tests/unit/test_lineage_and_diff.py::test_fuzzy_margin_preserves_unique_rename_and_rejects_near_tie`.

## 5. Live Stack, Licensed Sample Preservation & Restart Persistence

| Service | Status | Port / URL | Health / Exit |
| --- | --- | --- | --- |
| `postgres` (`postgres:16.6-alpine`) | `Up` | Internal `5432/tcp` | **`healthy`** |
| `migrate` (`stratum-migrate`) | `Exited (0)` | — | **`0003_phase03_versioned_indexing (head)`** |
| `api` (`stratum-api`, `artifacts:ro`) | `Up` | `127.0.0.1:8001->8000/tcp` | **`healthy`** |
| `worker` (`stratum-worker`, `git 2.39.5`, `egress` net) | `Up` | Internal only | `active_workers:1` |
| `web` (`nginx-unprivileged:1.27-alpine`) | `Up` | `127.0.0.1:3000->8080/tcp` | **`healthy`** |
| **Model availability** | Not configured | — | **`available: false, status: "not_configured"`** |

- **Preserved `pytest-dev/pluggy` (`MIT`, `0484f3b0ac17c056a1ddcb0edf1cde924146b63f`):** `repo_id=02632621-9dd4-495b-9631-d4f1676276ed`, `generation_seq=1`, `active_symbol_count=1041`, `manifest_sha256=2ce326e182cdcc31ead48c4f5ff8ffe2e78b665473745660637bbfd69c13c6dc`.
- **Isolated `stratum_p3_e2e` restart persistence:** After restarting `api`, `worker`, and `postgres`, exact published state survived: `repo=d04e6ced-bfc3-4519-acfe-0936b40aeaa9 state=4b0016e379e658c8aa7168c58bfd3343fc5bd3eb:5:1b2c938d75bfd26cb1d52edd2b54e74950efa18225baebcbaf39b172c3b0c15d`. Temporary project `stratum_p3_e2e` and ephemeral `stratum_test_pg_p3` cleaned up automatically.

## 6. Verification Results

Sanitized report: `artifacts/phase03_verification_report.txt` (gitignored, zero secrets).

| Check | Exit | Result |
| --- | --- | --- |
| `ruff check packages apps/api apps/worker tests scripts` | `0` | `All checks passed!` |
| `mypy` (`strict = true`) | `0` | `Success: no issues found in 53 source files` |
| `apps/web` ESLint / `tsc --noEmit` / Vitest / `vite build` | `0` | `0` errors; Vitest `3 passed`; prod bundle built |
| `STRATUM_API_PORT=8001 bash scripts/verify_phase03_host.sh` | `0` | **`PHASE_03_HOST_VERIFY_PASS`** |
| `scripts/smoke_phase01.sh` regression | `0` | `PHASE_01_SMOKE_PASS` (job `8125a727-881e-49ac-bf4e-a8e79c33753c`, `repos_total=1`) |
| Full `pytest` + isolated ephemeral PG 16 (`--tmpfs`) | `0` | **`100 passed, 1 warning in 20.79s`**, `0` failed, `0` skipped, **`88%` total coverage** *(warning: benign `StarletteDeprecationWarning: httpx`)* |
| Primary-stack Playwright E2E (`phase01` + `phase02` + `phase03` `pluggy`, desktop + mobile) | `0` | **`6 passed (6.7s)`**, `0` skipped |
| Isolated `C0→C4` fixture Playwright E2E (`desktop-chrome` + `mobile-chrome`) | `0` | **`1 passed (21.6s)`** + **`1 passed (19.0s)`**, `0` skipped |
| Hosted GitHub Actions CI | `NOT RUN` | No remote repo pushed |

## 7. Bugs Caught & Fixed During Phase 03 Verification

1. **Test FK setup in fault-injection test:** Inserted real `Job` rows for synthetic fault-injection syncs (`index_generations.sync_job_id` FK correctly rejected missing job IDs).
2. **Docker Compose shell env precedence:** Explicitly scoped `STRATUM_API_PORT=8002 STRATUM_WEB_PORT=3001` on `stratum_p3_e2e` commands so the shell's `STRATUM_API_PORT=8001` did not collide.
3. **Stale temp volume on retry:** Cleared only the temporary `stratum_p3_e2e` project before `up --build -d` in Step 7 (primary `stratum_stratum_pgdata` untouched).
4. **Linux container Git 2.39.5 `safe.directory` propagation:** Added ephemeral job-scoped `GIT_CONFIG_GLOBAL` containing only the server-resolved fixture path & `.git` subdir (never `*`, never for HTTPS).
5. **Playwright locators:** Scoped `ambiguous_match` assertion to `tbody` (avoiding hidden `<option>` inside filter `<select>`) and handled already-`Selected` `C0` button state while verifying `Old` evidence `hash_verified=true` + `def old_verify`.

## 8. Residual Risks, Preservation & Next Phase

- **Residual security risks:** Transport-level `http.curloptResolve` closes DNS-rebinding TOCTOU; host/kernel firewall egress isolation and compromised-binary defense remain out of scope for app-layer controls.
- **Preservation:** Unrelated host container on port `8000` untouched; existing `.env`, `stratum_stratum_pgdata`, `stratum_stratum_artifacts`, and `pluggy` data preserved.
- **Phase 04 readiness:** **`YES`**. Stopping at Phase 03 — awaiting the next prompt before starting Phase 04 (dataset construction & retrieval baselines).
