# Changelog

All notable changes to STRATUM are recorded here. This project follows semantic versioning.

## `v1.0.0-rc.1` — 2026-12-27 (Local-First Single-Workstation Release Candidate)

> **Scope:** Local-first loopback release candidate (`127.0.0.1` only). Not a hosted multi-tenant SaaS deployment. All Git history remains untouched per user instruction; clean-export verification uses a checksum-verified source export rather than a literal `git clone`.

### Added
- **Phase 00 (Specification & Research Design):** Archived canonical master contract at `docs/specification/ORIGINAL_MASTER_README.md` (LF SHA-256 `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`), Apache-2.0 `LICENSE`, ADRs `0001`–`0005`, frozen protocol `experiments/protocols/stratum_eval_v1.yaml`, threat model, and literature review.
- **Phase 01 (Platform Foundation):** Monorepo (`packages/core`, `apps/api`, `apps/worker`, `apps/web`), Python `3.11.18` (`uv.lock`), React 18 / TypeScript / Vite (`package-lock.json`), FastAPI `/api/v1` with Argon2id auth, opaque sessions, CSRF protection, durable PostgreSQL job queue with worker leases, Alembic `0001`, Docker Compose stack, and Playwright E2E.
- **Phase 02 (Secure Ingestion & Structural Parsing):** Hardened bare-object Git acquisition (public HTTPS allowlist, no hooks/filters/submodules/exec, DNS validation, size/time limits), Python Tree-sitter + AST structural parser, synthetic fixture `stratum-fixture-py` (`C0`–`C4`), live `pytest-dev/pluggy` import, migration `0002`, and Repositories UI.
- **Phase 03 (Versioned Indexing & Symbol Lineage):** Immutable snapshots, verified first-parent chain, separated `symbol_version_id` / `lineage_id` / `qualified_address`, conservative structural diff, atomic staged generation publish, non-expiring per-fetch curl DNS pinning, migration `0003`, and Snapshot Explorer UI.
- **Phase 04 (Datasets & Baselines):** Diagnostic benchmarks `v1`–`v3` (`v3` signed 20-row human review: 19 ACCEPT / 1 REJECT), common retrieval interface, B1 BM25, B2 Dense (`BAAI/bge-small-en-v1.5` / FAISS), B3 Hybrid RRF, B4 DSI, B5 zero-shot structural, optional authenticated ML sidecar, and Search UI.
- **Phase 05 (Trained STAIR Retriever & Constrained Decoding):** Pinned `Qwen2.5-Coder-1.5B-Instruct` BF16 LoRA (`sm_120`, RTX 5070 Ti) with structure-conditioned training, masked target loss, snapshot-scoped prefix trie, constrained beam top-k decoding (`0` published violations), offline CPU `TinyCharCausalLM` (`317K` params, Apache-2.0) fixture demo, and migration `0005`.
- **Phase 06 (Version-Scoped Dynamic Memory):** Persistent dynamic index keyed by `(repo, namespace, symbol_version_id, valid_from/to)`, incremental `C0→C4` delta indexing with rebuild equivalence, fixed RRF routing prototype, and migration `0006`.
- **Phase 07 (Adaptive Routing, Selective Consolidation & Lifecycle):** Validation-calibrated adaptive router (`router_policy_v1`), bounded replay consolidation vs naïve `B7`, validation-gated promotion/rollback with audited checkpoints, GPU exclusive lease & cancellation, and migration `0007`.
- **Phase 08 (Full-Stack Integration, CLI & SDK):** All 9 authenticated web screens powered by OpenAPI-generated client, Benchmark Lab UI, `stratum-sdk` & `stratum-cli` packages, full desktop/mobile E2E walkthrough, and migration `0008`.
- **Phase 09 (Final Frozen Scientific Evaluation):** Signed hard-semantic & temporal-absence benchmark `stratum_py_real_final_v2` (`131` queries, `80` held-out cross-repo semantic clusters; Prayas Kar `27/27` acceptance), `120` raw JSONL+summary evaluation runs (`B1`–`B7`, `P1`, `A1`–`A5`, 3 seeds) plus separate 3-seed `B8` pluggy full rebuild (`240` total persisted PG `evaluation_runs`). Honest verdicts: `H1` `SUPPORTED` (`+50.62 pp` R@5), `H2` `NOT SUPPORTED` (`+25.00 pp` vs `+2.78 pp` loss), `H3` `SUPPORTED` (`0` violations vs `86.4%` raw top-1 invalid), `H4` `NOT SUPPORTED` (cross-workload caveat preserved).
- **Phase 10 / 10A / 10B (Security, Reliability & Performance Hardening):**
  - Built hardened `stratum-postgres:16-hardened` (`PostgreSQL 16.16`, `su-exec 0.3-r0` replacing `gosu`, flattened `FROM scratch`; Trivy `0` CRIT/HIGH/MED/LOW/Secrets, `1` `UNKNOWN` `krb5-libs` `kadmind` absent).
  - Safe primary DB cutover `16.6 → 16.16` (`118 s` downtime, logical MD5 identical, original `stratum_stratum_pgdata` retained offline for rollback).
  - Upgraded `.venv-ml` `setuptools 78.1.0 → 84.2.1` (Trivy `0` CRIT/HIGH/MED/Secrets, `1` `LOW`).
  - Hardened `stratum-web` (`nginx/nginx-unprivileged:alpine`, `USER 101`, `0` npm vulns, Trivy `0` CRIT/HIGH/LOW/Secrets, `1` `MEDIUM`).
  - Fixed WCAG 2 AA issues (`#0369a1` link/button contrast, `role="progressbar"` in `JobsPage.tsx`); `@axe-core/playwright` `0` violations across tested desktop/mobile routes.
  - Added CSV formula-injection neutralization, idempotency conflict `409`, `34/34` real PostgreSQL OpenAPI allow/deny authorization tests, full DB+artifact backup/restore rehearsal, and post-patch RTX 5070 Ti GPU verification.
- **Phase 11 (Release Candidate & Reproducibility):**
  - Added `http.emptyAuth=false` to hardened `git_reader.py` (mitigating HTTP Negotiate reuse surface for `CVE-2026-8458`).
  - Verified all 3 monitored upstream advisories (`CVE-2026-146838`, `CVE-2026-8458`, `CVE-2026-155441`) against official trackers and deployed containers.
  - Built deterministic source release archive, `stratum-sdk` & `stratum-cli` wheels, `NOTICE`, `docs/user-guide.md`, `docs/technical-report.md`, `docs/reproducibility-report.md`, `models/README.md`, refreshed `README.md`, and clean-export verification script `scripts/verify_release.sh`.

### Known Limitations
- Local-first single-workstation loopback profile (`127.0.0.1`); no TLS termination, SSO, or multi-tenant isolation configured by default.
- Two Debian 13.8 `fixable=0` `HIGH` advisories (`CVE-2026-146838`, `CVE-2026-8458`) and one Alpine `UNKNOWN` (`CVE-2026-155441`) remain monitored with verified non-reachability/mitigations in the declared profile.
- Research limitations: `H2` and `H4` are `NOT SUPPORTED` on `stratum_py_real_final_v2`; `B2_dense`/`B3_hybrid` remain stronger on pure hard-semantic ranking; see `docs/research-results.md`.
