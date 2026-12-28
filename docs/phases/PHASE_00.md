# Phase 00 Closure Report — Research, Scope and Specification

- **Phase status:** `PASS` *(Closed 2026-12-24 after explicit user decisions for Apache-2.0 outbound license and isolated Python 3.11 environment. All README Phase 00 items verified on disk. STAIR full-text/SearchTome unavailability remains documented as a research boundary to revisit before Phase 05; host Docker/WSL sandbox restrictions are recorded accurately for Phase 01.)*
- **Phase 01 readiness:** **YES** — all specifications, contracts, threat model, data plan, frozen protocol, `LICENSE`, and Python 3.11 environment decision are locked with zero unresolved scope blockers.
- **Closure date:** `2026-12-24`
- **Repository root:** `E:\STRATUM`
- **Git state:** Initialized locally in Phase 00 (`git init`). **Branch:** `master` (unborn HEAD — **no commits yet**, no commit SHA fabricated, no push performed).

---

## 1. Files Created / Modified

`README.md` was preserved **unmodified** as the governing contract. No production code, DB migrations, UI files, or empty Phase 01–11 closure reports were created during Phase 00.

**Artifact count reconciliation (2026-12-24 audit):** Before adding `LICENSE`, disk inspection (`Get-ChildItem -Recurse -File`, excluding `.git/`) reported **`FILE_COUNT=24`** = original `README.md` + **23** newly created Phase 00 files (the initial Phase 00 chat summary erroneously said "22" while listing all 23 paths). With `LICENSE` added during Phase 00 closure, Phase 00 concludes with **25** files total (24 created + original `README.md`).

| Repository-Relative Path | Purpose |
| --- | --- |
| `LICENSE` | Unmodified official Apache License, Version 2.0 (`https://www.apache.org/licenses/LICENSE-2.0.txt`, `11,358` bytes, SHA-256 `CFC7749B96F63BD31C3C42B5C471BF756814053E847C10F3EB003417BC523D30`); original STRATUM work only; appendix copyright placeholder left unattributed |
| `.gitignore` | Excludes secrets, `.env`, private source (`data/generated/`), caches, weights, `.faiss`, artifacts, DB dumps, build outputs |
| `SECURITY.md` | Pre-release security policy, reporting guidance, core non-execution/isolation commitments (no unverified claims) |
| `CONTRIBUTING.md` | Phase-gate discipline, open license note, Git hygiene, verification standards, ADR policy |
| `docs/architecture.md` | System components, state ownership, Mermaid architecture & sequence diagrams, 10 non-negotiable invariants, concurrency & deployment profiles |
| `docs/algorithms.md` | Tree-sitter/AST parsing, separated IDs, collision handling, first-parent chronology, conservative diff/lineage, STAIR supervision, prefix trie, constrained beam decoding, dynamic memory, RRF fusion, abstention, consolidation & post-validation pseudocode |
| `docs/research-methodology.md` | 10-paper comparison matrix, STAIR/SearchTome review, primary gap & RQ, fixture spec overview, candidate repos, split/leakage/contamination controls, pre-registered H1–H4, B1–B8+P1, ablations, metrics, seeds, statistics & budgets |
| `docs/data-model.md` | Logical PostgreSQL schema (PK/FK/unique/indexes), snapshot visibility, transactional boundaries, recovery, content-addressed artifact layout, no-pickle policy |
| `docs/api.md` | Versioned `/api/v1` contract (all README endpoints), DTOs, auth/CSRF/RBAC, idempotency, pagination, error envelope, retrieval schema, UI screen→endpoint mapping, Phase 08 E2E & Docker startup scenarios |
| `docs/threat-model.md` | Assets, actors, trust boundaries, 15 threats (`T-01..T-15`) covering SSRF, Git hooks/submodules, traversal, RCE, SQL/cmd injection, XSS, CSRF, IDOR, cross-tenant memory, prompt injection, pickle weights, DoS, redaction, partial publish, backup/rollback, residual risks |
| `docs/setup.md` | Verified observed vs. target hardware/runtime inventory, Python 3.10 vs. 3.11 discrepancy, RTX 5070 Ti `torch 2.11.0+cu128` probe, Windows/WSL2 strategy, target commands clearly marked `NOT YET IMPLEMENTED` |
| `docs/limitations.md` | Honest research, algorithmic, security, deletion-vs-unlearning, and open-decision limitations |
| `docs/adr/README.md` | Index of Phase 00 ADRs |
| `docs/adr/ADR-0001-model-selection-and-hardware-strategy.md` | `Qwen2.5-Coder-1.5B-Instruct` (BF16 LoRA), `Qwen2.5-Coder-0.5B-Instruct` (CPU smoke), `BAAI/bge-small-en-v1.5` (dense baseline), Blackwell GPU policy |
| `docs/adr/ADR-0002-version-identity-and-lineage-semantics.md` | Separated `symbol_version_id`, `lineage_id`, `qualified_address`, collision rules, conservative lineage, first-parent history |
| `docs/adr/ADR-0003-retrieval-dynamic-memory-and-consolidation.md` | Constrained trie, versioned dynamic BM25, RRF fusion, replay consolidation, mandatory post-validation, namespace isolation |
| `docs/adr/ADR-0004-platform-stack-persistence-and-auth.md` | README stack preserved, Python 3.11/`uv`, PG job queue leases, Argon2id+opaque sessions+CSRF, retention policy |
| `docs/adr/ADR-0005-dataset-evaluation-and-licensing.md` | Independent licensed benchmark (no SearchTome dependency), frozen protocol, outbound project `LICENSE` flagged as open |
| `experiments/protocols/stratum_eval_v1.yaml` | Machine-readable frozen protocol config (models, seeds, splits, B1–B8+P1, ablations, metrics, H1–H4 rules, budgets) |
| `data/manifests/candidate_repositories.yaml` | 5 candidate public Python repos provenance & verified licenses (no clones, no fictitious hashes) |
| `data/manifests/fixture_spec_v1.yaml` | Deterministic 5-commit fixture `stratum-fixture-py` (`C0`–`C4`) with expected structural/diff outputs & negative controls |
| `docs/requirements-traceability.md` | Requirement-to-test/evidence matrix across all 12 phases (`00`–`11`) |
| `docs/backlog.md` | Ordered 12-phase backlog with owner role, dependencies, exit gates, risks, and Phase 00 implemented vs. specified summary |
| `docs/phases/PHASE_00.md` | This Phase 00 closure report and structured handoff |

## 2. Phase 00 Checklist (`README.md` §9)

| # | Phase 00 Requirement | Status | Evidence Path |
| --- | --- | --- | --- |
| 1 | Lock selected topic, objectives, scope and non-goals | `VERIFIED` | `README.md` §§1–2; `docs/architecture.md` §1 |
| 2 | Review STAIR, DSI, NCI, DSI++, ICICLE, dynamic GR, PAMT, DOME, RepoBench, RepoGraph; related-work matrix & testable gap | `VERIFIED` *(note: STAIR full PDF internals marked `unverified` where absent from abstract/summaries)* | `docs/research-methodology.md` §§1–2 |
| 3 | Record original STAIR access/replication feasibility and data/model licenses | `VERIFIED` | `docs/research-methodology.md` §1.2; `data/manifests/candidate_repositories.yaml`; `docs/adr/ADR-0001-*.md`, `ADR-0005-*.md` |
| 4 | Freeze hypotheses, primary metrics, fair baseline protocol, chronology/leakage rules, budgets & numeric targets | `VERIFIED` | `docs/research-methodology.md` §§5–7; `experiments/protocols/stratum_eval_v1.yaml` |
| 5 | Decide exact model candidates, supported environment, auth model, inference/worker strategy & retention policy in ADRs | `VERIFIED` | `docs/adr/ADR-0001..0005-*.md` |
| 6 | Define API schemas, persistent model, threat model & security boundaries; review dependencies/licenses | `VERIFIED` | `docs/api.md`; `docs/data-model.md`; `docs/threat-model.md` |
| 7 | Create project backlog, test plan, acceptance matrix, reproducibility & evidence templates | `VERIFIED` | `docs/backlog.md`; `docs/requirements-traceability.md`; `data/manifests/fixture_spec_v1.yaml` |
| 8 | Initialize Git repository with license decision, ignore rules, README & phase documentation conventions | `VERIFIED` *(Git initialized, `.gitignore`/`SECURITY.md`/`CONTRIBUTING.md` created, unmodified Apache-2.0 `LICENSE` added with SHA-256 verified)* | `.git/`; `LICENSE`; `.gitignore`; `SECURITY.md`; `CONTRIBUTING.md`; `docs/adr/ADR-0005-*.md` |

## 3. Model and Hardware Summary

- **Selected Primary Model (`PROPOSED`, not downloaded):** `Qwen/Qwen2.5-Coder-1.5B-Instruct`, rev `2e1fd397ee46e1388853d2af2c993145b0f1098a`, `Apache-2.0`, ~1.54B params, BF16 LoRA (`peft`, `safetensors`, `trust_remote_code=False`).
- **Selected CPU Smoke Model (`PROPOSED`, not downloaded):** `Qwen/Qwen2.5-Coder-0.5B-Instruct`, rev `ea3f2471cf1b1f0db85067f1ef93848e38e88c25`, `Apache-2.0`, ~0.49B params (separate from research accuracy claims).
- **Dense Baseline (`PROPOSED`, not downloaded):** `BAAI/bge-small-en-v1.5`, `MIT`, ~33.4M params, 384-dim.
- **Observed Hardware/Runtime (2026-12-24):**
  - OS: `Microsoft Windows NT 10.0.26300.0`, `20` logical processors (`Get-CimInstance` CPU name & RAM blocked in sandbox).
  - GPU: `NVIDIA GeForce RTX 5070 Ti`, Driver `621.47`, CUDA UMD `13.5`, `16303 MiB` total / `13546 MiB` free (WDDM).
  - Storage: `E:\` `931.5 GB` total / `931.3 GB` free; `C:\` `235.4 GB` free; `D:\` `1804.3 GB` free.
  - Tools: `git 2.55.0.windows.3`, **`Python 3.10.0`** (README specifies `3.11`), `Node v24.16.0`, `npm.cmd 11.13.0` (`npm.ps1` blocked by ExecutionPolicy), `Docker 29.10.2` (`docker compose` blocked reading `~/.docker/config.json` in sandbox; `docker-compose.exe` exists), `WSL 2.7.8.0` (`wsl -l -v` denied in sandbox), `uv`/`poetry`/`conda` not found.
  - Global Python packages: `torch 2.11.0+cu128` (`cuda_available: True`, `cap: (12, 0)` Blackwell `sm_120`), `transformers 5.11.0`, `accelerate 1.14.0`, `fastapi 0.136.3`, `sqlalchemy 2.0.50`, `pytest 9.1.0`. Missing: `peft`, `bitsandbytes`, `tree_sitter`, `alembic`.
- **Pending Compatibility Tests (`NOT RUN`):** BF16 tensor matmul, LoRA 1-step forward/backward, peak VRAM measurement, `safetensors` reload, `bitsandbytes` Windows Blackwell check (WSL2 fallback ready), Docker Compose daemon check.

## 4. Research and Data Summary

- **Verified Sources (10 papers):** STAIR (`arXiv:2609.03874`), DSI (`arXiv:2202.06991`), NCI (`arXiv:2206.02743`), DSI++ (`arXiv:2212.09744`), Dynamic GR (`ACL 2024.emnlp-main.755`), ICICLE (`ACL 2026.findings-emnlp.213` / `arXiv:2605.26902`), PAMT (`arXiv:2604.23388`), DOME (`arXiv:2603.02773`), RepoBench (`arXiv:2306.03091`, `CC-BY-4.0`), RepoGraph (`arXiv:2410.14684`, `Apache-2.0`).
- **STAIR / SearchTome Status:** Official preprint `anonymous.4open.science` link reported inactive; SearchTome covers 18 static books (not evolving code). STRATUM uses an independent licensed Python repo benchmark (`stratum-fixture-py` + candidates `pallets/click` BSD-3-Clause, `encode/httpx` BSD-3-Clause, `pytest-dev/pluggy` MIT, `pallets/itsdangerous` BSD-3-Clause unseen-repo test, `python-attrs/attrs` MIT reserve).
- **Proposed Gap:** Integrating STAIR-style structure-conditioned generative retrieval with version-pinned Git commit semantics (add/modify/move/rename/delete/ambiguous), external version-scoped dynamic memory, replay consolidation, and zero published version violations.
- **Frozen Evaluation Decisions:** Pre-registered `H1`–`H4`, `B1`–`B8` + `P1`, ablations `A1`–`A5`, seeds `[13, 42, 1337]`, paired bootstrap (`10,000` iter, seed `2026`), val-only tuning/calibration/promotion, honest negative-results policy.

## 5. Verification Log

Exact commands executed and observed results (2026-12-24):

| Command | Exit Code | Key Findings |
| --- | --- | --- |
| `Get-Location; Get-ChildItem -Force; ...` | `0` | Confirmed `E:\STRATUM` contained only `README.md` (59,591 bytes, 851 lines); `NO_GIT_REPO` initially |
| `git --version; python --version; py -0p; node --version; npm --version; docker --version; docker compose version; wsl --version; nvidia-smi ...` | `0` | Git `2.55.0.windows.3`, Python `3.10.0`, Node `v24.16.0` (`npm.ps1` blocked by ExecutionPolicy), Docker `29.10.2` (`docker compose` blocked on `~/.docker/config.json` in sandbox), WSL `2.7.8.0`, Windows NT `10.0.26300.0`, 20 logical CPUs, RTX 5070 Ti Driver `621.47` (`16303 MiB` total / `13546 MiB` free) |
| `cmd /c "npm --version"; nvidia-smi header; DriveInfo; Python package check; wsl -l -v` | `1` *(due to `wsl -l -v` E_ACCESSDENIED in sandbox)* | `npm.cmd 11.13.0`; `E:\` `931.3 GB` free; CUDA UMD `13.5`; `torch`, `transformers`, `accelerate`, `fastapi`, `sqlalchemy`, `pytest` installed; `peft`, `bitsandbytes`, `tree_sitter`, `alembic` NOT installed; `docker-compose.exe` present |
| `python -c "import torch, transformers, ..."` | `0` | `torch 2.11.0+cu128`, `cuda_built: 12.8`, `cuda_available: True`, `NVIDIA GeForce RTX 5070 Ti`, `cap: (12, 0)`, `transformers 5.11.0`, `accelerate 1.14.0`, `fastapi 0.136.3`, `sqlalchemy 2.0.50`, `pytest 9.1.0` |
| `git init; git status; git branch --show-current` | `0` | Initialized empty Git repo at `E:\STRATUM\.git`; unborn `master` branch |
| Python link/empty/YAML/phase-report validator + `git status --short` | `0` | `MD_COUNT=20 YAML_COUNT=3`, `EMPTY_FILES=[]`, `BROKEN_LINKS=[]`, all 3 YAML files parsed with `PyYAML`, `UNEXPECTED_PHASE_REPORTS=[]` |

- **Application builds, unit/integration/E2E tests, coverage, security scans, GPU training/matmul:** `NOT RUN` (not implemented in Phase 00).

## 6. Git State

- **Initialized in Phase 00:** YES (`git init` in `E:\STRATUM`).
- **Branch:** `master` (unborn HEAD — 0 commits).
- **Commit/push performed:** NO (requires explicit user authorization).
- **Working tree:** Only `README.md` (unmodified) + Phase 00 artifacts listed in Section 1.

## 7. Resolved Decisions & Deferred Verification

1. **Outbound project license (`RESOLVED` 2026-12-24):** Official unmodified **Apache-2.0** text added at [LICENSE](../../LICENSE) (`11,358` bytes, SHA-256 `CFC7749B96F63BD31C3C42B5C471BF756814053E847C10F3EB003417BC523D30`). Applies only to original STRATUM work; third-party licenses stay independent. Appendix copyright placeholder intentionally unattributed.
2. **Python version (`RESOLVED` 2026-12-24):** Use isolated project-local **Python 3.11** (`.venv`) and `python:3.11-slim` Docker containers; leave global Python `3.10.0` untouched.
3. **Host RAM re-probe (`OBSERVED` 2026-12-24):** `.NET ComputerInfo` reported `TotalRAM_GB=31.72`, `AvailRAM_GB=16.85`. `docker-compose.exe` reported `v5.8.1`.
4. **Deferred / sandbox-blocked checks (carried into Phase 01+):** Docker daemon (`config.json` Access Denied, `//./pipe/docker_engine` not found in sandbox) and `wsl -l -v` (`Wsl/E_ACCESSDENIED` in sandbox) remain `BLOCKED` inside the agent sandbox; exact STAIR full-text PDF internals / inactive SearchTome URL remain documented research boundaries to revisit before Phase 05.

## 8. Phase 01 Readiness

**YES** — Phase 00 exit gate is satisfied (`PASS`). Proceeding to Phase 01 runnable platform foundation.
