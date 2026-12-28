# Security Policy (`v1.0.0-rc.1`)

> **Deployment scope:** STRATUM `v1.0.0-rc.1` is a **local-first single-workstation loopback release candidate** (`127.0.0.1` only). It is **not** certified as a public-internet multi-tenant SaaS service.

## Supported Versions

| Version | Status | Notes |
| --- | --- | --- |
| `v1.0.0-rc.1` | Active release candidate | Local-first loopback profile (`postgres:16-hardened`, `web`, `api`, `worker`, optional loopback ML sidecar) |
| `< 1.0.0` (Phase 00–10 intermediates) | Unsupported | Superseded by `v1.0.0-rc.1` |

## Reporting a Vulnerability

Do **not** open a public issue containing exploit payloads, credentials, tokens, or private repository content. Report security issues privately to the maintainer (Prayas Kar) with:
- Affected version/component/file path.
- Minimal reproduction using synthetic fixtures.
- Impact assessment (confidentiality, integrity, availability, version consistency, or authz scope).

No SLA or bug-bounty guarantee is provided for this research release candidate.

## Verified Security Controls (Phase 10A/10B/11)

- **Authentication & Authorization:** Argon2id password hashing, opaque HttpOnly session cookies, CSRF header enforcement, login rate limiting (`429`), and **`34/34` real PostgreSQL OpenAPI allow/deny authorization tests** (`artifacts/phase10a_authz_coverage.json`).
- **Inert Repository Ingestion:** Public HTTPS host allowlist, non-expiring per-fetch curl DNS pinning (`http.curloptResolve`), TLS verification enabled, redirects/proxies/hooks/filters/submodules disabled, `GIT_TERMINAL_PROMPT=0`, `credential.helper=`, **`http.emptyAuth=false`**, `LC_ALL=C`, and exact 40-hex commit verification. Imported code is never executed.
- **Version-Consistent Retrieval:** Server-side verification of repository scope, snapshot commit, generation ID, active membership, and SHA-256 source hashes; `0` published version violations across all `120` Phase 09 raw JSONL runs and live tests.
- **Safe Model Loading:** `safetensors` only, pinned upstream revisions, SHA-256 checks, `trust_remote_code=False`, `local_files_only=True`, authenticated loopback ML sidecar (`401` on invalid token).
- **Container & Supply-Chain Hardening:**
  - `stratum-postgres:16-hardened` (`PostgreSQL 16.16`, `UID 70` via `su-exec`, flattened `FROM scratch`): Trivy `0.77.0` = `0` CRIT/HIGH/MED/LOW/Secrets (`1` `UNKNOWN`).
  - `stratum-web` (`nginx-unprivileged:alpine`, `USER 101`, CSP headers): Trivy `0.77.0` = `0` CRIT/HIGH/LOW/Secrets (`1` `MEDIUM`); `npm audit` = `0` vulnerabilities.
  - `.venv-ml` (`setuptools 84.2.1`): Trivy `0.77.0` = `0` CRIT/HIGH/MED/Secrets (`1` `LOW`).
  - Supplemental secret scan (`301` files): `0` secrets (positive sentinel verified).
- **Input/Export Safety:** CSV formula-injection neutralization (including whitespace prefixes), idempotency-key conflict `409`, structured JSON log redaction.

## Monitored Upstream Advisories (No Upstream Fix Available as of 2026-12-27)

| Advisory | Package | Severity | Exposure & Mitigation in Declared Profile |
| --- | --- | --- | --- |
| `CVE-2026-146838` | `glibc` (Debian 13.8, `fixable=0`) | `HIGH` | Triggered only in `CP1255` (`yi_US`) / `CP1258` iconv charmaps. Confirmed absent in `stratum-worker-1` (`C`, `C.utf8`, `POSIX`; `NO_CP1255_CP1258_CHARMAPS`) and `stratum-api-1` (`LANG=C.UTF-8`); `git_reader.py` forces `LC_ALL=C`. |
| `CVE-2026-8458` | `libcurl` (Debian 13.8, `fixable=0`) | `HIGH` | HTTP Negotiate (`CURLOPT_SERVICE_NAME`) connection reuse. `git_reader.py` disables credentials/proxies (`credential.helper=`, `http.emptyAuth=false`, `http.proxy=`, `https.proxy=`, `GIT_TERMINAL_PROMPT=0`) and runs a fresh subprocess per fetch. |
| `CVE-2026-155441` | `krb5-libs 1.22.4-r0` (Alpine 3.24) | `UNKNOWN` (Trivy) / `9.9` (NVD `kadmind`) | Affects `kadmind` (`kpasswd` port `464`). Confirmed `NO_KADMIND` and `NO_KRB5KDC` in both `stratum-postgres-1` and `stratum-worker-1`. |

Full disposition matrix: `artifacts/phase10b_cve_disposition_matrix.json`.
