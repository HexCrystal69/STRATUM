# Phase 01 Closure Report — Runnable Platform Foundation

- **Phase 00 status:** **`PASS`** (confirmed intact 2026-12-25; `README.md` LF-normalized SHA-256 **matches** `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`, official Apache-2.0 `LICENSE` SHA-256 `cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30`).
- **Phase 01 status:** **`PASS`** *(Verified end-to-end on 2026-12-25 at `10:24–10:27 UTC` via user-authorized host execution of `scripts/verify_phase01_host.sh`. All 7 runtime verification steps passed with exit `0`, zero skips, zero failures, `88%` Python line coverage across core/API/worker, `2/2` live Playwright E2E viewports passing, and verified same-job + session persistence across controlled `api`/`worker`/`postgres` restart. Sanitized evidence: `artifacts/phase01_verification_report.txt` (gitignored).)*
- **Phase 02 readiness:** **`YES`** *(Do not start Phase 02 in this turn — awaiting next prompt.)*
- **Updated:** `2026-12-25`
- **Repository root:** `E:\STRATUM`
- **Git state:** Branch `master`, unborn HEAD (`0` commits; no commit or push performed without authorization).

---

## 1. Bugs Found & Fixed During Live Verification (2026-12-25)

1. **`apps/api/Dockerfile` & `apps/worker/Dockerfile`:** Added `--no-editable` to `uv sync --frozen --no-dev --no-editable --package ...` so first-party wheels (`stratum-core`, `stratum-api`, `stratum-worker`) install cleanly into `/app/.venv/lib/python3.11/site-packages/` instead of editable `.pth` links absent from the `runtime` stage (fixed `ModuleNotFoundError: No module named 'stratum_core'` in `migrate`).
2. **`scripts/verify_phase01_host.sh`:** Set cross-platform `NODE_PATH` (using `cygpath -w` on Windows Git Bash) so Playwright discovers `@playwright/test` from `tests/e2e/phase01.spec.ts` while keeping `README.md` §5's `tests/e2e/` directory intact.
3. **Host port note:** Host port `127.0.0.1:8000` was already bound by an unrelated Docker container (`agentic_ai_execution_engine_...-api-1`), so we left that container untouched and ran STRATUM's host API port mapping with `STRATUM_API_PORT=8001` (`127.0.0.1:8001->8000/tcp`). `web` remained on `127.0.0.1:3000->8080/tcp` and its internal nginx proxy connects directly to `http://api:8000`.
4. **Prior Prompt 01A fixes retained:** BOM-free UTF-8 `bootstrap.ps1`, job-history + repository checks in `smoke_phase01.{ps1,sh}`, mobile drawer + unique-row + repo + post-logout assertions in `tests/e2e/phase01.spec.ts`, and stale-heartbeat / rate-limit `429` / expired-session / running & queued cancel (`409`) tests in `tests/integration/test_foundation_pg.py`.

## 2. README Phase 01 Checklist (Final)

| # | Requirement | Status | Evidence |
| --- | --- | --- | --- |
| 1 | Monorepo scaffold (`pyproject.toml`, workspace, React/Vite/TS) | `VERIFIED` | `pyproject.toml`, `packages/core/`, `apps/{api,worker,web}/` |
| 2 | Locked Python/Node deps; lint, typecheck, unit, build scripts | `VERIFIED` | `uv.lock` (`Python 3.11.18`), `apps/web/package-lock.json`, Ruff/mypy/ESLint/tsc/Vitest/Vite all exit `0` |
| 3 | FastAPI `/api/v1`, config, request IDs, error envelope, `/health/live` & `/ready` | `VERIFIED` | `apps/api/`, `apps/web/openapi.json` (`OPENAPI_NO_DRIFT`), live `/health/ready` JSON in report |
| 4 | PostgreSQL + SQLAlchemy 2.x + initial Alembic migration | `VERIFIED` | `migrate` exited `0`, Alembic `current`/`heads` = `0001_phase01_foundation (head)` |
| 5 | Auth/CSRF/RBAC, durable PG job queue, worker leases/heartbeats | `VERIFIED` | **`18 passed, 0 failed, 0 skipped`** on real PG 16 (`88%` total coverage) |
| 6 | Frontend layout, login/logout, real health/repos/jobs UI | `VERIFIED` | Vitest (`3 passed`), prod build (`dist/`), live Playwright E2E (`2 passed`) |
| 7 | Same-origin proxy, `.env.example`, Dockerfiles, `compose.yaml` | `VERIFIED` | All 4 long-running containers healthy/running + `migrate` exited `0` |
| 8 | Reproducible setup docs, CI workflow, smoke scripts | `VERIFIED` *(local; hosted CI `NOT RUN`)* | `docs/deployment.md`, `docs/operations.md`, `.github/workflows/ci.yml`, `scripts/verify_phase01_host.sh` |
| 9 | Real DB migrations, auth, jobs & browser E2E proof | `VERIFIED` | `artifacts/phase01_verification_report.txt` (`OVERALL RESULT: PASS`) |

## 3. Observed Live Runtime Table (`2026-12-25T10:26Z`)

| Service | Image / Build | Observed Status | Port / URL | Health / Exit |
| --- | --- | --- | --- | --- |
| `postgres` | `postgres:16.6-alpine` | `Up` (`stratum-postgres-1`) | Internal `5432/tcp` (no host port) | **`healthy`** |
| `migrate` | `stratum-migrate` (Python 3.11-slim, non-root) | `Exited (0)` (`stratum-migrate-1`) | — | Alembic `0001_phase01_foundation (head)` + `admin` created |
| `api` | `stratum-api` (Python 3.11-slim, non-root) | `Up` (`stratum-api-1`) | `127.0.0.1:8001->8000/tcp` *(port 8000 in use by unrelated container)* | **`healthy`** |
| `worker` | `stratum-worker` (Python 3.11-slim, non-root) | `Up` (`stratum-worker-1`) | Internal only | `active_workers:1` heartbeat verified |
| `web` | `nginx-unprivileged:1.27-alpine` | `Up` (`stratum-web-1`) | `127.0.0.1:3000->8080/tcp` | **`healthy`** |
| **Model availability** | — | Not configured (Phase 01) | — | **`available: false, status: "not_configured"`** |

## 4. Verification Summary (Actual Executed Evidence)

Sanitized report: `artifacts/phase01_verification_report.txt` (gitignored, zero secrets printed).

| Check | Exit | Result |
| --- | --- | --- |
| Step 1 — Docker & Compose check | `0` | `Docker Compose version v5.8.1`, `ServerVersion: 29.10.2` |
| Step 2 — Secret-safe bootstrap & `docker compose config --quiet` | `0` | Existing `.env` preserved (UTF-8 no BOM); valid Compose YAML |
| Step 3 — Live 4-service Compose boot + `migrate` + Alembic | `0` | `migrate` `exited:0`; `alembic current`/`heads`: `0001_phase01_foundation (head)`; `/health/ready`: `ready`, `db=connected`, `worker=active_workers:1`, `model=not_configured` |
| Step 4 — Live API & worker smoke (`scripts/smoke_phase01.sh`) | `0` | `PHASE_01_SMOKE_PASS` (job `7d3f20cc-43da-4c06-9e2a-f7bbf3216f76` succeeded, `repos_total=0`, logout revoked `401`) |
| Step 5 — Full `pytest` + isolated ephemeral PG 16 (`--tmpfs`) | `0` | **`18 passed, 1 warning in 4.15s`**, **`0` failed, `0` skipped**, **`88%` total coverage** (`stratum_core/storage/models.py` 100%, `heartbeats.py` 100%, `repositories.py` 100%, `request_context.py` 100%, `dependencies.py` 96%, `sessions.py` 97%, `auth.py` 94%, `queue.py` 92%) |
| Step 6 — Live Playwright E2E (`desktop-chrome` + `mobile-chrome`) | `0` | **`2 passed (7.4s)`**, `0` skipped (login, readiness, repos DB check, diagnostic job, reload persistence, logout & `/jobs` redirect) |
| Step 7 — Controlled restart (`api`, `worker`, `postgres`) + same-job proof | `0` | Pre-restart job `0d49b738-97db-4978-a3fa-5826f6946589`: `succeeded` → recovered in `12s` → **same job ID & session persisted (`succeeded`, `db_ping_ok: true`, `alembic_revision: 0001_phase01_foundation`)** → logout `401` → post-recovery smoke job `bbda7715-81c3-4115-87c9-5b2e49477baa` `PHASE_01_SMOKE_PASS` |
| Prior Phase 01A local checks (unchanged code) | `0` | Ruff, mypy (`strict`, 37 files), `OPENAPI_NO_DRIFT`, ESLint, `tsc --noEmit`, Vitest (`3 passed`), Vite prod build |
| Hosted GitHub Actions CI | `NOT RUN` | `.github/workflows/ci.yml` present locally; no remote pushed |

## 5. Residual Notes & Warnings

- **1 benign deprecation warning** in pytest: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`
- **Lower coverage in `stratum_worker/main.py` (`40%`)** due to signal-handling loop lines not triggered by single-job `process_one_job` unit calls; live worker loop was exercised end-to-end by Steps 4, 6, and 7.
- **Unrelated host container on port `8000`:** Default `.env` port `8000` conflicts only if that unrelated container is running; `STRATUM_API_PORT=8001` avoids disturbing it.
- **Hosted CI:** Remains `NOT RUN` until a remote GitHub repository is configured and pushed.
- **Phase 01 stack currently running locally:** `postgres`, `api` (`127.0.0.1:8001`), `worker`, and `web` (`127.0.0.1:3000`) remain running with volume `stratum_stratum_pgdata` preserved (ephemeral `stratum_test_pg` was automatically removed). Stop safely anytime via `docker compose down` (without `-v`).
