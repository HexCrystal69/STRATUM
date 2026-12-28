# STRATUM

### Version-Consistent Continual Structure-Aware Generative Retrieval for Evolving Software Repositories

[![Release](https://img.shields.io/badge/release-v1.0.0--rc.1-0369a1)](#release-artifacts-and-verification)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11.18-3776ab)](#technology-stack)
[![Frontend](https://img.shields.io/badge/frontend-React%2018%20%7C%20TypeScript-61dafb)](#web-application-9-routes)
[![Database](https://img.shields.io/badge/postgres-16.16%20hardened-336791)](#security-hardening-and-supply-chain)
[![Phases](https://img.shields.io/badge/phases-00--11%20PASS-16a34a)](#12-phase-engineering-and-research-roadmap)
[![Deployment](https://img.shields.io/badge/profile-local--first%20127.0.0.1-475569)](#local-only-security-boundary)

> **Original Specification Preserved:** The unmodified Phase 00 master contract is archived verbatim at [`docs/specification/ORIGINAL_MASTER_README.md`](docs/specification/ORIGINAL_MASTER_README.md) (LF-normalized SHA-256 `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`).

STRATUM is a **local-first, full-stack research and engineering platform** for **version-consistent, continual, structure-aware generative retrieval** over evolving Python repositories.

STRATUM is **not** a chatbot, coding assistant, vector-RAG wrapper, or agent orchestration framework. Its scientific core is a genuinely trained **STAIR-style generative retriever** (`Qwen/Qwen2.5-Coder-1.5B-Instruct`, BF16 LoRA) that generates canonical hierarchical symbol addresses (`qualified_address`), enforces **zero published version violations** through snapshot-scoped prefix-trie constrained decoding and server-side SHA-256 evidence validation, incorporates evolving commits via a **version-scoped dynamic memory**, routes queries with a **validation-calibrated adaptive router**, and selectively consolidates changes with **bounded replay** and **audited checkpoint promotion/rollback**.

---

## Table of Contents

1. [At a Glance](#at-a-glance)
2. [Problem Statement and Core Design Principles](#problem-statement-and-core-design-principles)
3. [System Architecture](#system-architecture)
4. [12-Phase Engineering and Research Roadmap](#12-phase-engineering-and-research-roadmap)
5. [How Each Subsystem Works](#how-each-subsystem-works)
   - [Hardened Git Ingestion and SSRF Defense](#1-hardened-git-ingestion-and-ssrf-defense)
   - [Structural Parsing and Version Identity](#2-structural-parsing-and-version-identity)
   - [Conservative Lineage and Atomic Generations](#3-conservative-lineage-and-atomic-generations)
   - [STAIR-Style Generative Retrieval and Prefix-Trie Decoding](#4-stair-style-generative-retrieval-and-prefix-trie-decoding)
   - [Version-Scoped Dynamic Memory and Adaptive Routing](#5-version-scoped-dynamic-memory-and-adaptive-routing)
   - [Selective Consolidation and Model Lifecycle](#6-selective-consolidation-and-model-lifecycle)
   - [Offline CPU Fixture Demo Model](#7-offline-cpu-fixture-demo-model)
6. [Persistent Data Model](#persistent-data-model)
7. [Web Application (9 Routes)](#web-application-9-routes)
8. [REST API, Python SDK, and CLI](#rest-api-python-sdk-and-cli)
9. [Research Methodology and Honest Results (`stratum_py_real_final_v2`)](#research-methodology-and-honest-results-stratum_py_real_final_v2)
10. [Security Hardening and Supply Chain](#security-hardening-and-supply-chain)
11. [Testing, Coverage, and Reproducibility Evidence](#testing-coverage-and-reproducibility-evidence)
12. [Technology Stack and Hardware](#technology-stack-and-hardware)
13. [Repository Structure](#repository-structure)
14. [Quickstart and Deployment](#quickstart-and-deployment)
15. [Release Artifacts and Verification](#release-artifacts-and-verification)
16. [Operations, Backup, and Restore](#operations-backup-and-restore)
17. [Known Limitations and Local-Only Boundary](#known-limitations-and-local-only-boundary)
18. [Documentation Index](#documentation-index)
19. [License, Third-Party Notices, and References](#license-third-party-notices-and-references)

---

## At a Glance

| Dimension | Verified State (`v1.0.0-rc.1`) |
| --- | --- |
| **Platform** | React 18 / TypeScript / Vite 7 UI + FastAPI `/api/v1` + Python 3.11 lease-fenced worker + hardened PostgreSQL `16.16` |
| **Schema & Persistence** | `8` forward-only Alembic migrations (`0001`–`0008_phase08_evaluation_jobs`), `240` persisted `evaluation_runs`, `28,760` metrics, `8` checkpoints |
| **Generative Core** | `Qwen/Qwen2.5-Coder-1.5B-Instruct` BF16 LoRA (`sm_120`, RTX 5070 Ti) + snapshot-scoped prefix-trie constrained decoding |
| **Offline CPU Demo** | `stratum_tiny_char_causal_lm_v1` (`317,664` params, original first-party PyTorch, Apache-2.0, zero downloads) |
| **Retrieval Modes** | `bm25`, `dense`, `hybrid`, `dsi`, `zero_shot_structural`, `trained_stair`, `dynamic_memory`, `stair_dynamic_prototype`, `stratum` |
| **Headline Findings** | `H1` Acquisition **`SUPPORTED`** (`+50.62 pp` R@5) · `H2` Retention **`NOT SUPPORTED`** · `H3` Version Consistency **`SUPPORTED`** (`0` violations) · `H4` Economics **`NOT SUPPORTED`** |
| **Test & Coverage Gates** | Python **`160/160` passed** (`85.21%` line, `68.70%` branch) · Frontend critical logic **`9/9` passed** (`100%` line, `84.78%` branch) · Playwright + `axe-core` WCAG 2 AA **`0/0/0/0`** across all 6 desktop routes incl. `/benchmarks` |
| **Security Posture** | `34/34` real PG OpenAPI authz tests · `stratum-postgres:16-hardened` (`UID 70`, `0` C/H/M/L) · `stratum-web` (`USER 101`, `0` C/H/L, `0` npm vulns) · `0` secrets across `301` files |
| **Reproducibility** | `120/120` raw Phase 09 JSONL SHA-256 matches · `0` published violations · Fresh `seed=42` GPU rerun **`0.0` exact diff** across all `13/13` arm/split checks |
| **Release Archive** | `STRATUM-v1.0.0-rc.1-source.zip` (`873` files, `8,873,738` bytes, SHA-256 `3b10b63d5515b42e5f62ec9b76edbb483a3e1453a012fc052423d1515bc1ec69`) + offline `stratum-sdk` & `stratum-cli` wheels |

---

## Problem Statement and Core Design Principles

Software repositories mutate continuously across commits: symbols are added, modified, moved, renamed, extracted into helpers, and deleted. Standard retrieval systems break in distinct ways:

- **Static parametric generative retrievers** (e.g., DSI with opaque IDs) memorize corpus snapshots poorly and hallucinate non-existent or stale identifiers (`86.4%` raw top-1 invalid on unconstrained `A5_no_trie_diag`).
- **Naive continual fine-tuning** risks catastrophic forgetting on unchanged symbols and mixes generations silently across commits.
- **Static bi-encoder embeddings** (`B2_dense`) handle semantic paraphrases well, yet fail completely (`0.0%` recall) on **version-specific temporal absence** queries asking for APIs deleted in a later commit or not yet introduced in an earlier commit.

STRATUM enforces five non-negotiable invariants across the entire stack:

1. **Immutable Version Identity:** Every repository snapshot is pinned to an exact 40-hex Git commit SHA and an immutable `index_generation_id`, separating `symbol_version_id`, `lineage_id`, and `qualified_address`.
2. **Zero Published Version Violations:** No candidate can ever be returned to a user unless it passes server-side validation against the exact requested repository, commit SHA, generation ID, active membership, and SHA-256 source evidence hash.
3. **Inert Repository Handling:** Imported code is strictly untrusted data — never executed, imported, or checked out with hooks, filters, or submodules.
4. **Honest Retrieval & Failure Modes:** Unconfigured ML modes return explicit `not_ready` errors; out-of-scope or temporally absent queries abstain cleanly; negative scientific results are preserved verbatim without post-hoc threshold edits.
5. **Local-First Security:** All services bind strictly to `127.0.0.1` loopback with PostgreSQL isolated on an internal Docker network and no external credential requirements for the default CPU stack.

---

## System Architecture

```mermaid
flowchart LR
  subgraph Client["Local Loopback Clients (127.0.0.1)"]
    UI["React 18 + TypeScript Web UI\nnginx-unprivileged :3000 -> :8080\n(USER 101, CSP headers)"]
    CLI["stratum-cli & stratum-sdk\n(Python 3.11 wheels)"]
  end

  subgraph Core["Docker Compose Platform Stack"]
    API["FastAPI /api/v1\n127.0.0.1:8001 -> :8000\n(Argon2id, HttpOnly Cookie, CSRF)"]
    MIG["One-Shot migrate\n(Alembic 0001..0008 +\nbootstrap_admin.py)"]
    WRK["Python 3.11 Worker\n(Lease-fenced queue,\nGit 2.39.5+, Tree-sitter)"]
    PG[("PostgreSQL 16.16\nstratum-postgres:16-hardened\n(internal backend net, UID 70)")]
    ART[("Artifacts Volume\n(SHA-256 verified blobs,\nstaged atomic writes)")]
  end

  subgraph External["Restricted External / Host"]
    GIT["Allowlisted Public HTTPS\nGit Repositories\n(pinned DNS + TLS verify)"]
    ML["Optional Host ML Sidecar\n(loopback bearer token 401 guard;\nCPU TinyCharLM or RTX 5070 Ti)"]
  end

  UI -->|"/api/v1 same-origin proxy"| API
  CLI -->|"HTTP + CSRF cookie"| API
  API --> PG
  API -->|"read-only mount"| ART
  MIG --> PG
  WRK --> PG
  WRK -->|"atomic publish"| ART
  WRK -->|"per-fetch curloptResolve\nno redirects/proxies/hooks"| GIT
  API -.->|"optional authenticated RPC"| ML
  WRK -.->|"optional authenticated RPC"| ML
```

### Network & Privilege Boundaries

| Service | Network(s) | Host Port | Security Hardening |
| --- | --- | --- | --- |
| `postgres` | `backend` (`internal: true`) | **None** | `stratum-postgres:16-hardened`, `UID 70` via `su-exec`, flattened `FROM scratch` |
| `migrate` | `backend` | None | One-shot; runs `alembic upgrade head` + idempotent `bootstrap_admin.py` |
| `api` | `backend`, `frontend` | `127.0.0.1:8001->8000` | `cap_drop: ALL`, `no-new-privileges`, `mem_limit: 1g`, `pids_limit: 256`, `:ro` artifacts |
| `worker` | `backend`, `egress` | None | `cap_drop: ALL`, `no-new-privileges`, `mem_limit: 2g`, `pids_limit: 256`, hardened Git |
| `web` | `frontend` | `127.0.0.1:3000->8080` | `nginx/nginx-unprivileged:alpine`, `USER 101`, `mem_limit: 256m`, strict CSP |
| `ml-sidecar` *(optional)* | Host loopback | `127.0.0.1` | Bearer token (`hmac.compare_digest`), `401` on invalid token, `local_files_only=True`, `safetensors` only |

---

## 12-Phase Engineering and Research Roadmap

Every phase has an auditable closure record under [`docs/phases/`](docs/phases/) and is mapped to requirements in [`docs/requirements-traceability.md`](docs/requirements-traceability.md).

```mermaid
flowchart LR
  P0["Ph 00: Spec & Protocol\nApache-2.0, ADRs 0001-0005,\nThreat Model, Frozen Eval"] --> P1["Ph 01: Platform Foundation\nFastAPI, PG, Worker, React,\nAuth/CSRF, Compose"]
  P1 --> P2["Ph 02: Secure Ingestion\nHardened Git, Tree-sitter,\nFixture C0-C4, Pluggy"]
  P2 --> P3["Ph 03: Versioned Index\nLineage, Diff, Atomic Gen,\nNon-Expiring DNS Pin"]
  P3 --> P4["Ph 04: Datasets & Baselines\nv1-v3 Signed Diagnostic,\nB1-B5, ML Sidecar"]
  P4 --> P5["Ph 05: STAIR Retriever\nQwen2.5-1.5B BF16 LoRA,\nPrefix Trie, CPU Demo"]
  P5 --> P6["Ph 06: Dynamic Memory\nVersion-Scoped Deltas,\nFixed RRF Prototype"]
  P6 --> P7["Ph 07: Adaptive P1 & Lifecycle\nRouter, Replay vs B7,\nPromote/Rollback, GPU Lease"]
  P7 --> P8["Ph 08: Full-Stack Product\n9 UI Routes, OpenAPI Client,\nCLI & SDK, E2E"]
  P8 --> P9["Ph 09: Final Benchmark\nSigned final_v2 (131 q),\n120 Runs + 3-seed B8, H1-H4"]
  P9 --> P10["Ph 10: Security Hardening\nPG 16.16 Cutover, Trivy,\n34/34 Authz, WCAG 2 AA"]
  P10 --> P11["Ph 11: Release v1.0.0-rc.1\nClean Export, Wheels, 160 Tests,\n0.0 GPU Rerun, Docs"]
```

| Phase | Deliverable | Migration | Status | Report |
| --- | --- | --- | :---: | --- |
| 00 | Literature review (10 papers), frozen protocol `stratum_eval_v1`, ADRs, threat model, Apache-2.0 `LICENSE` | — | `PASS` | [`PHASE_00.md`](docs/phases/PHASE_00.md) |
| 01 | Monorepo scaffold (`uv.lock`, `package-lock.json`), auth/CSRF, durable PG queue, Compose, E2E | `0001` | `PASS` | [`PHASE_01.md`](docs/phases/PHASE_01.md) |
| 02 | Hardened bare-object Git acquisition, Python Tree-sitter + AST parser, `stratum-fixture-py`, `pluggy` | `0002` | `PASS` | [`PHASE_02.md`](docs/phases/PHASE_02.md) |
| 03 | Immutable snapshots, first-parent chain, conservative lineage/diff, atomic generation publish | `0003` | `PASS` | [`PHASE_03.md`](docs/phases/PHASE_03.md) |
| 04 | Diagnostic datasets `v1`–`v3` (signed 20-row review), `B1`–`B5`, authenticated ML sidecar | `0004` | `PASS` | [`PHASE_04.md`](docs/phases/PHASE_04.md) |
| 05 | `Qwen2.5-Coder-1.5B-Instruct` BF16 LoRA (`sm_120`), prefix-trie beam-5, CPU `TinyCharCausalLM` demo | `0005` | `PASS` | [`PHASE_05.md`](docs/phases/PHASE_05.md) |
| 06 | Persistent version-scoped dynamic memory, `C0→C4` rebuild equivalence, fixed RRF prototype | `0006` | `PASS` | [`PHASE_06.md`](docs/phases/PHASE_06.md) |
| 07 | Validation-calibrated adaptive router (`router_policy_v1`), replay consolidation vs `B7`, promote/rollback | `0007` | `PASS` | [`PHASE_07.md`](docs/phases/PHASE_07.md) |
| 08 | All 9 UI screens, OpenAPI-generated TS client, Benchmark Lab jobs, `stratum-sdk` & `stratum-cli` | `0008` | `PASS` | [`PHASE_08.md`](docs/phases/PHASE_08.md) |
| 09 | Signed `stratum_py_real_final_v2` (`131` queries, `80` held-out clusters), `120` runs + 3-seed `B8` | `0008` | `PASS` | [`PHASE_09.md`](docs/phases/PHASE_09.md) |
| 10/10A/10B | Hardened PG `16.16` cutover, `setuptools 84.2.1`, `web` hardening, `34/34` authz, `0` npm vulns, WCAG 2 AA | `0008` | `PASS` | [`PHASE_10.md`](docs/phases/PHASE_10.md) |
| 11/11A | Frozen `v1.0.0-rc.1` export, wheels, `160/160` Python (`85.21%`), `100%` FE critical logic, `120`-run audit, `0.0` GPU rerun | `0008` | `PASS` | [`PHASE_11.md`](docs/phases/PHASE_11.md) |

---

## How Each Subsystem Works

### 1. Hardened Git Ingestion and SSRF Defense

Located in [`packages/core/stratum_core/ingestion/`](packages/core/stratum_core/ingestion/) (`policy.py`, `git_reader.py`, `pipeline.py`, `limits.py`):

```mermaid
flowchart TD
  REQ["Register / Sync Request\n(exact 40-hex commit SHA)"] --> ALLOW{"Origin Allowlist\n& URL Policy"}
  ALLOW -->|"Reject private/non-HTTPS"| ERR["Fail Closed (422)"]
  ALLOW -->|"Public HTTPS"| DNS["Pre-Fetch DNS Resolve\nReject loopback / private /\nlink-local / CGNAT / mixed IPs"]
  DNS --> PIN["Per-Fetch Non-Expiring Pin\nhttp.curloptResolve=host:443:ip\n(no leading +, fresh subprocess)"]
  PIN --> GIT["Hardened Bare-Object Git\nprotocol.allow=never except https\ncore.hooksPath=devnull, symlinks=false\nsubmodule.recurse=false, followRedirects=false\nhttp.proxy=, https.proxy=, credential.helper=\nhttp.emptyAuth=false, GIT_TERMINAL_PROMPT=0, LC_ALL=C"]
  GIT --> ANC["Verify Exact Commit SHA\n& First-Parent Ancestry Chain"]
  ANC --> LIM["Enforce Limits\n(object size, file count,\nparse depth, time, disk)"]
  LIM --> PARSE["Tree-sitter + Python AST\n(strictly inert data)"]
```

- **No checkout, no shell interpolation, no code execution:** Every Git call uses argument arrays against bare objects with `core.fsmonitor=false`, disabled LFS/smudge filters, and disabled redirects/proxies/credentials.
- **Per-fetch non-expiring DNS pinning:** Uses `http.curloptResolve=<host>:443:<ip>` **without** the expiring `+` prefix (re-resolved and validated per acquisition) while keeping TLS certificate and hostname verification strictly enabled (`http.sslVerify=true`).
- **`CVE-2026-8458` & `CVE-2026-146838` hardening:** Forces `http.emptyAuth=false` (added in Phase 11) and `LC_ALL=C` in a fresh subprocess per fetch.

### 2. Structural Parsing and Version Identity

Located in [`packages/core/stratum_core/ingestion/parsers/python_parser.py`](packages/core/stratum_core/ingestion/parsers/python_parser.py) and [`packages/core/stratum_core/structure/identifiers.py`](packages/core/stratum_core/structure/identifiers.py):

- Parses eligible `.py` files using **Tree-sitter** (`tree-sitter-python`) with AST fallback handling for modules, classes, methods, functions, nested symbols, typing overloads, duplicate definitions, and partial syntax errors.
- Records exact byte spans (`start_byte`, `end_byte`), line spans (`start_line`, `end_line`), blob SHA-256, normalized body hash, signature text, and docstring.
- **Separates three distinct identities:**
  - `symbol_version_id`: Immutable ID of one symbol at one specific snapshot.
  - `lineage_id`: Stable internal continuity ID tracked conservatively across commits.
  - `qualified_address` (`stratum_addr_v1`): Human-readable hierarchical target generated by STAIR (e.g., `pkg/auth/tokens.py::TokenValidator.verify`, with disambiguation suffixes `#def-N`, `#overload-N`).

### 3. Conservative Lineage and Atomic Generations

Located in [`packages/core/stratum_core/structure/`](packages/core/stratum_core/structure/) (`hierarchy.py`, `lineage.py`, `incremental.py`):

- Tracks verified **first-parent** commit chains and computes explainable structural diffs: `added`, `modified`, `moved`, `renamed`, `deleted`, `ambiguous`, and `indeterminate` (never guessing silently on ambiguous matches).
- **Staged atomic publication:** New snapshots and index generations are built in staging and published transactionally so a failed, cancelled, or crashed sync **never** overwrites or corrupts the last active snapshot generation.
- **Historical evidence immutability:** Switching back to an earlier commit (e.g., `C0` after syncing `C1→C3`) serves the exact original source slice verified against its stored SHA-256.

### 4. STAIR-Style Generative Retrieval and Prefix-Trie Decoding

Located in [`packages/core/stratum_core/training/`](packages/core/stratum_core/training/) and [`packages/core/stratum_core/retrieval/`](packages/core/stratum_core/retrieval/) (`trie.py`, `decoding.py`, `validation.py`):

- **Base model:** `Qwen/Qwen2.5-Coder-1.5B-Instruct` @ pinned revision `2e1fd397ee46e1388853d2af2c993145b0f1098a` (`Apache-2.0`, `safetensors`, `trust_remote_code=False`, `local_files_only=True`).
- **Fine-tuning:** BF16 LoRA (`r=16`, `alpha=32`, `dropout=0.05`, `q_proj/k_proj/v_proj/o_proj`), native PyTorch SDPA (`use_kernels=False` + `reset_kernels()` on Windows RTX 5070 Ti `sm_120`), prompt tokens masked (`-100`) so loss applies strictly to the target `qualified_address` after `\nADDRESS:`.
- **Two structure-conditioned tasks:**
  1. *Indexing task:* `source + file path + AST hierarchy + kind -> qualified_address`
  2. *Query task:* `repository + label-free module hints + query -> qualified_address`
- **Snapshot-scoped prefix trie (`SnapshotAddressTrie`):** At every decoding step, beam search (`beam=5`, `max_new_tokens=64`) restricts next-token probabilities strictly to valid continuations of active symbols in the requested snapshot.
- **Defense in depth:** Even constrained outputs undergo mandatory **server-side validation** checking repository scope, commit SHA, generation ID, active membership, and SHA-256 byte-span integrity. Unconstrained beam-5 (`A5_no_trie_diag`) generates `86.4%` raw top-1 invalid identifiers; STRATUM publishes **`0`**.

### 5. Version-Scoped Dynamic Memory and Adaptive Routing

Located in [`packages/core/stratum_core/memory/dynamic.py`](packages/core/stratum_core/memory/dynamic.py) and [`packages/core/stratum_core/retrieval/router.py`](packages/core/stratum_core/retrieval/router.py):

```mermaid
flowchart TD
  Q["Authenticated Retrieval Query\n(repo_id, commit_sha, mode, top_k)"] --> PIN["Pin Exact Snapshot\n& Active index_generation_id"]
  PIN --> SIG["Extract Query Signals\n(BM25 overlap, dynamic delta hit,\nparam logprob confidence, mode)"]
  SIG --> RTR{"router_policy_v1\n(validation-calibrated)"}
  RTR -->|"dynamic_only"| DYN["Version-Scoped Dynamic Memory\n(repo, namespace, symbol_version_id,\nvalid_from / valid_to, tombstones)"]
  RTR -->|"parametric_only"| PAR["STAIR BF16 LoRA\n+ SnapshotAddressTrie Beam-5"]
  RTR -->|"dual_rrf_weighted"| BOTH["Weighted RRF Fusion\n(Parametric + Dynamic)"]
  RTR -->|"abstain"| ABS["Honest Abstention\n(empty results + reason)"]
  DYN --> VAL["Server-Side Validation\n(scope + commit + gen +\nactive + SHA-256 evidence)"]
  PAR --> VAL
  BOTH --> VAL
  VAL --> OUT["Verified Ranked Results\n+ exact file/line/hash + route trace"]
  ABS --> OUT
```

- **Dynamic memory** indexes only symbols changed relative to the active parametric anchor (`added`, `modified`, `moved`, `renamed`) with explicit `valid_from` / `valid_to` validity windows and tombstones for deletions (zero deleted-symbol leakage from `C3` into `C4` or vice versa).
- **Adaptive router (`router_policy_v1`)** is calibrated **strictly on validation data** (zero test peeking) and transparently records its chosen route (`dynamic_only`, `parametric_only`, `dual_rrf_weighted`, `abstain`, or `degraded_dynamic_only`) on every response.
- **Note on deletion semantics:** Removing a symbol from dynamic memory prevents future-snapshot retrieval; it is **not** claimed as machine unlearning of parametric model weights.

### 6. Selective Consolidation and Model Lifecycle

Located in [`packages/core/stratum_core/memory/{replay,consolidation}.py`](packages/core/stratum_core/memory/) and [`packages/core/stratum_core/training/{checkpoints,promotion}.py`](packages/core/stratum_core/training/):

```mermaid
stateDiagram-v2
  [*] --> candidate: Training / Consolidation Job
  candidate --> verified: Checksum + Compat + Eval Verified
  candidate --> failed: Bad SHA / Incompatible / Gate Fail
  candidate --> retired: Superseded
  verified --> active: Validation Gate Passed + CAS Epoch++
  verified --> failed: Gate Rejection
  verified --> retired: Superseded
  active --> verified: Audited Rollback (CAS Epoch++)
  active --> retired: Replaced by Newer Active
  failed --> retired: Archived (never promoted)
  retired --> [*]
```

- **Validation-only promotion gate (`promotion_gate_v1`):** Requires verified SHA-256 checksum, exact compatibility match (base model, revision, tokenizer SHA-256, `stratum_addr_v1`), `0` published violations, validation retention loss `<= 5.0 pp`, and validation acquisition delta `>= -2.0 pp`. **Zero force-promote bypass.**
- **Atomic serving tuple:** `(repository_id, namespace_key, active_checkpoint, anchor_checkpoint, dynamic_memory_revision, router_policy_version, epoch)` updated with compare-and-swap (CAS) optimistic concurrency (`409` on stale epoch) and full `model_lifecycle_audits` history.
- **GPU lease fencing:** Exclusive PostgreSQL `gpu_resource_leases` ensure long training/consolidation jobs cannot corrupt concurrent serving or starve API readiness.

### 7. Offline CPU Fixture Demo Model

To support reproducible full-stack verification on CPU-only machines without external downloads, STRATUM includes **`stratum_tiny_char_causal_lm_v1`** ([`tiny_cpu_lm.py`](packages/core/stratum_core/training/tiny_cpu_lm.py)):

- Original first-party PyTorch character-level causal LM (**`317,664` parameters**, `Apache-2.0`).
- Trained strictly on the deterministic local synthetic fixture `stratum-fixture-py` (`C0`–`C4`); **excluded from all research tables**.
- Untrained `R@1=0.000 / R@5=0.000` → Trained `R@1=1.000 / R@5=1.000` (`38.8 s` CPU); fresh reload `R@1=0.667 / R@5=1.000`.
- Weights SHA-256: `01bc69aa3ed3f1eeed6c6f7b4b2126eb17393fd14207b47be933bbf1ebbdb991`.

---

## Persistent Data Model

Managed strictly via **8 forward-only Alembic migrations** (`0001_phase01_foundation` through `0008_phase08_evaluation_jobs`) on PostgreSQL `16.16`:

```mermaid
erDiagram
  USERS ||--o{ SESSIONS : owns
  USERS ||--o{ REPOSITORY_MEMBERSHIPS : has
  REPOSITORIES ||--o{ REPOSITORY_MEMBERSHIPS : scopes
  REPOSITORIES ||--o{ SNAPSHOTS : tracks
  REPOSITORIES ||--o{ JOBS : queues
  REPOSITORIES ||--o{ ACTIVE_MODEL_TUPLES : pins
  SNAPSHOTS ||--o{ INDEX_GENERATIONS : builds
  SNAPSHOTS ||--o{ SNAPSHOT_FILES : contains
  SNAPSHOTS ||--o{ SYMBOL_VERSIONS : indexes
  SYMBOL_LINEAGES ||--o{ SYMBOL_VERSIONS : links
  SYMBOL_VERSIONS ||--o{ STRUCTURAL_EDGES : connects
  SNAPSHOTS ||--o{ CHANGES : compares
  DYNAMIC_MEMORY_REVISIONS ||--o{ DYNAMIC_MEMORY_ENTRIES : stores
  DYNAMIC_MEMORY_REVISIONS ||--o{ DYNAMIC_MEMORY_TOMBSTONES : deletes
  MODEL_CHECKPOINTS ||--o{ ACTIVE_MODEL_TUPLES : activates
  MODEL_CHECKPOINTS ||--o{ MODEL_LIFECYCLE_AUDITS : audits
  EVALUATION_RUNS ||--o{ METRICS : records
  EVALUATION_RUNS }o--|| JOBS : executes_via
```

**Core persisted tables (24 total in `public` schema):** `users`, `sessions`, `repositories`, `repository_memberships`, `snapshots`, `snapshot_files`, `index_generations`, `symbol_lineages`, `symbol_versions`, `structural_edges`, `changes`, `dynamic_memory_revisions`, `dynamic_memory_entries`, `dynamic_memory_tombstones`, `model_checkpoints`, `active_model_tuples`, `model_lifecycle_audits`, `gpu_resource_leases`, `jobs`, `worker_heartbeats`, `evaluation_runs`, `metrics`, `audit_events`, `alembic_version`.

---

## Web Application (9 Routes)

Built with **React 18, TypeScript, Vite 7, TanStack Query**, and a **typed client generated directly from OpenAPI** (`apps/web/openapi.json` → `apps/web/src/api/generated/schema.d.ts`).

| Route | Screen | Key Capabilities |
| --- | --- | --- |
| `/login` | Authentication | Argon2id login, HttpOnly cookie + CSRF token bootstrap, clear inline errors |
| `/` | Platform Dashboard | Live DB/migration/worker/model readiness, repo/job/checkpoint/evaluation counts |
| `/repositories` | Repository Manager | Register allowlisted HTTPS repos (or local fixture), trigger commit sync, inspect status, delete with confirmation |
| `/repositories/:repoId/snapshots` | Snapshot Explorer | Select immutable commit, browse module/class/function tree, inspect SHA-256 verified source evidence, diff two snapshots |
| `/search` | Retrieval Workspace | Pin repo + commit, select retrieval mode + `top_k`, view ranked results, route badge, latency, abstention, and escaped code evidence |
| `/jobs` | Jobs Monitor | Live polling of `ingest`/`sync`/`training`/`consolidation`/`evaluation`/`diagnostic` jobs, progress bars (`role="progressbar"`), cancel/retry |
| `/models` | Models & Lifecycle | Inspect registered checkpoints & SHA-256 digests, active tuple epoch, validation-gated promote & rollback, audit log |
| `/benchmarks` | Benchmark Lab | View persisted evaluation runs across `v1`–`v3` and `stratum_py_real_final_v2`, enqueue fixture evaluations, export formula-safe CSV/JSON |
| `*` | Fallback | Safe redirect to authenticated dashboard or `/login` |

**Accessibility & Safety:** Automated `@axe-core/playwright` WCAG 2 AA audit confirmed **`0` critical, `0` serious, `0` moderate, and `0` minor violations** across `/`, `/repositories`, `/search`, `/models`, `/benchmarks`, `/jobs`, and mobile (`390×844`). All retrieved source code is rendered strictly as escaped text (no unsafe HTML injection).

---

## REST API, Python SDK, and CLI

### FastAPI Route Modules (`apps/api/stratum_api/routes/`)

- `health.py`: `GET /health/live`, `GET /health/ready` (DB + Alembic head + worker heartbeat + separate `model_availability`)
- `auth.py`: `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`
- `repositories.py`: CRUD, sync, snapshots, structure tree, symbol evidence, snapshot diff, dynamic memory status
- `retrieval.py`: `GET /api/v1/retrieval/modes`, `POST /api/v1/retrieval/query`
- `jobs.py`: list/inspect/cancel/retry + diagnostic enqueue (`Idempotency-Key` conflict `409`)
- `models.py`: checkpoint registry, lifecycle audits, CAS `promote` & `rollback`
- `training.py`: `POST /api/v1/training/runs`, `POST /api/v1/training/consolidations`
- `evaluations.py`: list/detail/enqueue fixture evaluations + formula-safe `CSV`/`JSON` export

All **34/34** OpenAPI operations across **31 paths** are classified in [`docs/security/route-authz-matrix.json`](docs/security/route-authz-matrix.json) and tested against real PostgreSQL with owner/outsider/viewer/admin roles.

### Python SDK & CLI (`packages/sdk`, `packages/cli`)

```bash
# Install offline from release wheels into any Python 3.11+ venv
pip install dist/release/wheels/stratum_sdk-0.1.0-py3-none-any.whl \
            dist/release/wheels/stratum_cli-0.1.0-py3-none-any.whl
```

```python
from stratum_sdk import StratumClient

with StratumClient("http://127.0.0.1:8001") as client:
    print(client.health_ready())
    client.login("admin", "<password>")
    repos = client.list_repositories()
    print(repos["total"], [r["name"] for r in repos["items"]])
    client.logout()
```

```bash
export STRATUM_BASE_URL="http://127.0.0.1:8001"
stratum --help
stratum health
stratum repos list
stratum search --repo-id <UUID> --commit-sha <40-hex> --mode bm25 --query "hookspec options"
stratum jobs list
stratum evaluations list
```

---

## Research Methodology and Honest Results (`stratum_py_real_final_v2`)

### Benchmark & Human Review

- **Public Licensed Repositories (`4,230` active symbol versions across 10 snapshots):**
  - `pallets/click` (`BSD-3-Clause`, seen)
  - `encode/httpx` (`BSD-3-Clause`, seen)
  - `pytest-dev/pluggy` (`MIT`, seen)
  - `pallets/itsdangerous` (`BSD-3-Clause`, held-out **`test_unseen_repo`**)
- **Diagnostic Datasets Preserved (`v1`–`v3`):** Kept read-only and strictly labeled diagnostic (`v3` had `293` docstring-wrapped queries where BM25 hit `93.7%` R@1).
- **Final Frozen Benchmark (`stratum_py_real_final_v2`):** **`131` queries** (`val=26`, `test=81`, `test_unseen_repo=24`; `101` total families, `81` held-out families, **`80` independent cross-repo semantic clusters**). Zero masks, identifier leaks, or path leaks; includes genuine version-specific temporal absence negatives (`out_of_scope`, `temporal_behavioral`, `temporal_explicit_api`).
- **Human Review:** `27/27` sampled active rows explicitly accepted by **Prayas Kar** on `2026-12-27 (IST)` ([`phase09_human_review_signed_v2.json`](data/manifests/phase09_human_review_signed_v2.json), packet raw SHA-256 `f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c`).
- **Statistical Protocol:** Cluster-paired bootstrap (`seed=2026`, `10,000` iterations, `95%` CI, clustering on `semantic_cluster_id`), exact McNemar test, Holm-Bonferroni correction across `10` paired comparisons.

### Main Seen-Repo Test Results (`n=81`; `63` answerable, `18` no-answer)

Stochastic arms report `mean ± std` over seeds `[13, 42, 1337]`; deterministic arms (`det`) ran once. `Top-1 Inv` = fraction of queries whose top-1 raw output is invalid for the snapshot. `Disj R@5` = strictly `prior_train_symbol_disjoint` subset (`n=62`).

| Method | Type | R@1 | R@5 | MRR@10 | No-Ans R | Top-1 Inv | Pub Viol | Disj R@5 | p50 / p95 ms |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `B1_bm25` | `det` | `0.4286` | `0.5873` | `0.4847` | `0.4444` | `0.000` | `0` | `0.6136` | `0.9 / 1.3` |
| `B2_dense` (`bge-small-en-v1.5`) | `det` | **`0.5079`** | **`0.6984`** | `0.5901` | `0.2778` | `0.000` | `0` | **`0.6591`** | `7.2 / 8.7` |
| `B3_hybrid` (RRF `k0=60`) | `det` | **`0.5079`** | **`0.6984`** | **`0.5926`** | `0.1667` | `0.000` | `0` | **`0.6591`** | `8.5 / 10.7` |
| `B4_dsi_strict` (opaque `sv_id`) | `3sd` | `0.0000 ± 0.0000` | `0.0000` | `0.0000` | `0.7963` | `0.786` | `0` | `0.0000` | `411.0 / 452.2` |
| `B4_dsi_lineage` (opaque `lin_id`) | `3sd` | `0.0106 ± 0.0183` | `0.0106` | `0.0106` | `0.2963` | `0.189` | `0` | `0.0152` | `409.3 / 470.0` |
| `B5_zero_shot` (`Qwen2.5-1.5B` trie) | `det` | `0.0476` | `0.0794` | `0.0595` | `0.1111` | `0.000` | `0` | `0.1136` | `577.5 / 687.5` |
| `B6_trained_stair` (static `s0`) | `3sd` | `0.2804 ± 0.0183` | `0.3810 ± 0.0159` | `0.3143` | `0.4074` | `0.000` | `0` | `0.3409` | `757.3 / 913.7` |
| `B6_raw_beam5_diag` (unconstrained) | `3sd` | `0.1429 ± 0.0159` | `0.1481 ± 0.0183` | `0.1455` | `0.9074` | `0.881` | `0` | `0.0909` | `687.8 / 1114.4` |
| `B7_naive_no_replay` | `3sd` | `0.2963 ± 0.0242` | `0.4021 ± 0.0183` | `0.3359` | `0.3333` | `0.000` | `0` | `0.3636` | `744.2 / 909.3` |
| `B7_naive_matched` | `3sd` | `0.2804 ± 0.0092` | `0.4021 ± 0.0242` | `0.3270` | `0.3148` | `0.000` | `0` | `0.3864` | `699.4 / 818.3` |
| **`P1_full_adaptive` (STRATUM)** | `3sd` | **`0.4444 ± 0.0275`** | `0.5714 ± 0.0000` | `0.4941` | `0.2593` | `0.000` | **`0`** | `0.5833` | `699.4 / 875.1` |
| `A1_no_structure` (bare leaf) | `3sd` | `0.1746 ± 0.0159` | `0.2857 ± 0.0794` | `0.2198` | `0.3333` | `0.000` | `0` | `0.3106` | `322.4 / 397.8` |
| `A2_no_dynamic` (param-only) | `3sd` | `0.2646 ± 0.0330` | `0.3810 ± 0.0275` | `0.3084` | `0.3519` | `0.000` | `0` | `0.3485` | `697.8 / 874.3` |
| `A3_fixed_router` (equal RRF) | `3sd` | `0.4180 ± 0.0330` | `0.6296 ± 0.0330` | `0.4990` | `0.0000` | `0.000` | `0` | `0.5985` | `699.5 / 875.2` |
| `A4_no_replay` (`B7m` + dyn + router) | `3sd` | `0.4392 ± 0.0242` | `0.5714 ± 0.0159` | `0.4903` | `0.3148` | `0.000` | `0` | `0.5985` | `700.3 / 818.4` |
| `A5_no_trie_diag` (raw beam-5) | `3sd` | `0.1534 ± 0.0092` | `0.1640 ± 0.0183` | `0.1587` | `0.9259` | **`0.864`** | `0` | `0.1136` | `634.4 / 853.1` |

### Pre-Registered Hypotheses (`H1`–`H4`, Frozen Thresholds Unchanged)

| Hypothesis | Rule | Measured Result | Verdict |
| --- | --- | --- | :---: |
| **`H1_acquisition`** | `P1` vs `B6`, changed `test` (`n=27`): `Δ R@5 > +10 pp` AND `CI95_low > 0` | **`+50.62 pp`**, `95% CI [+30.86, +70.37]`, exact McNemar `16v2` (`p=0.001312`), Holm `p<0.0001` | **`SUPPORTED`** |
| **`H2_retention`** | `P1` vs `B7_naive_no_replay`, unchanged `s0→s2` (`n=12`): `loss_P1 < loss_B7`, `CI95` excl. `0`, `loss_P1 <= 2.0 pp` | `P1` loss **`+25.00 pp`** vs `B7` `+2.78 pp` (`Δ=+22.22 pp`, `CI95 [+2.78, +44.44]`, Holm `p=0.2448`) | **`NOT SUPPORTED`** |
| **`H3_version_consistency`** | `P1` published vs `A5` raw unconstrained: `published_version_violations == 0` | `P1` violations = **`0`**, `A5` raw top-1 invalid = **`86.4%`** | **`SUPPORTED`** |
| **`H4_update_economics`** | `P1` vs `B8` (`cand-03` `pluggy`, `39.611 s` mean): `dyn < 0.05×B8` AND `consol < 0.35×B8` | `dyn = 0.002324 s` (`0.0059%`, **PASS**); 3-repo `consol = 21.932 s` (`55.37%`, **FAIL**)* | **`NOT SUPPORTED`** |

*\*Scope caveat preserved verbatim: `P1` consolidation updated **all 3 seen repos** (`click+httpx+pluggy` `s0→s1`, `195` deltas + `120` replay = `315` pairs), whereas `B8` (`39.611 s` mean: `51.17 / 34.88 / 32.78 s`, `5.06 GB` VRAM) retrained `cand-03` `pluggy` alone.*

### Temporal Absence Breakdown (`test`, `n=18` no-answer)

| Method | Out-of-Scope (`n=6`) | Temporal Behavioral (`n=6`) | Temporal Explicit API (`n=6`) |
| --- | :---: | :---: | :---: |
| `B1_bm25` | `0.8333` | `0.3333` | `0.1667` |
| `B2_dense` | `0.8333` | **`0.0000`** | **`0.0000`** |
| `B3_hybrid` | `0.5000` | **`0.0000`** | **`0.0000`** |
| `B6_trained_stair` | `0.8333` | `0.1667` | **`0.6667`** |
| `A2_no_dynamic` | `0.5000` | `0.3333` | `0.5000` |
| `P1_full_adaptive` | `0.5000` | `0.3333` | `0.0000` |

**Key takeaway:** Non-parametric `B2_dense`/`B3_hybrid` win on pure semantic ranking (`0.5079` R@1 / `0.6984` R@5), yet completely miss version-specific temporal absence (`0.0%`). Meanwhile, `P1`'s `H2` failure stems from router over-reliance on dynamic memory (`188` changed symbols in `click` `s2`) suppressing parametric hits on unchanged/deleted queries. Full analysis: [`docs/research-results.md`](docs/research-results.md) and [`docs/technical-report.md`](docs/technical-report.md).

---

## Security Hardening and Supply Chain

- **Authentication & Authorization:** Argon2id password hashing, opaque HttpOnly session cookies, CSRF header enforcement (`X-STRATUM-CSRF`), login rate limiting (`429`), and **`34/34` real PostgreSQL OpenAPI allow/deny authorization tests** ([`route-authz-matrix.json`](docs/security/route-authz-matrix.json)).
- **Hardened PostgreSQL 16.16 (`db/postgres/Dockerfile`):** Pinned `postgres:16-alpine`, upgraded `busybox`/`ssl_client`, replaced Go `gosu` with pure-C `su-exec 0.3-r0`, flattened via `FROM scratch`. Runs as **`UID 70`**. Safe primary cutover from `16.6` → `16.16` completed in `118 s` downtime with identical logical MD5s (original `stratum_stratum_pgdata` retained offline for rollback).
- **Hardened Frontend (`stratum-web`):** `nginx/nginx-unprivileged:alpine` (`USER 101`), strict CSP headers, **`0` npm vulnerabilities** (runtime & dev, incl. `@vitest/coverage-v8@5.1.2`).
- **ML Runtime (`.venv-ml`):** `setuptools 78.1.0 → 84.2.1`; `safetensors` only, `trust_remote_code=False`, `local_files_only=True`, authenticated loopback sidecar (`401` on bad token).
- **Input/Export Safety:** CSV formula-injection neutralization (incl. whitespace prefixes), idempotency conflict `409`, structured JSON log redaction, and secret scan (`301` files, **`0` secrets**, positive sentinel verified).
- **Raw Trivy `0.77.0` Counts (`VulnerabilityDB` `UpdatedAt=2026-12-27T07:16:26Z`):**
  - `stratum-postgres:16-hardened`: `{'UNKNOWN': 1}`, `0` CRIT/HIGH/MED/LOW/Secrets
  - `stratum-web:latest`: `{'MEDIUM': 1}`, `0` CRIT/HIGH/LOW/Secrets
  - `.venv-ml`: `{'LOW': 1}`, `0` CRIT/HIGH/MED/Secrets
  - `stratum-api`: `{'HIGH': 53, 'MEDIUM': 83, 'LOW': 68, 'UNKNOWN': 29}`, `CRIT=0`, `secrets=0`
  - `stratum-worker`: `{'HIGH': 81, 'MEDIUM': 177, 'LOW': 138, 'UNKNOWN': 29}`, `CRIT=0`, `secrets=0`
  - Those Debian `13.8` `fixable=0` `HIGH` entries collapse to **`29` unique advisories** (`27` verified non-reachable + **`2` monitored**: `CVE-2026-146838`, `CVE-2026-8458`), plus Alpine `krb5-libs` `CVE-2026-155441` (`UNKNOWN`, `kadmind` confirmed absent). Full details: [`SECURITY.md`](SECURITY.md) and `artifacts/phase10b_cve_disposition_matrix.json`.
- **CycloneDX 1.5 SBOM:** `377` components generated and verified.

---

## Testing, Coverage, and Reproducibility Evidence

| Layer | Result | Evidence |
| --- | --- | --- |
| **Combined Python (`unit + contract + security + 8 PG files`)** | **`160 passed`, `0 failed`** (`exit 0`, `403.53 s`) · Lines **`5,477 / 6,428 = 85.21%`** (incl. `tiny_cpu_lm.py`, zero new exclusions) · Branches **`1,183 / 1,722 = 68.70%`** · Combined `81.72%` | [`scripts/run_phase11_combined_cov.sh`](scripts/run_phase11_combined_cov.sh), `artifacts/phase11_coverage/python_coverage.json` |
| **Static & Security Checks** | `mypy` strict (`83` files): **`0` errors** · `ruff check --select S`: **`All checks passed!`** | `pyproject.toml` |
| **Frontend Critical Logic (`@vitest/coverage-v8@5.1.2`)** | **`9 passed`, `0 failed`** · Lines **`145 / 145 = 100.00%`** · Stmts `160 / 160 = 100.00%` · Branches **`78 / 92 = 84.78%`** · `tsc`/`eslint`/`vite build` clean | `apps/web/coverage/coverage-summary.json` |
| **Browser E2E & WCAG 2 AA** | Playwright **`4 passed (33.1 s)`**: `P1` `C0→C3` desktop (`18.6 s`), mobile (`2.3 s`), `@axe-core/playwright` **`0/0/0/0`** across `/`, `/repositories`, `/search`, `/models`, `/benchmarks`, `/jobs` + mobile | [`tests/e2e/phase09_p1_and_mobile.spec.ts`](tests/e2e/phase09_p1_and_mobile.spec.ts), [`phase10b_a11y.spec.ts`](tests/e2e/phase10b_a11y.spec.ts) |
| **120-Run Raw Audit** | **`120/120`** raw JSONL SHA-256 matches · **`57/57`** calibrated matches · **`0`** published violations · **`108/120`** uncal matches (`12` raw `B4` `.summary.json` `metrics_uncalibrated` diffs transparently documented; `docs/research-results.md` matches raw JSONL) | [`scripts/reproduce_phase11a_full.py`](scripts/reproduce_phase11a_full.py), `artifacts/phase11a_reproduction/full_120_recomputation.json` |
| **Fresh `seed=42` GPU Rerun (no retraining)** | **`0.0` exact diff** across ALL `13/13` arm/split checks (`B2_dense`, `B3_hybrid`, `B6_trained_stair`, `B7_naive_matched`, `A2_P1_param`, `A5_no_trie_diag`) on RTX 5070 Ti (`exit 0`, `5m18s`) | `artifacts/phase11a_reproduction/fresh_inference_rerun_seed42.json` |
| **Clean-Export CPU Acceptance** | **`VERIFY_RELEASE_11A_STATUS=PASS`** (`8/8` gates: SHA verify, `873` files, fixture exact SHAs, `UID 70`, Playwright `4/4`, wheels `trained_stair`, `promote→rollback 1→2→3`, eval+CSV, exact restart IDs + post-restart job, corrupted checksum negative test) | [`scripts/verify_release_11a_full.sh`](scripts/verify_release_11a_full.sh) |
| **Clean-Export GPU Acceptance** | **`VERIFY_RELEASE_11A_GPU_STATUS=PASS`** (`401` invalid token, clean-export API→RTX 5070 Ti `trained_stair`, adapter switch `b6_stair_v3_seed42` → `p07_p1_selective_seed42`, `0` violations) | [`scripts/verify_release_11a_gpu.sh`](scripts/verify_release_11a_gpu.sh) |
| **Hosted CI** | **`NOT RUN`** (no remote configured during local development; all local CI-equivalent checks passed) | [`.github/workflows/`](.github/workflows/) |

---

## Technology Stack and Hardware

| Layer | Verified Reference Environment |
| --- | --- |
| **OS / Host** | Windows 11 (`20` logical CPUs, `31.72 GB` RAM, `~991.8 GB` free SSD) |
| **GPU (optional ML)** | NVIDIA GeForce RTX 5070 Ti (`16,303 MiB` VRAM, Blackwell `sm_120`, Driver `621.47`) |
| **App Python** | `Python 3.11.18` (`.venv`, `uv 0.14.0`, `uv.lock`), FastAPI, SQLAlchemy 2.x, Alembic, Pydantic v2, Argon2id |
| **ML Python (optional)** | `.venv-ml`: `torch 2.11.0+cu128`, `transformers 5.27.1`, `peft 0.22.0`, `safetensors 0.8.0`, `setuptools 84.2.1` |
| **Frontend** | Node `v24.16.0` (container `node:22-alpine`), React 18, TypeScript 5.7, Vite 7.3.8, TanStack Query, Vitest 5.1.2, Playwright |
| **Database & Containers** | Docker Engine `29.10.2`, Compose `v5.8.1`, `stratum-postgres:16-hardened` (`16.16`), `nginx/nginx-unprivileged:alpine` |

---

## Repository Structure

```text
STRATUM/
├── apps/
│   ├── api/                 # FastAPI /api/v1 service, auth/CSRF/rate-limit, 8 route modules, Dockerfile
│   ├── web/                 # React 18 + TS + Vite UI, OpenAPI client, Vitest coverage, nginx Dockerfile
│   └── worker/              # Lease-fenced Python worker, 5 job handlers, hardened Git Dockerfile
├── packages/
│   ├── core/                # Shared domain core: ingestion, structure, memory, retrieval, training, storage, evaluation
│   ├── sdk/                 # Typed Python 3.11 HTTP SDK (stratum-sdk wheel)
│   └── cli/                 # CLI wrapping stratum-sdk (stratum-cli wheel)
├── db/
│   ├── postgres/Dockerfile  # Hardened PostgreSQL 16.16 (su-exec, FROM scratch)
│   └── migrations/versions/ # 8 forward-only Alembic migrations (0001..0008)
├── data/
│   ├── fixtures/            # Deterministic synthetic fixture target (stratum-fixture-py, C0-C4)
│   ├── generated/           # Frozen evaluation corpora & queries (v1-v3, final_v1, final_v2)
│   └── manifests/           # Repo manifests, signed human review packets, dataset hashes
├── experiments/
│   ├── protocols/           # Frozen stratum_eval_v1.yaml + phase addenda
│   └── results/             # Raw per-query JSONL + summary JSONs (phase04..phase09_final_v2)
├── models/
│   ├── README.md            # Pinned external revisions & checkpoint SHA-256 digests
│   └── manifests/           # b4/b6/bge model manifests
├── scripts/                 # Bootstrap, smoke, fixture gen, sidecar, training, eval, cutover, release & verification
├── tests/                   # unit/, contract/, security/, integration/ (8 PG files), e2e/ (Playwright + axe)
├── docs/                    # Architecture, API, data/model cards, guides, ADRs 0001-0015, PHASE_00..11, ORIGINAL_MASTER_README.md
├── compose.yaml             # Hardened 5-service Compose stack (postgres, migrate, api, worker, web)
├── pyproject.toml / uv.lock # Python 3.11 workspace lockfile
├── CHANGELOG.md / NOTICE / LICENSE / SECURITY.md
└── dist/release/            # Frozen v1.0.0-rc.1 source zip, manifest, wheels, provenance, SHA256SUMS.txt
```

---

## Quickstart and Deployment

### Option A — Clean Source Export (Default CPU Stack, Zero Downloads)

```bash
# 1. Verify release checksums and extract into a fresh workspace
cd dist/release && sha256sum -c SHA256SUMS.txt && cd ../..
unzip dist/release/STRATUM-v1.0.0-rc.1-source.zip -d /path/to/stratum-rc1
cd /path/to/stratum-rc1

# 2. Generate fresh cryptographically random .env secrets (never printed)
bash scripts/bootstrap.sh
# If host port 8000 is occupied, set STRATUM_API_PORT=8001 in .env

# 3. Optional: regenerate deterministic local fixture Git repo (exact C0-C4 SHAs)
python scripts/generate_fixture.py

# 4. Build and start postgres, migrate (one-shot), api, worker, web
docker compose up --build -d
docker compose ps

# 5. Verify health & readiness (exits nonzero on failure)
bash scripts/smoke_test.sh
```

**Endpoints (bound strictly to `127.0.0.1`):**
- Web UI: `http://127.0.0.1:3000`
- API direct: `http://127.0.0.1:8001` (default `:8000` if free)
- Local OpenAPI docs: `http://127.0.0.1:8001/docs`
- Liveness / Readiness: `http://127.0.0.1:3000/health/live` · `http://127.0.0.1:3000/health/ready`

### Option B — Full Automated Clean-Export Acceptance (CPU & GPU)

```bash
# Full 8-gate isolated CPU clean-export verification (-p stratum-rc1a, ports 8041/3041)
bash scripts/verify_release_11a_full.sh

# Isolated RTX 5070 Ti GPU clean-export verification (-p stratum-rc1a-gpu, ports 8042/3042)
bash scripts/verify_release_11a_gpu.sh
```

### Option C — Native Development & Tests

```bash
# Python 3.11 workspace
uv sync --frozen
bash scripts/run_phase11_combined_cov.sh   # 160 tests + line/branch coverage on disposable PG 16-hardened

# Frontend (use npm.cmd on Windows PowerShell if npm.ps1 is blocked)
cd apps/web && npm ci && npm run test -- --coverage && npm run typecheck && npm run lint && npm run build

# Reproduce Phase 09 metrics & fresh seed-42 GPU inference (zero retraining)
.venv/Scripts/python.exe scripts/reproduce_phase11a_full.py --part-a
.venv-ml/Scripts/python.exe scripts/reproduce_phase11a_full.py --part-b
```

### Option D — Optional Host ML Sidecar

- **CPU Fixture Demo (zero downloads):**
  ```bash
  .venv-ml/Scripts/python.exe scripts/prepare_demo_checkpoint.py
  STRATUM_ML_SIDECAR_TOKEN="<random-secret>" \
    .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py --cpu-fixture-only --host 127.0.0.1 --port 8096
  ```
- **GPU Research Profile (RTX 5070 Ti `sm_120`, `~5.2–5.6 GB` VRAM):**
  Requires independently downloaded pinned `safetensors` revisions listed in [`models/README.md`](models/README.md) (`Qwen/Qwen2.5-Coder-1.5B-Instruct` & `BAAI/bge-small-en-v1.5`).

---

## Release Artifacts and Verification

Located under `dist/release/` (all verified by `sha256sum -c SHA256SUMS.txt`):

| File | Description | SHA-256 |
| --- | --- | --- |
| `STRATUM-v1.0.0-rc.1-source.zip` | Deterministic allowlisted source export (`873` files, `8,873,738` bytes) | `3b10b63d5515b42e5f62ec9b76edbb483a3e1453a012fc052423d1515bc1ec69` |
| `wheels/stratum_sdk-0.1.0-py3-none-any.whl` | Typed Python 3.11 HTTP SDK wheel | verified in `SHA256SUMS.txt` |
| `wheels/stratum_cli-0.1.0-py3-none-any.whl` | CLI wheel wrapping `stratum-sdk` | verified in `SHA256SUMS.txt` |
| `source_manifest.json` | Per-file SHA-256 & byte inventory (`873` entries) | verified in `SHA256SUMS.txt` |
| `BUILD_PROVENANCE.json` | Build metadata & excluded external model revisions | verified in `SHA256SUMS.txt` |
| `RELEASE_NOTES.md` | Release summary & verification notes | verified in `SHA256SUMS.txt` |

---

## Operations, Backup, and Restore

```bash
# Safe stop/start preserving all repositories, snapshots, models & evaluations
docker compose stop
docker compose start

# Consistent DB + artifact tarball backup with SHA-256 manifest
bash scripts/backup_stratum.sh

# Isolated restore rehearsal (verifies checksums, rejects tampered manifests)
bash scripts/restore_stratum_rehearsal.sh
```

> **Data Safety Warning:** Never run `docker compose down -v` on the primary deployment unless intentionally destroying all data in `stratum_stratum_pgdata_v1616`. The pre-cutover PostgreSQL `16.6` rollback volume (`stratum_stratum_pgdata`) is retained offline untouched.

See [`docs/operations.md`](docs/operations.md) and [`docs/security/backup-restore-and-incident-runbook.md`](docs/security/backup-restore-and-incident-runbook.md).

---

## Known Limitations and Local-Only Boundary

1. **Local-first loopback profile only (`127.0.0.1`):** No public TLS termination, SSO, or multi-tenant SaaS hardening is configured by default.
2. **Pretraining overlap:** Evaluated public repositories (`click`, `httpx`, `pluggy`, `itsdangerous`) likely overlap `Qwen2.5-Coder-1.5B-Instruct` pretraining. `test_unseen_repo` strictly denotes unseen by STRATUM's fine-tuned adapters and dynamic indexes.
3. **Negative research results preserved:** `H2` retention and `H4` update economics are **`NOT SUPPORTED`** on `stratum_py_real_final_v2`; `B2_dense`/`B3_hybrid` remain stronger on pure semantic ranking (though `0.0%` on version-specific temporal absence).
4. **AI-authored sample-reviewed benchmark:** `27/27` sampled rows were reviewed and signed by Prayas Kar; remaining `104` share the same builder and automated leak/mask audits.
5. **External SearchTome unavailable:** Original SearchTome benchmark artifacts (`arXiv:2609.03874`) are expired; STRATUM evaluates an independent reproducible adaptation per [ADR-0005](docs/adr/ADR-0005-dataset-evaluation-and-licensing.md).
6. **Raw `B4` summary field note:** `12` raw `B4_dsi_*` `.summary.json` files store `metrics_uncalibrated` with a threshold artifact; `docs/research-results.md` reports the true recomputed JSONL values, and frozen raw files remain untouched.
7. **Unfixed upstream advisories monitored:** `CVE-2026-146838`, `CVE-2026-8458` (Debian `13.8`, `fixable=0`), and `CVE-2026-155441` (Alpine `krb5-libs`, `kadmind` absent) — verified mitigations documented in [`SECURITY.md`](SECURITY.md).
8. **Hosted CI:** `NOT RUN` (no remote configured during development).

---

## Documentation Index

| Document | Purpose |
| --- | --- |
| [`docs/user-guide.md`](docs/user-guide.md) | All 9 UI screens, core evolution workflow, CLI/SDK usage, troubleshooting |
| [`docs/setup.md`](docs/setup.md) | Reference hardware, clean-export quickstart, CPU/GPU profiles |
| [`docs/deployment.md`](docs/deployment.md) | Hardened Compose topology, isolated stacks, ML sidecar |
| [`docs/operations.md`](docs/operations.md) | Health checks, migrations, backups, monitored CVEs |
| [`docs/architecture.md`](docs/architecture.md) · [`docs/algorithms.md`](docs/algorithms.md) · [`docs/data-model.md`](docs/data-model.md) · [`docs/api.md`](docs/api.md) | Deep engineering design specifications |
| [`docs/technical-report.md`](docs/technical-report.md) · [`docs/research-results.md`](docs/research-results.md) · [`docs/research-methodology.md`](docs/research-methodology.md) | Scientific methodology, full benchmark tables, Holm-Bonferroni stats |
| [`docs/reproducibility-report.md`](docs/reproducibility-report.md) | Frozen digests, recomputation parity, coverage, DB integrity |
| [`docs/data-card.md`](docs/data-card.md) · [`docs/model-card.md`](docs/model-card.md) · [`models/README.md`](models/README.md) | Dataset provenance, model cards, pinned revisions |
| [`docs/threat-model.md`](docs/threat-model.md) · [`SECURITY.md`](SECURITY.md) | Threat model (`T-01`–`T-15`), controls, vulnerability reporting |
| [`docs/adr/`](docs/adr/README.md) | Architecture Decision Records (`ADR-0001`–`ADR-0015`) |
| [`docs/phases/`](docs/phases/) | All 12 phase closure reports (`PHASE_00.md`–`PHASE_11.md`) |
| [`docs/requirements-traceability.md`](docs/requirements-traceability.md) | Complete requirement-to-evidence matrix |
| [`CHANGELOG.md`](CHANGELOG.md) · [`NOTICE`](NOTICE) · [`CONTRIBUTING.md`](CONTRIBUTING.md) | History, third-party notices, contribution guidelines |
| [`docs/specification/ORIGINAL_MASTER_README.md`](docs/specification/ORIGINAL_MASTER_README.md) | Verbatim archived Phase 00 master contract |

---

## License, Third-Party Notices, and References

- **License:** Original STRATUM source code and documentation are licensed under the **Apache License, Version 2.0** ([`LICENSE`](LICENSE)). Third-party repositories (`click`, `httpx`, `pluggy`, `itsdangerous`), base models (`Qwen2.5-Coder-1.5B-Instruct`, `bge-small-en-v1.5`), and runtime packages retain their own licenses — see [`NOTICE`](NOTICE).

### Key Research References

1. Kumar et al., [STAIR (Structure Aware Information Retriever)](https://arxiv.org/abs/2609.03874), 2026.
2. Tay et al., [Transformer Memory as a Differentiable Search Index](https://arxiv.org/abs/2202.06991), 2022.
3. Wang et al., [A Neural Corpus Indexer for Document Retrieval](https://arxiv.org/abs/2206.02743), 2022.
4. Mehta et al., [DSI++: Updating Transformer Memory with New Documents](https://research.google/pubs/dsi-updating-transformer-memory-with-new-documents/), 2023.
5. Kim et al., [Exploring the Practicality of Generative Retrieval on Dynamic Corpora](https://aclanthology.org/2024.emnlp-main.755/), 2024.
6. Den et al., [ICICLE: Expanding Retrieval with In-Context Documents](https://aclanthology.org/2026.findings-emnlp.213/), 2026.
7. Mekonnen et al., [A Parametric Memory Head for Continual Generative Retrieval](https://arxiv.org/abs/2604.23388), 2026.
8. Zhang et al., [Model Editing for New Document Integration in Generative Information Retrieval](https://arxiv.org/abs/2603.02773), 2026.
9. Liu et al., [RepoBench: Benchmarking Repository-Level Code Auto-Completion Systems](https://arxiv.org/abs/2306.03091), 2023.
10. Ouyang et al., [RepoGraph: Enhancing AI Software Engineering with Repository-level Code Graph](https://arxiv.org/abs/2410.14684), 2024.
