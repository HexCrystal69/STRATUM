# Phase 02 Closure Report — Secure Repository Ingestion and Structural Parsing

- **Phase 00 status:** **`PASS`** (confirmed intact; `README.md` LF-normalized SHA-256 **exact match**: `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`).
- **Phase 01 regression status:** **`PASS`** (`smoke_phase01.sh` `PHASE_01_SMOKE_PASS` at `0002_phase02_ingestion`; `test_foundation_pg.py` 3/3 passed; `phase01.spec.ts` desktop + mobile Playwright E2E 2/2 passed).
- **Phase 02 status:** **`PASS`** *(Verified end-to-end on 2026-12-25 via `STRATUM_API_PORT=8001 bash scripts/verify_phase02_host.sh` plus independent multi-module `pluggy` spot checks. **61/61** pytest tests passed with **86%** total coverage, **4/4** live Playwright E2E passed, forward migration `0001 -> 0002` succeeded preserving Phase 01 data, deterministic fixture `C0`/`C4` and licensed public sample `pytest-dev/pluggy` (`MIT`) ingested at exact immutable SHAs with SHA-256-verified source evidence.)*
- **Phase 03 readiness:** **`YES`** *(Do not start Phase 03 in this turn — awaiting next prompt.)*
- **Date:** `2026-12-25`
- **Repository root:** `E:\STRATUM`
- **Git state:** Branch `master`, unborn HEAD (`0` commits; no commit or push performed).

---

## 1. README Phase 02 Checklist (9/9 Verified)

| # | Requirement | Status | Evidence |
| --- | --- | --- | --- |
| 1 | Authorized Git origin registration & hardened acquisition with limits & safe ref resolution | `VERIFIED` | `packages/core/stratum_core/ingestion/{policy,limits,git_reader}.py`, `tests/unit/test_ingestion_policy.py` (38 tests incl. Hypothesis) |
| 2 | Read immutable commit contents without running code, submodules, hooks, LFS filters, or unsafe transports | `VERIFIED` | Bare `--no-checkout` acquisition, `core.hooksPath=/dev/null`, `filter.lfs.*=`, `submodule.recurse=false`, `http.followRedirects=false`, `tests/security/test_hardened_git_and_hostile.py` |
| 3 | Parser interface & Python Tree-sitter + stdlib `ast` implementation; track syntax errors & unsupported files | `VERIFIED` | `packages/core/stratum_core/ingestion/parsers/{base,python_parser}.py`, `tree-sitter==0.25.2`, `tree-sitter-python==0.25.0`, `tests/unit/test_python_parser.py` |
| 4 | Extract modules, classes, functions, methods, nested symbols, paths, ranges & content hashes | `VERIFIED` | `declaration_includes_decorators=True`, exact 1-based line & 0-based UTF-8 byte spans verified against raw blobs |
| 5 | Structural hierarchy & supported edges; collision-free deterministic IDs | `VERIFIED` | `contains` (`resolved=True`), `imports`/`inherits` (`resolved=False`), `#property_getter-1`/`#overload-1`/`#def-1`/`#def-2` disambiguation, `sv_` SHA-256 IDs |
| 6 | Safe dedup, path/Unicode validation, parse coverage & excluded files | `VERIFIED` | Content-addressed `ArtifactStore` (`<sha256[:2]>/<sha256>`), `validate_repo_relative_path`, explicit `parse_coverage_pct` & `counts_by_status` |
| 7 | Persist ingest jobs, progress & failures; staged atomic publication | `VERIFIED` | `db/migrations/versions/0002_phase02_ingestion.py`, `pipeline.py`, `apps/worker/stratum_worker/handlers/ingestion.py` |
| 8 | Deterministic multi-commit fixture & malformed/binary/large/hostile tests | `VERIFIED` | `scripts/generate_fixture.py`, `data/manifests/fixture_generated_v1.json`, `test_phase02_ingestion_pg.py`, `test_hardened_git_and_hostile.py` |
| 9 | Repository manager UI connected to real register/status/list/inspect endpoints | `VERIFIED` | `apps/web/src/features/repositories/RepositoriesPage.tsx`, `tests/e2e/phase02.spec.ts` (`desktop-chrome` + `mobile-chrome` passed) |

## 2. Key Files Created / Modified & Schema Migration

- **New ADR:** [docs/adr/ADR-0007-phase02-ingestion-policy-and-parser.md](../adr/ADR-0007-phase02-ingestion-policy-and-parser.md)
- **Migration (forward-only; `0001` untouched):** `db/migrations/versions/0002_phase02_ingestion.py` — extends `repositories`, widens `jobs.ck_jobs_job_type` to include `'ingest'`, creates `snapshots`, `snapshot_files`, `symbol_lineages`, `symbol_versions`, `structural_edges`. Current live head: **`0002_phase02_ingestion (head)`**.
- **Dependencies locked (`uv.lock`):** Added `tree-sitter==0.25.2`, `tree-sitter-python==0.25.0`, `hypothesis==6.179.0` (dev). Installed `git` (`2.39.5`) + `ca-certificates` in `apps/worker/Dockerfile`.
- **Core ingestion (`packages/core/stratum_core/ingestion/`):** `limits.py`, `policy.py`, `artifacts.py`, `git_reader.py`, `pipeline.py`, `parsers/{base,python_parser}.py`.
- **Worker & API:** `apps/worker/stratum_worker/handlers/ingestion.py`, updated `main.py` & `queue.py`, `apps/api/stratum_api/{schemas,routes}/repositories.py` (13 OpenAPI paths exported to `apps/web/openapi.json` → `schema.d.ts`).
- **Frontend:** Updated `apps/web/src/api/client.ts` & `apps/web/src/features/repositories/RepositoriesPage.tsx` (registration form, status/counts table, read-only hierarchy preview + escaped inert verified evidence viewer).
- **Compose (`compose.yaml`):** Added `stratum_artifacts` volume (`rw` on `worker`, `ro` on `api`), isolated `egress` network (only on `worker`), preserved `STRATUM_API_PORT=8001` & `stratum_pgdata` (untouched unrelated container on port `8000`).
- **Fixture & verification scripts:** `scripts/generate_fixture.py`, `data/manifests/fixture_generated_v1.json`, `scripts/verify_phase02_host.sh`, `tests/unit/{test_ingestion_policy,test_python_parser}.py`, `tests/security/test_hardened_git_and_hostile.py`, `tests/integration/test_phase02_ingestion_pg.py`, `tests/e2e/phase02.spec.ts`.

## 3. Bugs Caught & Fixed During Live Verification

1. **Windows read-only Git object cleanup (`WinError 5`):** Added `_force_remove_readonly` `onerror` callback to `shutil.rmtree` in both `scripts/generate_fixture.py` and `ArtifactStore.cleanup_job_staging`.
2. **Git `--` vs. `--end-of-options` bug:** `git rev-parse --verify -- FETCH_HEAD^{commit}`, `git cat-file`, `git show`, and `git ls-tree` failed when `--` preceded a revision/OID (`fatal: Needed a single revision`). Switched those revision/OID commands to `--end-of-options` in `git_reader.py` (keeping `--` before URL/ref in `git fetch`).
3. **OpenAPI strict field type in `RepositoriesPage.tsx`:** Passed explicit `allow_parametric_training: false` matching the generated OpenAPI schema.
4. **Windows Git Bash MSYS sandbox restriction:** `git fetch file://` spawns MSYS `sh.exe` (`0xC0000022`) inside the agent sandbox; executed cleanly via authorized host run (`scripts/verify_phase02_host.sh`) and Linux worker container.

## 4. Fixture Commits & Licensed Public Sample Results

### Deterministic Multi-Commit Fixture (`stratum-fixture-py`, verified reproducible across consecutive runs)
- `C0`: `0e73dbe4b51dc28748cba6f125284d17460396f8`
- `C1`: `dfe2eb27a7fda76e784d8154038c4a689263d0f0`
- `C2`: `e4cc9987ea1d0c2dd2978294884c62118f37d0f2`
- `C3`: `cd0fdcfd1433a5d761525e0913124cbca37c4306`
- `C4`: `4b0016e379e658c8aa7168c58bfd3343fc5bd3eb`

Independently asserted in `test_phase02_ingestion_pg.py`:
- `C0`: `TokenService.validate_token`, `#property_getter-1`, `#property_setter-1`, nested `make_validator.check`, `parse#overload-1`, `old_verify` (SHA-256 verified source text), `async fetch_record`.
- `C4`: `pkg/broken.py` (`partial`), `pkg/lfs_stub.py` (`excluded_lfs`), `pkg/assets/sample.bin` (`excluded_unsupported`), conditional duplicates `choose#def-1` & `choose#def-2`; `C0` snapshot remained immutable after `C4` ingestion.

### Licensed Public Sample (`pytest-dev/pluggy`, `MIT`)
- **Origin:** `https://github.com/pytest-dev/pluggy`
- **Pinned Commit SHA:** `0484f3b0ac17c056a1ddcb0edf1cde924146b63f`
- **Live IDs:** `repo_id=02632621-9dd4-495b-9631-d4f1676276ed`, `job_id=208ea5fd-7d7b-4b49-b47c-8d145fd61c51` (`succeeded`)
- **Parse summary:** `enumerated_files=88`, `eligible_python_files=36`, `parsed_files=36`, `partial_files=0`, `error_files=0`, `excluded_files=52` (`excluded_unsupported`), `symbol_count=1041`, **`parse_coverage_pct=100.0%`**, parser `tree_sitter_python_ast` `0.25.0-v1`.
- **Independent multi-module spot checks (all `hash_verified=True`):**
  - `src/pluggy/_hooks.py` (`module`, L1–47 — confirmed backward-compatibility re-export module)
  - `src/pluggy/_manager.py` (39 symbols: 1 module, 2 classes, 27 methods, 9 functions): `PluginManager` (class, L141–668, `class PluginManager:`), `PluginManager.register` (method, L183–260)
  - `src/pluggy/_caller.py::HookCaller` (class, L56–273, `class HookCaller:`)
  - `src/pluggy/_impl.py::HookImpl` (class, L25–83, `@final` — decorator-inclusive span verified!)
  - `src/pluggy/_execution.py::_multicall` (function, L89–197, `def _multicall(`)

## 5. Live Runtime Table (`2026-12-25T13:11Z`)

| Service | Image / Build | Status | Port / URL | Health / Exit |
| --- | --- | --- | --- | --- |
| `postgres` | `postgres:16.6-alpine` | `Up` | Internal `5432/tcp` | **`healthy`** |
| `migrate` | `stratum-migrate` | `Exited (0)` | — | Alembic **`0002_phase02_ingestion (head)`** |
| `api` | `stratum-api` (non-root, `artifacts:ro`) | `Up` | `127.0.0.1:8001->8000/tcp` | **`healthy`** |
| `worker` | `stratum-worker` (non-root, `git 2.39.5`, `egress` net) | `Up` | Internal only | `active_workers:1` |
| `web` | `nginx-unprivileged:1.27-alpine` | `Up` | `127.0.0.1:3000->8080/tcp` | **`healthy`** |
| **Model availability** | — | Not configured | — | **`available: false, status: "not_configured"`** |

## 6. Verification Summary & Residual Risks

Sanitized report: `artifacts/phase02_verification_report.txt` (gitignored, zero secrets).

| Check | Exit | Result |
| --- | --- | --- |
| `ruff check packages apps/api apps/worker tests scripts` | `0` | `All checks passed!` |
| `mypy` (`strict = true`) | `0` | `Success: no issues found in 47 source files` |
| `apps/web` ESLint / `tsc` / Vitest / `vite build` | `0` | `0` errors; Vitest `3 passed`; prod bundle built |
| `scripts/smoke_phase01.sh` regression | `0` | `PHASE_01_SMOKE_PASS` at `0002_phase02_ingestion` |
| Full `pytest` + isolated ephemeral PG 16 (`--tmpfs`) | `0` | **`61 passed, 1 warning in 19.81s`**, `0` failed, `0` skipped, **`86%` total coverage** |
| Live Playwright E2E (`phase01` + `phase02`, desktop + mobile) | `0` | **`4 passed (10.6s)`**, `0` skipped |
| Hosted GitHub Actions CI | `NOT RUN` | No remote repo pushed |

- **Residual security risks (documented honestly):** Application-layer SSRF checks (allowlist, disabled redirects, DNS public-IP check) do not replace kernel/firewall egress controls against DNS rebinding or compromised upstream binaries. Worker `git` runs non-root on an isolated `egress` network without access to host home dirs or Docker socket.
- **Preservation:** Unrelated host container on port `8000` untouched; existing `.env` and `stratum_stratum_pgdata` preserved; ephemeral `stratum_test_pg_p2` auto-removed.
- **Phase 03 readiness:** **`YES`**. Stopping at Phase 02 — no cross-commit lineage matching, rename/move detection, snapshot diff/sync, retrieval, or model training implemented.

---

## Inherited SSRF Remediation Addendum (Verified in Phase 03, `2026-12-25`)

- **Closed gap:** Application-layer pre-fetch DNS check alone left a TOCTOU DNS-rebinding window before libcurl connected.
- **Control added:** [ADR-0008](../adr/ADR-0008-phase03-lineage-generations-and-ssrf-pinning.md) — `is_disallowed_ip` now rejects RFC 6598 CGNAT (`100.64.0.0/10`) and IPv4-mapped IPv6 (`::ffff:127.0.0.1`, `::ffff:169.254.169.254`); `acquire_bare_repo` re-resolves DNS immediately before `git fetch` and pins validated IP(s) via Git 2.39+ `-c http.curloptResolve=+<host>:443:<ip>[,<ip>...]` with `http.sslVerify=true`, `http.followRedirects=false`, `http.proxy=`, `https.proxy=`, and `credential.helper=`.
- **Evidence:** `tests/unit/test_ssrf_pinning.py` (30 tests passed) + live `git 2.39.5` worker probe (`PINNED_HTTPS_FETCH_OK: host=github.com pinned_ip_count=1 sha=0484f3b0ac17c056a1ddcb0edf1cde924146b63f`) in `artifacts/phase03_verification_report.txt`.
- **Residual note:** Transport-level pinning does not claim kernel/firewall egress isolation or defense against a compromised OS/Git binary.
