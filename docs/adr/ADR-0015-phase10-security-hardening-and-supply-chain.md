# ADR-0015: Phase 10 Security Hardening, Container Least Privilege & Supply-Chain Policy

- **Status:** Accepted
- **Date:** 2026-12-27
- **Scope:** Phase 10 (`compose.yaml`, `nginx.conf`, FastAPI middleware, CSV export sanitization, evaluation idempotency, CycloneDX SBOM, `react-router-dom@7.18.8`, backup/restore drill, `.github/workflows/security.yml`)
- **Related:** [ADR-0004](ADR-0004-platform-stack-persistence-and-auth.md), [ADR-0007](ADR-0007-phase02-ingestion-policy-and-parser.md), [ADR-0008](ADR-0008-phase03-lineage-generations-and-ssrf-pinning.md), [ADR-0014](ADR-0014-phase09-final-benchmark-and-evaluation-plan.md), [threat-model.md](../threat-model.md)

## Context

Phase 09 closed with `PASS` (`240` persisted `evaluation_runs`: `120` prior + `120` `stratum_eval_v1_p09_final_v2`, `8` checkpoints; `B8` `cand-03` full-rebuild measurements tracked separately in `b8_full_rebuild_report.json`). Phase 10 audited the live platform against `T-01..T-15` and discovered concrete, actionable gaps:

1. **CSV formula-injection bypass:** `sanitize_csv_cell("  =HYPERLINK()")` missed formulas preceded by ASCII whitespace.
2. **Evaluation `Idempotency-Key` conflict gap:** Reusing an `Idempotency-Key` with a different payload returned the old job `200` instead of rejecting with `409 Conflict`.
3. **Production frontend `HIGH` CVE:** `npm audit --omit=dev` flagged `react-router` / `react-router-dom` `6.28.0` (`GHSA-wrjc-x8rr-h8h6` open redirect via backslash, `GHSA-x8j4-g9rr-8j87` ReDoS, plus two SSR advisories).
4. **Ruff Bandit `S101`:** One `assert` remained in `apps/worker/stratum_worker/handlers/evaluation.py:339`.
5. **Missing container/HTTP hardening directives:** `compose.yaml` lacked `no-new-privileges:true`, `cap_drop: ALL`, `mem_limit`, and `pids_limit`; FastAPI & nginx lacked `Permissions-Policy`, `Cross-Origin-Opener-Policy`, conditional `Strict-Transport-Security`, and explicit nginx `/api/` `Cache-Control: no-store`.

## Decisions

1. **Remediate all five real findings cleanly** without altering historical research artifacts, frozen Phase 09 results, or database migrations (`0008` preserved).
2. **Upgrade `react-router-dom` to `7.18.8`** (React 18 compatible), driving runtime `npm audit --omit=dev` to **`0` vulnerabilities**. Document `8` remaining **dev-only** advisories (`vitest`, `vite`, `jsdom`, `esbuild`, `parse5`, `tinypool`) transparently rather than claiming zero dev advisories.
3. **Enforce machine-checkable `34/34` OpenAPI operation authorization coverage** (`docs/security/route-authz-matrix.json`) tested on every CI/pytest run (`test_phase10_authz_and_hardening.py`).
4. **Maintain honest local-scanner reporting:** Execute locally available checks (`ruff --select S`, `npm audit`, CycloneDX 1.5 SBOM `466` components, license inventory, regex secret scan with synthetic sentinel self-test), add pinned `.github/workflows/security.yml`, and explicitly record unavailable host-binary scanners (`trivy`, `gitleaks`, `pip-audit`, `syft`, `grype`, `bandit`, `semgrep`, `osv-scanner`) as **`BLOCKED (not installed locally)`** rather than fabricating passes.
5. **Preserve Phase 09 `H4` caveat verbatim:** The `39.611 s` `B8` single-repo (`cand-03` `pluggy`) rebuild vs `21.932 s` 3-repo (`click+httpx+pluggy`) consolidation ratio is NOT an equal-scope comparison; frozen `H4` stays `NOT SUPPORTED` with zero post-hoc editing.

## Consequences

- **Positive:** Zero `HIGH`/`CRITICAL` runtime frontend advisories; zero `ruff --select S` findings; zero secret scan hits; full container capability drop & memory/PID bounds; verified live `pg_dump`/`pg_restore` drill; bounded load + CSRF + `429` throttle verified.
- **Residual Limitations:** External container/OS image scanning (`trivy`/`grype`) and Python PyPI CVE feed (`pip-audit`/`osv-scanner`) await installation or hosted GitHub Actions execution; dev-only JS test toolchain carries `8` documented advisories (not shipped in `nginx:1.27-alpine` runtime); local loopback HTTP remains dev-only (HTTPS + `STRATUM_COOKIE_SECURE=true` required outside loopback).
