# Contributing to STRATUM

STRATUM (**Version-Consistent Continual Structure-Aware Generative Retrieval for Evolving Software Repositories**) follows a strict, evidence-gated 12-phase engineering and research lifecycle (Phases `00`–`11`) defined in [README.md](README.md).

## Licensing

- **Project license:** **Apache License, Version 2.0** (`Apache-2.0`), unmodified official text in [LICENSE](LICENSE) (`https://www.apache.org/licenses/LICENSE-2.0.txt`, SHA-256 `CFC7749B96F63BD31C3C42B5C471BF756814053E847C10F3EB003417BC523D30`). Approved by the project owner on 2026-12-24 for original STRATUM work only.
- **Third-party boundaries:** Third-party code, models, repositories, datasets, and assets retain their own independent licenses. Do not copy code, weights, or datasets with incompatible or unverified licenses. Record provenance, URL, revision/commit, and license in `data/manifests/` or `models/manifests/`.

## Phase-Gate Discipline

1. Work **one phase at a time** in the order defined by `README.md` Section 9 (`00` → `11`). Do not silently expand scope or implement future-phase stubs.
2. **Evidence over claims:** Every phase closure report (`docs/phases/PHASE_XX.md`) must distinguish `OBSERVED`, `PROPOSED`, `VERIFIED`, `PARTIAL`, `BLOCKED`, and `NOT RUN`. Never check off a requirement without verifiable output, command, exit status, and artifact path.
3. **No premature artifacts:** Do not create empty placeholder modules, fake tests, mock-only acceptance flows, or empty closure reports for future phases.
4. **No silent README rewrites:** Treat [README.md](README.md) as the master implementation contract. If a change is required, record the rationale in a new ADR under `docs/adr/` and propose a minimal reviewed edit.

## Git & Repository Hygiene

- Do not commit secrets, `.env` files, private source code, generated datasets, model weights, or local artifacts (see [.gitignore](.gitignore)).
- Do not force-push, rewrite shared history, delete user files, or commit/push without authorization when working in automated sessions.
- Use immutable full Git commit SHAs for experimental snapshots and reproducibility records.

## Verification Policy (Target Standards for Implementation Phases)

Once Phase 01+ code exists, contributions must satisfy the applicable checks before closing a phase:

- **Python (`packages/`, `apps/api/`, `apps/worker/`):** formatting/lint (`ruff`), static typing (`mypy` on typed core), `pytest` (unit/integration/contract/property/security as applicable), target ≥ 85% line coverage on first-party code.
- **Frontend (`apps/web/`):** ESLint, `tsc --noEmit`, Vitest/RTL, production build, OpenAPI client drift check, and Playwright E2E against real backend services for Phase 08+. Target ≥ 80% coverage on critical logic.
- **Security & Reproducibility:** No shell interpolation, no unsafe pickle loading, no cross-snapshot/cross-tenant leaks, pinned revisions, hashed experiment manifests, and honest reporting of negative results.
- **Current Phase 00 verification:** Documentation consistency, YAML syntax, internal relative link checks, `git status --short`, and read-only environment inspection only (builds and test suites are `NOT RUN`).

## Architecture Decision Records (ADRs)

Material technical decisions—model selection, identity/version semantics, retrieval/memory algorithms, stack/auth choices, and dataset/evaluation rules—are recorded as numbered ADRs in `docs/adr/`. Supersede decisions with a new ADR rather than silently mutating historical rationale.
