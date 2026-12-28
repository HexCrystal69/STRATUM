# ADR-0007: Phase 02 Secure Ingestion Policy, Parser Stack & Minimal Evidence API

- **Status:** Accepted (Phase 02 implementation)
- **Date:** 2026-12-25
- **Related:** [docs/api.md](../api.md); [docs/threat-model.md](../threat-model.md); [docs/algorithms.md](../algorithms.md); [data/manifests/candidate_repositories.yaml](../../data/manifests/candidate_repositories.yaml)

## Context

Phase 02 must acquire authorized Git repositories as strictly inert objects, parse Python structure deterministically with verifiable byte/line geometry, persist immutable snapshots transactionally, and verify both a synthetic multi-commit fixture and at least one permissively licensed public Python repository — without introducing Phase 03 diff/lineage/sync or generic arbitrary URL fetching.

## Decision

1. **Strict Origin Allowlist (No Arbitrary URL Fetching):**
   - Default `origin_kind = "https_allowlisted"` accepts **only** exact normalized canonical HTTPS URLs (no userinfo, query, fragment, custom port, or redirects) matching the Phase 00 licensed manifest allowlist (`pallets/click`, `encode/httpx`, `pytest-dev/pluggy`, `pallets/itsdangerous`, `python-attrs/attrs`).
   - Exact **40-character lowercase hexadecimal Git SHA-1** commit hashes are required by default; safe ref names (`refs/heads/...`, `refs/tags/...`, branch/tag without leading `-` or revspec operators) are allowed only when resolved once to a verified commit SHA before ingestion.
2. **Trusted Dev/Test-Only Fixture Mechanism:**
   - `origin_kind = "local_fixture"` is gated behind `STRATUM_ALLOW_LOCAL_FIXTURE_INGEST=true` (default **`false`** in `production` and off unless explicitly enabled). It accepts **only** the logical identifier `"stratum-fixture-py"` resolved server-side to `STRATUM_FIXTURES_DIR/stratum-fixture-py` — never an arbitrary client-supplied filesystem path or `file://` URL.
3. **Hardened Bare Git Object Acquisition:**
   - No checkout/worktree, no hooks (`core.hooksPath=/dev/null`), no LFS/smudge filters, no submodules (`submodule.recurse=false`), no redirects (`http.followRedirects=false`), no system/global config (`GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`), no prompts (`GIT_TERMINAL_PROMPT=0`), argument arrays only (`shell=False`), `--` separator before URL/ref, bounded timeouts and object/byte quotas, NUL-delimited `ls-tree -r -l -z` + `cat-file --batch`.
   - **SSRF residual risk disclosure:** DNS pre-check + allowlist + disabled redirects mitigate application-layer SSRF, **not** kernel-level egress bypass against a compromised DNS resolver or upstream Git binary. True hard egress isolation requires host/network firewalling (documented in `docs/threat-model.md`).
4. **Python Parser Responsibility Split:**
   - **Tree-sitter (`tree-sitter-python`)** extracts concrete syntax tree nodes, exact UTF-8 byte offsets `[start_byte, end_byte)`, 1-based inclusive line spans, decorators, async/nested definitions, and error-tolerant partial parses for broken syntax files.
   - **Python stdlib `ast.parse`** cross-checks syntax validity (distinguishing clean `parsed` vs. `partial` syntax-error files) without executing code.
   - **Span convention:** `declaration_includes_decorators = true` (decorators precede and belong to the symbol's exact evidence span).
5. **Minimal Read-Only Phase 02 Structure & Evidence Endpoints:**
   - Added `GET /api/v1/repositories/{id}/snapshots/{commit_sha}/structure` (paginated) and `GET /api/v1/repositories/{id}/snapshots/{commit_sha}/symbols/{symbol_version_id}` (size-capped 64 KB, SHA-256 verified inert UTF-8 text) strictly to verify Phase 02 ingestion from the real UI/API. Full cross-commit sync, diff, rename lineage, and snapshot explorer remain **Phase 03**.
