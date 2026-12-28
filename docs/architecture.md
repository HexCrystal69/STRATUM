# STRATUM System Architecture

> **Status:** Phase 00 specification (`PROPOSED` architecture implementing [README.md](../README.md) Sections 2–6 and 10). No runtime services, database schemas, or model pipelines have been implemented yet.

## 1. Architectural Goals & Non-Goals

STRATUM is a **local-first, full-stack, version-consistent continual generative retrieval platform** for evolving Python software repositories. It is deliberately **not** a chatbot, coding agent, generic vector-RAG wrapper, or general-purpose graph intelligence product.

Core architectural properties:
1. **Immutable Snapshot Grounding:** Every indexed object, trie entry, dynamic memory entry, and evidence span is bound to an immutable full 40-character Git commit SHA and an atomic `index_generation_id`.
2. **True Parametric Core:** A genuinely trained STAIR-style causal LM maps natural-language queries and structural context directly to structural symbol addresses; it is independently runnable and evaluated separately from baselines and dynamic memory.
3. **Version-Consistent Continual Adaptation:** Added, modified, moved, renamed, and deleted symbols flow into version-scoped dynamic memory immediately upon ingestion without rebuilding model weights on every commit. Budgeted QLoRA/LoRA consolidation with replay updates parametric memory asynchronously behind validation and compatibility gates.
4. **Defense-in-Depth Post-Validation:** The generative model only proposes identifiers. Mandatory post-generation authorization, snapshot membership, active-status, and content-hash checks gate every returned result and evidence payload.
5. **Durable Asynchronous Execution:** PostgreSQL is the sole source of truth for metadata, jobs, leases, index generations, checkpoints, and evaluation provenance. Content-addressed local artifact storage holds immutable blobs, trie artifacts, adapters, and run manifests.

## 2. System Component Diagram

```mermaid
flowchart TD
    subgraph Clients["Clients (Untrusted Boundary)"]
        UI["React + TypeScript SPA<br/>(apps/web)"]
        CLI["CLI (stratum_cli)"]
        SDK["Python SDK (stratum_sdk)"]
    end

    subgraph Edge["HTTP / Proxy Layer"]
        PROXY["Same-Origin Reverse Proxy<br/>(nginx / Compose)"]
        API["FastAPI Service<br/>(apps/api, /api/v1)"]
    end

    subgraph Security["Auth & Access Control"]
        AUTH["Session / Token Auth<br/>+ Repo RBAC Policy"]
    end

    subgraph Persistence["Durable State & Artifacts"]
        PG[("PostgreSQL<br/>Source of Truth + Job Queue")]
        ART[("Content-Addressed Artifact Store<br/>(staged -> atomic publish)")]
    end

    subgraph Worker["Background Worker (apps/worker, Non-Root, Isolated)"]
        QUEUE["Lease/Heartbeat Job Runner"]
        GIT["Hardened Git Reader<br/>(no hooks/submodules/exec)"]
        PARSER["Tree-sitter Python + AST Parser"]
        INDEX["Structural Hierarchy, Lineage<br/>& Incremental Diff Engine"]
        TRIE["Snapshot-Scoped Token Trie Builder"]
        DYN["Version-Scoped Dynamic Memory"]
        TRAIN["LoRA/QLoRA Trainer,<br/>Replay & Consolidation"]
        EVAL["Frozen Benchmark & Gate Evaluator"]
    end

    subgraph Serving["Retrieval Engine (packages/core)"]
        ROUTER["Adaptive Retrieval Router<br/>(snapshot + generation pinned)"]
        STAIR["Trained STAIR Parametric Retriever<br/>(constrained trie decoding)"]
        BASE["Baseline Retrievers<br/>(BM25, Dense FAISS, Hybrid, DSI, ZS)"]
        VAL["Post-Validation & Evidence Resolver<br/>(auth + snapshot + active + hash)"]
    end

    UI --> PROXY
    CLI --> API
    SDK --> API
    PROXY --> API
    API --> AUTH
    AUTH --> PG
    API --> ROUTER
    API --> ART

    QUEUE <--> PG
    QUEUE --> GIT
    GIT --> PARSER
    PARSER --> INDEX
    INDEX --> PG
    INDEX --> TRIE
    INDEX --> DYN
    TRIE --> ART
    DYN --> PG
    TRAIN --> ART
    TRAIN --> PG
    EVAL --> ART
    EVAL --> PG

    ROUTER --> STAIR
    ROUTER --> DYN
    ROUTER --> BASE
    STAIR --> TRIE
    STAIR --> VAL
    DYN --> VAL
    BASE --> VAL
    PG --> VAL
    ART --> VAL
    VAL --> API
```

## 3. Component Responsibilities & State Ownership

| Component | Package / App | Owns State? | Responsibility |
| --- | --- | --- | --- |
| React SPA | `apps/web` | Ephemeral UI cache only (TanStack Query) | Auth flows, repo/snapshot/diff exploration, retrieval workspace, evidence viewer, job monitor, model registry, benchmark lab. Typed strictly from OpenAPI. |
| CLI & SDK | `packages/cli`, `packages/sdk` | Local auth token/profile only (opt-in) | Scriptable access to `/api/v1` with identical auth, validation, and contracts as the web UI. |
| FastAPI Service | `apps/api` | Stateless (reads/writes PG & read-only artifacts) | Authentication, authorization, strict DTO validation, rate limiting, request IDs, job enqueueing, snapshot-pinned query orchestration, evidence resolution, readiness/health. |
| PostgreSQL | `db/` | **Authoritative metadata & queue** | Users, sessions, memberships, repositories, immutable snapshots, `symbol_lineages`, `symbol_versions`, `structural_edges`, `changes`, `dynamic_memory` index rows, `index_generations`, `checkpoints`, `jobs`, `evaluation_runs`, `metrics`, `audit_events`. |
| Artifact Store | `artifacts/` | **Authoritative immutable binary assets** | Content-addressed (SHA-256) source blob caches, serialized snapshot token tries, FAISS baseline indexes (baseline only), LoRA/QLoRA adapters, tokenizer/config snapshots, evaluation raw outputs, run manifests. Written to `.staging/` and atomically renamed after checksum verification. |
| Background Worker | `apps/worker` | Ephemeral compute; persists via PG & Artifact Store | Polls DB job queue with row-level leases (`FOR UPDATE SKIP LOCKED`), heartbeats, cancellation checks, bounded retries, hardened Git ingestion, parsing, lineage diffing, trie build, training, consolidation, and evaluation. |
| Core Library | `packages/core` | Pure domain logic / adapters | Parser interface + Python Tree-sitter/AST, identity & lineage resolver, incremental diff, prefix trie, constrained decoder, STAIR model wrapper, baselines (B1–B5), dynamic memory, router, calibration/abstention, validation, metrics & stats. |

**Single-writer rule for published pointers:** Only committed PostgreSQL transactions promote an `index_generation` to `active`/`published` or promote a `checkpoint` to `active` for a repository namespace. Artifacts must be fully written, fsynced, and SHA-256 verified **before** the DB transaction flips visibility.

## 4. End-to-End Data Flows

### 4.1 Immutable Repository Ingestion & Atomic Index Publication

```mermaid
sequenceDiagram
    participant U as User / CLI
    participant A as FastAPI
    participant P as PostgreSQL
    participant W as Worker
    participant G as Hardened Git Reader
    participant S as Artifact Store

    U->>A: POST /api/v1/repositories/{id}/sync (ref, Idempotency-Key)
    A->>P: Authorize repo scope + verify idempotency key
    A->>P: Insert job (status=queued) + audit_event
    A-->>U: 202 Accepted {job_id}

    W->>P: Claim job (lease_owner, lease_expires_at, attempt++)
    W->>G: Fetch/resolve ref -> full immutable commit_sha (no hooks/submodules/exec)
    G-->>W: Verified commit metadata + first-parent chain + blob stream
    W->>W: Parse Python files (Tree-sitter + AST), compute hashes & ranges
    W->>P: Stage snapshot, symbol_versions, lineages, edges, changes (state=staging)
    W->>S: Write snapshot trie & dynamic delta bundle to staging path + SHA-256
    S-->>W: Atomic rename to content-addressed path
    W->>P: Run integrity checks (unique addresses, no dangling refs, hash match)
    alt Validation succeeds
        W->>P: TX: create index_generation (published), update dynamic_memory, mark snapshot=ready, job=succeeded
    else Validation or parse fatal failure
        W->>P: TX: mark index_generation=failed, snapshot=failed, job=failed (prior generation untouched)
    end
```

### 4.2 Snapshot-Pinned Retrieval & Post-Validation

```mermaid
sequenceDiagram
    participant U as User / CLI
    participant A as FastAPI
    participant P as PostgreSQL
    participant R as Adaptive Router
    participant M as STAIR + Trie
    participant D as Dynamic Memory
    participant V as Post-Validator
    participant S as Artifact Store

    U->>A: POST /api/v1/retrieval/query (repo_id, ref/sha, query, mode, top_k)
    A->>P: Authenticate & authorize repo + snapshot
    A->>P: Pin {resolved_commit_sha, index_generation_id, checkpoint_id} in read view
    alt Model unavailable for parametric/stratum mode
        A-->>U: 503 MODEL_UNAVAILABLE (no silent fallback)
    end
    A->>R: Dispatch pinned query context
    par Mode-appropriate paths
        R->>M: Load snapshot-scoped trie + compatible adapter -> constrained beam top-k
        M-->>R: Raw candidate addresses + logprob scores
    and Dynamic path (stratum only)
        R->>D: Query version-scoped changed/new symbols valid at index_generation_id
        D-->>R: Candidate symbol_version_ids + transparent lexical/structural scores
    end
    R->>R: Calibrate / rank-fuse scores & compute abstention signal
    R->>V: Candidate list + pinned {repo_id, commit_sha, index_generation_id, caller_scope}
    V->>P: Verify each candidate: same repo, active in snapshot, auth scope, hash match
    V-->>A: Validated top-k results (or abstained=true) + trace metadata
    A-->>U: 200 OK (ranks, provenance, scores, validation_status, latency_ms)

    opt Evidence inspection
        U->>A: GET /api/v1/repositories/{id}/snapshots/{sha}/symbols/{symbol_version_id}
        A->>P: Re-verify auth + snapshot membership + byte span + content_hash
        A->>S: Read pinned inert blob slice (bounded size)
        A-->>U: 200 OK (escaped text, path, line span, hash, commit_sha)
    end
```

### 4.3 Selective Consolidation & Rollback Lifecycle

1. User with `admin`/`maintainer` scope requests `POST /api/v1/training/consolidations` targeting a repository namespace, base checkpoint, and permitted pre-cutoff commit range (never test queries/labels).
2. Worker verifies GPU concurrency policy and builds incremental training examples + bounded replay set strictly from `train` split / permitted historical data.
3. Worker trains a candidate LoRA/QLoRA adapter in isolation, records config, seeds, hyperparameters, hardware stats, loss curve, and artifact SHA-256.
4. Worker runs **validation-split-only** gate checks (compatibility, invalid ID rate, retention delta, acquisition gain, latency/memory budget). Held-out `test` split is never touched by promotion logic.
5. Candidate checkpoint is registered as `candidate` (never auto-serving). Promotion (`POST /api/v1/models/{id}/promote`) verifies gate status, checks compatibility with target base/tokenizer/namespace, records an `audit_events` row, and atomically flips `active_checkpoint_id`.
6. Rollback (`POST /api/v1/models/{id}/rollback`) verifies target prior checkpoint integrity and compatibility, atomically restores the pointer, and invalidates in-memory serving cache for that namespace.

## 5. System Invariants (Non-Negotiable)

| ID | Invariant | Enforcement Layer | Failure Mode Prevented |
| --- | --- | --- | --- |
| `INV-01` | **No cross-repository evidence:** A query scoped to repo `R1` can never return symbols, dynamic memory entries, checkpoints (private), or source text belonging to repo `R2`. | Auth middleware, SQL composite FKs/filters, namespace-keyed dynamic memory & tries, post-validator. | Cross-tenant / cross-repo data leakage (IDOR/BOLA). |
| `INV-02` | **No cross-snapshot evidence:** Every returned symbol version and source slice must belong to the exact `resolved_commit_sha` and pinned `index_generation_id` for the entire request. | Pinned request context, immutable snapshot rows, post-validator, blob hash check. | Temporal tearing during concurrent sync, stale line numbers. |
| `INV-03` | **Deleted-symbol exclusion at new snapshots:** A symbol deleted in commit `B` is never marked active or returned when querying `B`. It remains retrievable only when explicitly querying an authorized historical snapshot `A` where it existed. | Snapshot active-membership set, snapshot-scoped trie, dynamic memory `valid_from`/`valid_to` bounds, post-validator. | Dangling/deleted symbol citations in current code. |
| `INV-04` | **No premature publication:** Neither a staged/failed `index_generation` nor an unvalidated/unpromoted `checkpoint` may be visible to normal queries. | Two-phase artifact write + atomic PG status flip; explicit `state = 'published'` query predicate. | Partial/corrupt index serving, broken model swap. |
| `INV-05` | **No test-data leakage:** Final held-out `test` queries, labels, and future commits beyond the training cutoff never enter training, replay, routing calibration, abstention thresholding, or checkpoint promotion. | Split manifests with commit-cutoff guards, manifest hash verification, automated leakage tests (Phase 04/07/09). | Inflated/invalid benchmark claims. |
| `INV-06` | **No model-generated unauthorized action:** The model produces ranked candidate identifier token sequences only. It holds no shell, SQL, filesystem, Git, or network tools. | Architecture separation + strict post-validator + inert UI rendering. | Prompt injection escalating to tool execution or privilege bypass. |
| `INV-07` | **No fabricated source content:** Source text is retrieved exclusively from the immutable content-addressed Git blob verified by `content_hash` and line span—never generated or paraphrased by an LLM. | Dedicated evidence endpoint reading pinned artifact store with byte-span & SHA-256 verification. | Hallucinated code shown as factual evidence. |
| `INV-08` | **No silent mode fallback:** If a requested retrieval mode (e.g., `trained_stair`, `stratum`) lacks a ready compatible checkpoint, the API returns `503 MODEL_UNAVAILABLE` rather than silently serving BM25 or dense results. | Strict router contract + explicit `mode` and `model_checkpoint_id` fields in response. | Misrepresented retrieval provenance. |
| `INV-09` | **Trie is not a security or relevance control:** A constrained prefix trie prevents syntactically/membership-invalid token generation *only when correctly implemented* against the snapshot namespace. It never replaces authorization, content-hash checking, score calibration, or abstention. | Explicit separation between decoding (`trie.py`) and policy/evidence checking (`validation.py`). | Over-reliance on decoding constraints for security or quality. |
| `INV-10` | **Retrieval deletion ≠ machine unlearning:** Removing a symbol or snapshot from active retrieval indexes excludes it from query outputs; it does **not** erase information memorized inside previously trained parametric weights or LoRA adapters. | Documentation, API deletion workflow reporting artifact/checkpoint disposition, retention policy. | False privacy/compliance claims about unlearning. |

## 6. Supported Concurrency & Resource Boundaries

- **Query vs. Sync:** Concurrent reads pin an existing `published` `index_generation_id` at request start. New syncs write to a distinct generation ID; old generations are retained for a configurable grace window before garbage collection so in-flight requests never fail mid-read.
- **Query vs. Training/Consolidation (Single-GPU Target):** The target workstation has one RTX 5070 Ti (16 GB VRAM). Training/consolidation jobs execute under a single-slot GPU lease (`gpu_exclusive` or declared VRAM cap). During exclusive training, the API remains responsive for health, metadata, browsing, and non-GPU baselines; GPU-backed parametric serving returns `503` with retry guidance (`MODEL_BUSY`) if VRAM cannot accommodate co-residency, rather than OOM-crashing either process. Policy details are documented in [ADR-0001](adr/ADR-0001-model-selection-and-hardware-strategy.md) and [ADR-0004](adr/ADR-0004-platform-stack-persistence-and-auth.md).
- **Worker Crashes & Restarts:** Every job uses a lease timeout and periodic heartbeat. On restart, expired `running` jobs are safely recovered (idempotent staging cleanup, bounded retry counter up to `max_attempts`, terminal `failed` if exhausted).

## 7. Deployment Profiles

1. **Smoke Profile (`compose.yaml --profile smoke`):** Single-node PostgreSQL + FastAPI + Worker + React/nginx. Uses a tiny, deterministic, genuinely trained CPU-compatible demo checkpoint over the deterministic multi-commit fixture. No GPU required; does not represent research accuracy.
2. **GPU Research/Workstation Profile (`compose.yaml -f compose.gpu.yaml --profile gpu`):** Adds NVIDIA container runtime passthrough (requires WSL2/Linux GPU runtime validation in Phase 01/05), CUDA availability assertion at startup (no silent CPU fallback for GPU jobs), and declared VRAM policy.
3. **Native Development Profile:** Local Python venv (see [setup.md](setup.md) regarding Python 3.10 vs 3.11) + Node/Vite + local PostgreSQL/Docker DB for rapid iteration.
