# Phase 10 / 10A / 10B Final Report — Security, Reliability & Performance Hardening

- **Status:** **`PASS`** *(for the declared **local-first single-workstation loopback profile**; **zero** Critical vulnerabilities, **zero** fixable/blocking High vulnerabilities, **zero** secrets, **zero** npm advisories, **zero** WCAG 2 AA axe violations, live safe primary PostgreSQL `16.6 → 16.16` cutover verified with zero data loss, and original `stratum_stratum_pgdata` retained offline for rollback)*
- **Phase 11 Readiness:** **`YES`** *(Phase 11 **NOT STARTED**; no Git commit, push, or tag performed; non-loopback/public deployment remains unsupported without external TLS + distributed limits + kernel egress firewall)*
- **Date:** 2026-12-27 (IST)
- **Canonical Contract:** [README.md](../../README.md) (LF SHA-256 `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`, verified unchanged)
- **Evidence & Docs:** [phase10b_cve_disposition_matrix.json](../../artifacts/phase10b_cve_disposition_matrix.json), [phase10b_cutover_report.txt](../../artifacts/phase10b_cutover_report.txt), [phase10b_post_checks_report.txt](../../artifacts/phase10b_post_checks_report.txt), [phase10a_authz_coverage.json](../../artifacts/phase10a_authz_coverage.json), [phase10a_retrieval_load.json](../../artifacts/phase10a_retrieval_load.json), [phase10b_gpu_post_patch.json](../../artifacts/phase10b_gpu_post_patch.json), [threat-model.md](../threat-model.md), [ADR-0015](../adr/ADR-0015-phase10-security-hardening-and-supply-chain.md), [db/postgres/Dockerfile](../../db/postgres/Dockerfile)

---

## 1. Upstream CVE Remediation Summary (Before → After, Trivy `0.77.0` DB `2026-12-27T07:16:26Z`)

| Target / Image | Before | After | Key Change |
| --- | --- | --- | --- |
| **`stratum-postgres:16-hardened`** (`sha256:3c4e14f6601b...`, **`PostgreSQL 16.16`**) | `7` CRIT, `110` HIGH, `111` MED, `47` LOW (`16.6-alpine`); upstream `16-alpine`: `1` CRIT, `32` HIGH | **`0` CRIT, `0` HIGH, `0` MED, `0` LOW, `0` Secrets** (`1` `UNKNOWN` `krb5-libs`) | Pinned `postgres:16-alpine@sha256:e7642ac3e515...`, `apk upgrade` `busybox`/`ssl_client` → `1.38.0-r13`, replaced Go `1.24.6` `gosu` with pure-C `su-exec 0.3-r0`, flattened via `FROM scratch` |
| **`stratum-web:latest`** (`sha256:6f7990bd039d...`, **`nginx/1.31.11`**, Alpine `3.24.4`, `USER 101`) | `3` CRIT, `75` HIGH, `109` MED, `49` LOW (`nginxinc` `1.27-alpine`) | **`0` CRIT, `0` HIGH, `1` MED, `0` LOW, `0` Secrets** | Official `nginx/nginx-unprivileged:alpine`, explicit `USER 101`, `busybox 1.37.0-r35`, API-level CSP, WCAG `#0369a1` & `role="progressbar"` |
| **Host `.venv-ml`** (`58` pkgs) | `1` HIGH, `1` MED, `2` LOW (`setuptools 78.1.0`) | **`0` CRIT, `0` HIGH, `0` MED, `1` LOW, `0` Secrets** | Patched `setuptools` `78.1.0 → 84.2.1` (PyPI SHA-256 `ca140b45d5325a94...`); `torch 2.11.0+cu128` (`cuda=True`), `transformers`, `peft`, `safetensors` untouched |
| **`apps/web` `npm audit`** (`276` pkgs incl. `@axe-core/playwright`) | `8` pkg entries (`3` CRIT, `2` HIGH, `3` MOD) | **`0` vulnerabilities** (runtime & dev) | `react-router-dom@7.18.8`, `vitest@5.1.2`, `vite@7.3.8`, `@vitejs/plugin-react@5.2.0`, `jsdom@31.3.0` |
| **`stratum-api:latest` / `stratum-migrate:latest`** (`debian 13.8`) | `2` CRIT, `89` HIGH (+ `2` Python HIGH) | **`0` CRIT, `0` Python H+C**, `53` Debian `HIGH` (`fixable=0`) | `python:3.11-slim-trixie`, `apt-get upgrade -y`, removed unused system `pip`/`setuptools`/`wheel` |
| **`stratum-worker:latest`** (`debian 13.8`) | `2` CRIT, `104` HIGH (+ `2` Python HIGH) | **`0` CRIT, `0` Python H+C**, `81` Debian `HIGH` (`fixable=0`) | Same as API + `git`/`ca-certificates`; `git_reader.py` disables `submodule.recurse`, non-HTTPS, redirects, proxies |
| **Secrets & Misconfig** | `DS-0002 HIGH` (`apps/web/Dockerfile`) | **`0` Secrets**, **`0` High/Crit Misconfig** (`DS-0026 LOW` worker) | Trivy FS + all 4 images + `292`-file regex scan (`sentinel_ok=True`) |

### CVE Disposition Matrix Breakdown ([phase10b_cve_disposition_matrix.json](../../artifacts/phase10b_cve_disposition_matrix.json))
- **5 major remediated groups (`FIXED`):** `gosu` (30 Go CVEs incl. `CVE-2025-68121`), Alpine `busybox`/`ssl_client`, `.venv-ml` `setuptools`, `apps/web` runtime+dev npm packages, container system Python `jaraco.context`/`wheel`/`pip`/`setuptools`.
- **29 unique remaining Debian `13.8` `HIGH` (`fixable=0`, `0` Critical):**
  - **`27` `VERIFIED_NOT_REACHABLE_IN_DECLARED_PROFILE`** (verified via codebase audit: zero `sqlite3`, `xml`/`expat`, `tarfile`, `perl`, `dpkg`, `krb5`, `systemd-homed`, `ncurses` UI, `libacl` symlink helpers, `git merge`, `git fast-import`, `sftp`/`scp`; `util-linux` blocked by non-root UID `10001` + `cap_drop: [ALL]` + `no-new-privileges:true`; `submodule.recurse=false`).
  - **`2` `OPEN_MONITORED_NO_UPSTREAM_FIX`:** `CVE-2026-146838` (`glibc` `iconv`; Python uses internal UTF-8 codecs) and `CVE-2026-8458` (`libcurl` connection reuse; mitigated by per-fetch fresh subprocesses + non-expiring `curloptResolve`). Tracked for next Debian Trixie security release.
- **Low / Medium / Unknown Residuals:** `pytest 8.4.2` (`MED`, dev-only), `torch 2.11.0+cu128` (`LOW`, pinned for `sm_120`), `krb5-libs 1.22.4-r0` (`UNKNOWN`, no Kerberos), `DS-0026` (`LOW`, worker DB heartbeat).

---

## 2. Safe Primary PostgreSQL Cutover (`16.6 → 16.16`, Zero Data Loss)

Source log: [phase10b_cutover_report.txt](../../artifacts/phase10b_cutover_report.txt).
- **Before:** `postgres:16.6-alpine` (`sha256:1d04b9ba1d49...`), volume `stratum_stratum_pgdata` (**retained 100% offline & untouched for rollback**).
- **Preflight:** `ACTIVE_JOBS=0`, `ACTIVE_LEASES=0`.
- **Protected Consistent Backup:** `db_bytes=1,231,294` (`sha=3d5f5422f1f05be3`), `art_bytes=51,739` (`sha=4aa33d7e466281c4`), `capture_ms=4,343` (saved under gitignored `artifacts/protected_primary_backup_10b/`, mode `700`).
- **Isolated Rehearsal (`stratum-postgres:16-hardened`):** `REHEARSAL_POSTGRES_UID=70` (via `su-exec`), **`REHEARSAL_LOGICAL_DIFF_IDENTICAL=true`**, **`REHEARSAL_RESTART_OK=true`**.
- **Shadow Cutover (`stratum_stratum_pgdata_v1616`):** **`CUTOVER_DOWNTIME_SECONDS=118`**, **`REVOKED_STALE_SESSIONS=133`** (disclosed per runbook), **`PRIMARY_CUTOVER_LOGICAL_DIFF_IDENTICAL=true`**, **`AFTER_POSTGRES_UID=70`**.
- **Exact Preserved Logical Identity (`BEFORE == REHEARSAL == AFTER`):** `alembic=0008_phase08_evaluation_jobs`, `users=1`, `repositories=1`, `snapshots=1`, `jobs=73`, **`evaluation_runs_total=240`** (`prior=120`, `p09=120`, `md5=6ff884393810baf8bd4c69c02ecaadd3`), `metrics_count=28,760`, **`model_checkpoints=8`** (`md5=5c54ba44a638b524b6d40f637ea8aa02`), `dynamic_memory_revisions=1`, `audit_events=325`.
- **Health & Isolation:** `stratum-postgres-1` = **`PostgreSQL 16.16`** (`sha256:3c4e14f6601b...`), `api` `127.0.0.1:8001->8000`, `web` `127.0.0.1:3000->8080`, `smoke_test.sh` **`PASS`**, unrelated host port `8000` app untouched.

---

## 3. Accessibility, GPU Post-Patch, PG Integration & Retained Proof

- **Automated Accessibility (`@axe-core/playwright`, WCAG 2.0/2.1 A/AA):**
  - Caught & fixed 2 real issues: primary button contrast (`#0ea5e9` `2.77:1` → `#0369a1` `5.93:1` in [index.css](file:///E:/STRATUM/apps/web/src/index.css)) and missing `role="progressbar"` on `.progress-track` in [JobsPage.tsx](file:///E:/STRATUM/apps/web/src/features/jobs/JobsPage.tsx).
  - Final desktop + mobile scan (`task-3000`): **`0` critical, `0` serious, `0` moderate, `0` minor** across `/login`, `/`, `/repositories`, `/search`, `/models`, `/evaluations`, `/jobs`, and mobile `/`.
- **Frontend Static & Unit:** `eslint`, `tsc --noEmit`, `vitest v5.1.2` **`3/3 passed (2.62s)`**, `vite v7.3.8 build` PASS.
- **PG GPU Lease/CAS/Rollback on `stratum-postgres:16-hardened`:** `test_phase07_lifecycle_pg.py` **`1 passed (17.40s)`**.
- **Post-Patch RTX 5070 Ti GPU Regression (`setuptools 84.2.1`):** `GPU_INVALID_TOKEN_STATUS=401`, `b6_sha=5c85d21a6b0e` (`7,338.7 ms`), `p1_sha=d0518f0d3e85` (`5,365.4 ms`), `VRAM: 5,194 / 16,303 MiB`.
- **Retained Unchanged Phase 10A Proof:** `34/34` real PG OpenAPI authz (`missing=[]`), `8/8` PG integration files (`13/13`), `141` unit/contract/security pytest, `1` hostile-Git test, stale-lease fencing + `RETRY_EXHAUSTED` + tampered-artifact rejection, complete isolated DB+artifact+model+eval fresh restore+restart, bounded `bm25`/`stratum` load + concurrent `C0→C1` sync (`0` err/`0` viol).
- **Live Browser P1 + Mobile (`phase09_p1_and_mobile.spec.ts`):** desktop `P1` `C0→C3` passed on `stratum-postgres:16-hardened` (`task-2992`, `19.5s`); mobile `390×844` tap-through passed (`task-3000`, `2.2s`).
- **Residual Deployment Boundaries:** Local-only loopback HTTP profile; external TLS + `STRATUM_COOKIE_SECURE=true`, distributed rate limiting (login limiter is single-instance in-memory), kernel/firewall egress isolation, and `gitleaks` (supplemental to Trivy secret + 292-file regex) apply to any non-local deployment. Hosted CI `security.yml` = `NOT RUN` (unborn repo, no push).
