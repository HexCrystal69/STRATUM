# Phase 11 — Release, Reproducibility, Documentation & Final Acceptance (`v1.0.0-rc.1`)

- **Status:** **`PASS`** (Local-First Single-Workstation Release Candidate `v1.0.0-rc.1`)
- **Date:** 2026-12-27
- **License:** Apache-2.0 (original STRATUM code & documentation; third-party repos, models, and dependencies retain their licenses — see [NOTICE](../../NOTICE))
- **Clean Checkout Substitute (Explicit User Decision):** *"Use only a clean source export; leave all Git history untouched."* All verification ran against a checksum-verified allowlisted source export (`STRATUM-v1.0.0-rc.1-source.zip`, `866` files) extracted into fresh directory `E:/STRATUM_rc1_clean`. **Zero** Git mutations (`init`/`add`/`commit`/`stage`/`tag`/`push`) were executed.
- **Deployment Boundary:** Local-first single-workstation loopback profile (`127.0.0.1`). Not certified as a hosted multi-tenant SaaS deployment.

---

## 1. Original Contract Preservation & Entry Integrity

- Verbatim Phase 00 master contract archived at [docs/specification/ORIGINAL_MASTER_README.md](../specification/ORIGINAL_MASTER_README.md):
  - **LF SHA-256:** `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf` (`match: true`)
- Public-facing release [README.md](../../README.md) links the archived original contract and preserves honest scientific verdicts, negative findings, and the local-only security boundary.
- All 4 canonical frozen digests verified (`match: true`) in `artifacts/phase11_reproduction/phase11_reproduction_report.json`.

---

## 2. Monitored Upstream Advisories (Authoritatively Verified)

| Advisory | Component | Status in Deployed Profile |
| --- | --- | --- |
| `CVE-2026-146838` | `glibc` (Debian 13.8, `fixable=0`, `HIGH`) | `NO_CP1255_CP1258_CHARMAPS` in `stratum-worker-1` (`C`, `C.utf8`, `POSIX`), `LANG=C.UTF-8` in `stratum-api-1`; `git_reader.py` forces `LC_ALL=C`. |
| `CVE-2026-8458` | `libcurl` (Debian 13.8, `fixable=0`, `HIGH`) | `git_reader.py` disables credentials/proxies (`credential.helper=`, **`http.emptyAuth=false`** added in Phase 11, `http.proxy=`, `https.proxy=`, `GIT_TERMINAL_PROMPT=0`) with fresh subprocess per fetch. |
| `CVE-2026-155441` | `krb5-libs 1.22.4-r0` (Alpine 3.24, Trivy `UNKNOWN` / NVD `9.9`) | `NO_KADMIND` and `NO_KRB5KDC` confirmed in both `stratum-postgres-1` and `stratum-worker-1`. |

- Refreshed CycloneDX 1.5 SBOM: `377` components (`sha=1e3a7790b2d51e17`); supplemental secret scan: **`301` files scanned, `0` secrets, positive sentinel verified**; OpenAPI routes classified: `34/34`.

---

## 3. Combined Test, Coverage, Static & Frontend Gates

- **Combined Python pytest (`scripts/run_phase11_combined_cov.sh`, isolated `stratum-postgres:16-hardened`):**
  - **`155 passed`, `0 failed`**, `exit 0` (`426.11 s`) across `tests/unit`, `tests/contract`, `tests/security` (incl. `http.emptyAuth=false` hostile Git test), and **all 8 PostgreSQL integration files**.
  - **Line coverage (all packages incl. torch-only `tiny_cpu_lm.py`):** **`84.97%` (`5,462 / 6,428`)**
  - **Line coverage (excl. torch-only `tiny_cpu_lm.py`):** **`87.04%` (`5,462 / 6,275`)**
  - **Branch coverage:** **`68.12%` (`1,173 / 1,722`)** · Combined line+branch: **`81.41%`**
- **Static & Security Analysis:** `mypy` strict (`83` source files) = **`0` errors**; `ruff check --select S packages/core apps/api apps/worker` = **`All checks passed!`**.
- **Frontend:** `vitest run` = **`3/3 passed`**; `tsc --noEmit` = **`0` errors**; `eslint .` = **`0` errors**; `npm audit` = **`0` vulnerabilities**.

---

## 4. Independent Research Reproduction (`scripts/reproduce_phase11_core.py`)

- Phase 09 raw inventory: **`120` raw JSONL + `120` `.summary.json` files** + separate `b8_full_rebuild_report.json` (`seeds = ["13", "1337", "42"]`).
- Published version violations across **ALL `120` raw JSONL files:** **`0`**.
- Exact parity confirmed on uncalibrated `test` (`n=81`) recomputation for `B1_bm25` (`0.4286 / 0.6032 / 0.4886`), `B2_dense` (`0.5079 / 0.6984 / 0.5901`), and `B3_hybrid` (`0.5079 / 0.6984 / 0.5926`).
- Fresh `B1_bm25` rerun from frozen `corpus.jsonl` + `queries.jsonl` matched stored summaries across all 3 splits (`val`, `test`, `test_unseen_repo`).
- Pre-registered verdicts preserved verbatim: `H1` **`SUPPORTED`**, `H2` **`NOT SUPPORTED`**, `H3` **`SUPPORTED`**, `H4` **`NOT SUPPORTED`** (scope caveat preserved). Multi-seed LoRA training was not redundantly rerun.

---

## 5. Clean Source-Export Independent Verification (`scripts/verify_release.sh`)

Full log: `artifacts/phase11_clean_export_report.txt` (**`VERIFY_RELEASE_STATUS=PASS`**, `exit 0`, `3m23s`).

| Step | Check | Result |
| :---: | --- | --- |
| `1/8` | `dist/release/SHA256SUMS.txt` | **`6/6 OK`** (LF line endings) |
| `2/8` | Extract `STRATUM-v1.0.0-rc.1-source.zip` → `E:/STRATUM_rc1_clean` | **`CLEAN_EXPORT_VERIFIED_FILES=866`**, zero `.git`/`.env`/backups |
| `3/8` | Fresh `.env` bootstrap + `scripts/generate_fixture.py` | **Exact `C0`–`C4` commit SHAs reproduced (`PASS`)** |
| `4/8` | Offline CPU fixture sidecar (`127.0.0.1:8096`) | Healthy (`cpu_fixture_only: true`) |
| `5/8` | Fresh 5-service Docker Compose build (`-p stratum-rc1`, empty DB) | **`PostgreSQL 16.16`**, **`RC1_POSTGRES_UID=70`**, `alembic=0008_phase08_evaluation_jobs`, `active_workers:1`, **`smoke_test.sh PASS`** |
| `6/8` | Offline install of `stratum_sdk` + `stratum_cli` wheels in fresh Python 3.11 venv | **`RC1_WHEEL_SDK_SMOKE=PASS`**, **`RC1_WHEEL_CLI_HELP=PASS`** |
| `7/8` | Live Playwright E2E (`--workers=1`) against clean export (`:3041`) | **`4 passed (38.5s)`**: `P1` `C0→C3` desktop (`19.6s`), mobile (`2.5s`), `axe-core` WCAG 2 AA desktop incl. **`/benchmarks`** (`13.1s`, **`0/0/0/0` across all 6 routes**), mobile (`2.1s`) |
| `8/8` | Restart persistence (`api`, `worker`, `postgres`) | **`RC1_RESTART_REPO_COUNT_BEFORE=1 AFTER=1`**, `/health/ready` green |

> **Verified clean-export archive vs. final doc-refresh delta:** The verified runtime run above extracted `STRATUM-v1.0.0-rc.1-source.zip` (`sha256=a8fdf68c92574a6a328bca8d75b8e88da23287290904b233a5a361c310423e78`). After verification passed, only documentation (`docs/setup.md`, `docs/phases/PHASE_11.md`, `docs/requirements-traceability.md`) and `scripts/verify_release.sh` were updated; **zero** runtime application source files changed. Final `dist/release/` checksums are recorded in `dist/release/SHA256SUMS.txt`.

---

## 6. Release Documentation Delivered

- [README.md](../../README.md) · [CHANGELOG.md](../../CHANGELOG.md) · [NOTICE](../../NOTICE) · [SECURITY.md](../../SECURITY.md)
- [docs/user-guide.md](../user-guide.md) · [docs/setup.md](../setup.md) · [docs/deployment.md](../deployment.md) · [docs/operations.md](../operations.md)
- [docs/technical-report.md](../technical-report.md) · [docs/reproducibility-report.md](../reproducibility-report.md) · [docs/research-results.md](../research-results.md)
- [docs/data-card.md](../data-card.md) · [docs/model-card.md](../model-card.md) · [models/README.md](../../models/README.md)
- [docs/specification/ORIGINAL_MASTER_README.md](../specification/ORIGINAL_MASTER_README.md)
- Release artifacts under `dist/release/`: `STRATUM-v1.0.0-rc.1-source.zip`, `source_manifest.json`, `wheels/stratum_sdk-0.1.0-py3-none-any.whl`, `wheels/stratum_cli-0.1.0-py3-none-any.whl`, `BUILD_PROVENANCE.json`, `RELEASE_NOTES.md`, `SHA256SUMS.txt`.

---

## 7. Suggested Future Git Commands (NOT EXECUTED)

```bash
# Review working tree before staging anything
git status

# Once reviewed and approved by the maintainer:
# git add <reviewed-paths>
# git commit -m "Release STRATUM v1.0.0-rc.1"
# git tag -a v1.0.0-rc.1 -m "STRATUM v1.0.0-rc.1 (local-first release candidate)"
```

---

## 8. Phase 11A Final Acceptance Evidence Closure Addendum (2026-12-28 IST)

> **No rebuild loop:** All runtime, test, and verification evidence below was executed against the frozen release archive `dist/release/STRATUM-v1.0.0-rc.1-source.zip` (**`873` files, `8,873,738` bytes, `sha256=3b10b63d5515b42e5f62ec9b76edbb483a3e1453a012fc052423d1515bc1ec69`**). This section and the matching traceability note are **report-only documentation updates** kept outside the frozen runtime archive.

### A. First-Party Coverage (Exact Denominators & Scopes)

- **Python (`scripts/run_phase11_combined_cov.sh`, `stratum-postgres:16-hardened`, `exit 0`):**
  - **`160 passed`, `0 failed`**, `403.53 s` (`tests/unit` incl. new `test_phase11a_critical_paths.py` covering Argon2id, checkpoint SHA/compatibility, promotion gates/transitions + `tests/contract` + `tests/security` + all 8 PG integration files).
  - Line coverage (exact original denominator incl. torch-only `tiny_cpu_lm.py`, **zero new exclusions**): **`5,477 / 6,428 = 85.21%`** (**PASS `>= 85%`**).
  - Branch coverage: **`1,183 / 1,722 = 68.70%`** · Combined line+branch: **`81.72%`**.
  - `test_preserved_historical_manifests_and_readme_intact` caught and fixed to verify archived `docs/specification/ORIGINAL_MASTER_README.md` (`b1702f3c...`) and confirm `README.md` links it.
- **Frontend (`apps/web`, pinned `@vitest/coverage-v8@5.1.2`, `npm audit = 0`, `exit 0`):**
  - Frozen critical first-party scope: `src/api/client.ts`, `src/features/auth/AuthContext.tsx`, `src/components/ErrorAlert.tsx`, `src/components/StatusBadge.tsx`, `src/App.tsx` (excludes only generated `schema.d.ts`, test harness, and CSS; large page TSX files are covered by live Playwright E2E + `@axe-core/playwright`).
  - **`9 passed`, `0 failed`** (`App.test.tsx` + `critical_logic.test.tsx`): **`145 / 145 = 100.00%` lines** (**PASS `>= 80%`**), **`160 / 160 = 100.00%` statements**, **`78 / 92 = 84.78%` branches**.
  - `tsc --noEmit`: `0` errors · `eslint .`: `0` errors · `vite build`: `0` errors (`dist/assets/index-BCdK0xhG.js`, `310.98 kB`).

### B. Full 120-Run Raw Recomputation & Fresh `seed=42` GPU Rerun

- **Full 120-run raw audit** (`scripts/reproduce_phase11a_full.py --part-a` → `artifacts/phase11a_reproduction/full_120_recomputation.json`):
  - **`120 / 120`** raw JSONL SHA-256 matches · **`57 / 57`** calibrated summary matches · **`0`** published version violations across all `120` raw JSONL files.
  - **`108 / 120`** uncalibrated summary matches. **Transparent discrepancy documented:** all `12` mismatches are solely in raw `B4_dsi_*` (`val`/`test`) `.summary.json` `metrics_uncalibrated` fields (`cal_diffs` = `{}` on all 12; `docs/research-results.md` already reported the true recomputed values from raw JSONL). Frozen raw files were **not** mutated.
  - Historical `v1`/`v2`/`v3` manifest SHA-256s verified intact (`eff7ba0d...`, `2f9c9a23...`, `ae43e07c...`); separate `B8` 3-seed report SHA-256 `a22a29673518a035a88f29cf8f0d82b963b2ff0c79eeee49f9c393bbec27d002` (`cand-03` `pluggy`, `13`: `51.171 s`, `42`: `34.877 s`, `1337`: `32.784 s`, mean `39.611 s`).
  - `H1`–`H4` exact parity: `H1` `50.617 pp` (`CI95 [30.864, 70.37]`, exact McNemar match `true`, **`SUPPORTED`**); `H2` `25.0 pp` vs `2.778 pp` (**`NOT SUPPORTED`**); `H3` `0` pub viol vs `0.864198` raw top-1 invalid (**`SUPPORTED`**); `H4` `dyn=0.002324 s`, 3-repo `consol=21.932 s` vs single-repo `B8` `39.611 s` (**`NOT SUPPORTED`**, caveat preserved).
- **Predeclared bounded fresh `seed=42` GPU inference rerun** (`rerun_matrix_seed42.json` saved first → `fresh_inference_rerun_seed42.json`, `exit 0`, `5m18s`, zero retraining):
  - **`0.0` exact diff** across ALL `13` arm/split checks (`B2_dense` `val`/`test`/`unseen`, `B3_hybrid` `val`/`test`/`unseen`, `B6_trained_stair` `test`/`unseen`, `B7_naive_matched` `test`/`unseen`, `A2_P1_param` `test`/`unseen`, `A5_no_trie_diag` `test`) with **`0` published version violations**. (Note: `A5` `raw_inv=0.1802` is the beam-5-level `QueryOutcome` fraction; per-query top-1 raw invalid rate reported in `docs/research-results.md` is `0.864`.)

### C. Final Clean-Export CPU & GPU Acceptance Runs (Archive `3b10b63d...`)

- **CPU full acceptance** (`scripts/verify_release_11a_full.sh` → `artifacts/phase11a_clean_export_report.txt`, **`VERIFY_RELEASE_11A_STATUS=PASS`**, `exit 0`, `3m07s`):
  - `SHA256SUMS.txt` `6/6 OK` · `CLEAN_EXPORT_VERIFIED_FILES=873` · `RC1A_FIXTURE_SHAS=PASS` · `RC1A_POSTGRES_UID=70` · `smoke_test.sh PASS`.
  - Playwright **`4 passed (33.1s)`**: `P1` `C0→C3` desktop (`18.6s`), mobile (`2.3s`), `@axe-core/playwright` WCAG 2 AA desktop incl. `/benchmarks` (`10.1s`, **`0/0/0/0` across all 6 routes**), mobile (`1.5s`).
  - Installed wheels (`stratum-sdk`, `stratum-cli`): **`RC1A_TRAINED_STAIR_OK results=5`** · **`RC1A_PROMOTE_ROLLBACK_OK epochs=1->2->3`** · **`RC1A_EVAL_AND_CSV_OK job_id=e886e24c-0325-4e8e-bd05-4794079276d7 eval_id=718e5066-ea84-4e08-9ef6-9d5c894050b1 rows=14`** (formula-safe header).
  - Exact restart persistence + fresh post-restart job: **`RC1A_EXACT_RESTART_AND_POST_JOB_OK repo_id=542196be-8ee4-4b51-a928-b90872c792aa eval_id=718e5066-ea84-4e08-9ef6-9d5c894050b1 epoch=3 post_job_id=3c0a4b15-4c4b-49a9-888e-e9a69458227d`**.
  - Bounded negative test (corrupted `SHA256SUMS.txt`): **`RC1A_NEGATIVE_CHECKSUM_TEST_FAIL_CLOSED=PASS`**.
- **Isolated RTX 5070 Ti GPU clean export** (`scripts/verify_release_11a_gpu.sh` → `artifacts/phase11a_gpu_clean_export_report.txt`, **`VERIFY_RELEASE_11A_GPU_STATUS=PASS`**, `exit 0`, `1m30s`, zero primary DB mounts):
  - `GPU_SIDECAR_INVALID_TOKEN_HTTP=401`
  - `GPU_CLEAN_EXPORT_API_B6_OK mode=trained_stair results=5 ms=4499.224`
  - `GPU_CLEAN_EXPORT_ADAPTER=b6_stair_v3_seed42 sha=5c85d21a6b0e results=5 ms=1180.746`
  - `GPU_CLEAN_EXPORT_ADAPTER=p07_p1_selective_seed42 sha=d0518f0d3e85 results=5 ms=1362.334`

### D. Raw Trivy Counts & Primary Logical Digests

- **Trivy `0.77.0` (`VulnerabilityDB` `UpdatedAt=2026-12-27T07:16:26Z`):**
  - `trivy_image_postgres_hardened.json` (`sha256:b18250bdc6e4d0d5`): `{'UNKNOWN': 1}`, `secrets=0`, `misconf=0`.
  - `trivy_image_web_final.json` (`sha256:5c2b75766d2f77f6`): `{'MEDIUM': 1}`, `secrets=0`, `misconf=0`.
  - `trivy_image_api.json` (`sha256:95797062a8555795` / scanned `d890e8d4430157ec`): `{'HIGH': 53, 'MEDIUM': 83, 'LOW': 68, 'UNKNOWN': 29}`, `CRITICAL=0`, `secrets=0`, `misconf=0`.
  - `trivy_image_worker.json` (`sha256:6a2143d1bc2f810e` / scanned `02e7dc341b44e2e5`): `{'HIGH': 81, 'MEDIUM': 177, 'LOW': 138, 'UNKNOWN': 29}`, `CRITICAL=0`, `secrets=0`, `misconf=0`.
  - `trivy_venv_ml_after.json`: `{'LOW': 1}`, `secrets=0`. `npm audit`: `0` total vulnerabilities (incl. `@vitest/coverage-v8@5.1.2`).
  - Unique Debian 13.8 `fixable=0` `HIGH` advisories across `api`/`worker`: `29` (`27` verified non-reachable + `2` monitored: `CVE-2026-146838`, `CVE-2026-8458`). Alpine `krb5-libs` `CVE-2026-155441` (`UNKNOWN`/`kadmind` absent).
  - *Note:* Re-running `verify_release*.sh` refreshed local tag digests for `stratum-postgres:16-hardened` (`sha256:1cde0384...`) and `stratum-web:latest` (`sha256:6f7990bd...`) using identical cached Dockerfile layers.
- **Primary DB logical digests verified verbatim:** `eval_total=240` (`md5=6ff884393810baf8bd4c69c02ecaadd3`), `ckpts=8` (`ckpt_md5_key_sha=5c54ba44a638b524b6d40f637ea8aa02`), `metrics=28,760`, `jobs=73`, `repos=1`, `snaps=1`, `dyn_revs=1`, `audits=328`.
- **Hosted CI status:** **`NOT RUN`** (no remote configured; local CI-equivalent checks all verified).
