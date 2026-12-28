# STRATUM Threat Model and Security Controls

> **Status:** Updated at Phase 10B (**`PASS`** for local-first single-workstation loopback profile; `0` Critical, `0` fixable/blocking High, `0` secrets, `0` npm vulns, `0` axe WCAG 2 AA violations, safe primary PostgreSQL `16.6 → 16.16` cutover complete). Security controls reduce known risks; they do not guarantee an invulnerable system. See [PHASE_10.md](phases/PHASE_10.md) and [phase10b_cve_disposition_matrix.json](../artifacts/phase10b_cve_disposition_matrix.json).

## 1. Protected Assets

1. **Repository source code & Git history** (including authorized private repos in future local use).
2. **Database integrity & snapshot provenance** (immutable commits, lineages, `index_generations`, `audit_events`).
3. **Model checkpoints, adapters & training data** (private-repo-trained adapters must not leak across repository namespaces).
4. **Credentials & session tokens** (DB passwords, session signing/opaque tokens, admin accounts).
5. **Host / container runtime** (filesystem, network, GPU VRAM/compute, CPU/RAM).
6. **Research integrity** (frozen test splits, raw metrics, honest mode attribution).

## 2. Actors & Trust Boundaries

- **Actors:** Unauthenticated external/local caller; authenticated `viewer`; `maintainer`; `owner`/`admin`; malicious repository author (controls Git repo contents, filenames, symlinks, comments, docstrings, `.gitattributes`/hooks/submodules); untrusted third-party model/dataset publisher.
- **Trust Boundaries:**
  - `TB1` Browser / CLI / SDK ↔ Reverse Proxy / FastAPI API
  - `TB2` FastAPI API ↔ PostgreSQL & Artifact Store
  - `TB3` Background Worker ↔ External Git Origin (network egress)
  - `TB4` Background Worker ↔ Untrusted Repository Content (inert data only!)
  - `TB5` Serving Engine ↔ Model Checkpoint / Tokenizer Artifacts & Generated Output

## 3. Threat Register

| ID | Surface / Threat | Severity | Planned Control (Defense-in-Depth) | Required Test (Phase 02/10) | Release Gate |
| --- | --- | --- | --- | --- | --- |
| `T-01` | **SSRF & malicious redirects** via repo `origin_url` (loopback, `169.254.169.254`, RFC1918, CGNAT, IPv4-mapped IPv6, DNS rebinding) | Critical | Strict URL parser; HTTPS allowlist (or gated dev-only `local_fixture`); re-resolve DNS right before `git fetch`, reject any private/loopback/link-local/metadata/CGNAT/IPv4-mapped IP (incl. mixed responses); pin libcurl via Git 2.39+ non-expiring per-process `http.curloptResolve=<host>:443:<ips>` (no leading `+`) with `http.sslVerify=true`, `http.followRedirects=false`, `http.proxy=`, `https.proxy=`. *(Kernel/firewall egress isolation remains residual defense-in-depth.)* | `tests/unit/test_ssrf_pinning.py` (31 tests) + live `PINNED_HTTPS_FETCH_OK` in `git 2.39.5` | Passed (Phase 03 + Phase 04 pin fix) |
| `T-02` | **Unsafe Git transports, hooks, filters, submodules, embedded creds** | Critical | Argument arrays only (no `shell=True`), `--` separator before URLs/refs; hardened `GIT_CONFIG_NOSYSTEM=1`, `protocol.allow=never` except `https` (or `local_fixture`), `core.hooksPath=/dev/null`, `filter.lfs.smudge=`, `submodule.recurse=false`; reject embedded `user:pass@` URLs and leading `-` refs. | `tests/security/test_hardened_git_and_hostile.py` (`1 passed`) + `test_ingestion_policy.py` | Passed (Ph 02/10) |
| `T-03` | **Path traversal, symlink escape & archive abuse** | High | Reject absolute paths, `..` segments, NUL bytes, Windows drive letters, symlinks pointing outside repo root; read Git tree/blobs directly via `git cat-file`/safe extraction without following links; normalize POSIX paths before DB write. | `tests/security/test_hardened_git_and_hostile.py` + `test_ingestion_policy.py` | Passed (Ph 02/10) |
| `T-04` | **Code execution of imported repository** | Critical | Never import, `exec`, `eval`, compile, run pytest, or invoke setup.py on repo files. Parse strictly with Tree-sitter + stdlib `ast.parse` (pure syntax). Non-root worker (`stratum`), `no-new-privileges:true`, `cap_drop: [ALL]`, `mem_limit: 2g`, `pids_limit: 256`. | `test_hardened_git_and_hostile.py` + `ruff --select S` (`0`) + live container inspect | Passed (Ph 02/10) |
| `T-05` | **SQL / Command injection** | Critical | SQLAlchemy parameterized ORM queries only; zero string-interpolated SQL; subprocess calls use argument arrays with `shell=False` and validated refs/paths; CSV export strips `" \t\r\n"` before formula-prefix sanitization (fixed Ph 10). | `ruff --select S` (`0`) + `test_phase10_authz_and_hardening.py` (`7/7`) | Passed (Ph 10) |
| `T-06` | **XSS & unsafe HTML/Markdown rendering** | High | React auto-escaped `<pre><code>` for all source evidence; no `dangerouslySetInnerHTML`; `react-router-dom@7.18.8` (`0` runtime npm vulns); CSP (`default-src 'self'`), `nosniff`, `DENY`, `Permissions-Policy`, `COOP`, `no-store` on `/api/`. | Live header check + `npm audit --omit=dev` (`0`) + Playwright E2E (`2/2`) | Passed (Ph 10) |
| `T-07` | **CSRF & session fixation/hijacking** | High | `HttpOnly`, `SameSite=Lax`, conditional `Secure` (`HSTS` when enabled) opaque session cookie + custom CSRF header check; Argon2id hashing; SHA-256 session hash at rest; login rate limiting (`429`); session revocation on logout (`401`). | `phase10_load_report.json`: CSRF `403`, throttle `[401×5, 429]`, post-logout `401` | Passed (Ph 10) |
| `T-08` | **Authorization bypass / IDOR / BOLA** | Critical | Fail-closed repo membership check on **every** route; `Idempotency-Key` `409` fixed across evaluations, training runs, consolidations & diagnostics; `34/34` OpenAPI ops tested allow+deny on real PG. | `tests/integration/test_phase10a_authz_and_faults_pg.py` + `artifacts/phase10a_authz_coverage.json` (`34/34`, `missing=[]`) | Passed (Ph 10A) |
| `T-09` | **Cross-tenant parametric/dynamic memory leakage** | Critical | Private repository checkpoints & `dynamic_memory` rows are strictly keyed by `model_namespace_id` (unique per private repo/tenant). Never share a private-repo LoRA adapter across repositories. | Phase 06/07 isolated PG & dynamic memory isolation tests | Passed (Ph 06/07) |
| `T-10` | **Prompt injection in imported source/docstrings/comments** | High | Treat all repo text as untrusted data; model outputs **only** identifier token sequences constrained by snapshot trie; model has zero tools, DB access, or network egress; post-validator enforces auth/snapshot/hash. | Constrained trie decoding & `H3` (`0` published violations, Ph 05/09) | Passed (Ph 05/09) |
| `T-11` | **Untrusted / malicious model weights & pickle RCE** | Critical | Load adapters exclusively as `safetensors`; pin Hugging Face repo ID + commit revision SHA; verify SHA-256 checksums before load; set `trust_remote_code=False`; reject `.pkl`/`.pickle` payloads. | Checkpoint integrity & registry tests (Ph 05/07/08) | Passed (Ph 05–08) |
| `T-12` | **Resource exhaustion / DoS** (zip bombs, huge repos, deep AST, query floods, GPU starvation) | High | Hard limits on clone size, file count, single file size, `top_k ≤ 50`, `query ≤ 2048 chars`, rate limits, single-slot GPU lease, container `mem_limit` (`api=1g`, `worker=2g`, `web=256m`) & `pids_limit` (`256`/`256`/`128`). | `phase10_load_report.json` (`c1/c2/c4/c8`, `0` errors) + container inspect | Passed (Ph 10; GPU lease reused Ph 07–09) |
| `T-13` | **Credential & private source leakage in logs/errors/exports** | High | Structured JSON logging with centralized redaction filter; sanitized errors; `.gitignore` blocks `.env`, `data/generated/`, `artifacts/`, weights; Trivy `0.77.0` secret scan (`fs` + 4 images) + 292-file regex scan (`0` findings, sentinel `True`). | `artifacts/phase10a_scans/trivy_*.json`, `artifacts/phase10_secret_scan.json` | Passed (Trivy `0.77.0` Ph 10A) |
| `T-14` | **Job/artifact ownership & partial publication corruption** | High | Job endpoints check `owner_id` / repo membership; artifacts written to `.staging/<job_id>/` + fsync + SHA-256 + atomic rename before DB publish; checksum check on read. | Interrupted-publication recovery (Ph 03) + `route-authz-matrix.json` | Passed (Ph 03/10) |
| `T-15` | **Backup / rollback & deletion misconception** | Medium | Documented runbook; complete DB (`122,574 B`) + artifacts (`7,216 B`) backup (`614 ms`), tampered-manifest reject, fresh isolated restore (`82,964 ms`), live `C0`/`C3` P1 query, outsider `404`, eval CSV, new job & restart; stale-lease fencing & rollback verified. | `artifacts/phase10a_verification_report.txt`, `artifacts/phase10a_authz_coverage.json` | Passed (Ph 10A) |

## 4. Residual Risks & Non-Goals

- **No absolute security guarantee:** Static/dynamic checks reduce risk but cannot prove absence of zero-days in upstream dependencies (PyTorch, Transformers, FastAPI, PostgreSQL, nginx, Docker, OS kernel).
- **Pretrained model weights:** Even with `safetensors` and `trust_remote_code=False`, third-party pretrained weights may contain latent memorization of public code or subtle biases.
- **Deletion vs. unlearning:** Purging a deleted symbol from active indexes prevents retrieval at new snapshots; purging a repository deletes its repo-scoped adapter and blobs, but any previously exported checkpoint or backup outside the runtime still requires manual disposition.
- **Local HTTP in development:** `http://localhost:3000` is unencrypted for local workstation convenience only; non-local deployment requires TLS termination (HTTPS) and `Secure` cookies.
