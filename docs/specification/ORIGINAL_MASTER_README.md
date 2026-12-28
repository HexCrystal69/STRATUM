# STRATUM

**Version-Consistent Continual Structure-Aware Generative Retrieval for Evolving Software Repositories**

Research-oriented AI infrastructure • Full-stack application • Generative information retrieval • Continual learning

> **Status:** Project specification / implementation pending. Every checkbox is intentionally unchecked. This document is the master implementation contract, not a claim that the system, experiments or deployment already exist.

## 1. Objective

Build an end-to-end retrieval platform that learns meaningful software repository structure, retrieves exact source-code symbols using a trained STAIR-style generative retriever, and adapts to repository evolution without rebuilding its model for every commit.

A user must be able to open the web application, import an authorized repository, select a version, train or load a compatible retrieval checkpoint, submit a natural-language query, inspect real ranked results with source evidence, ingest a later commit, and compare retrieval behavior before and after the update. The backend must perform the actual parsing, indexing, inference, version validation and evaluation. The frontend must display real backend state and results.

### Research question

Can a version-constrained, structure-aware generative retriever combining parametric memory, a versioned dynamic memory, and selective consolidation retain retrieval quality on unchanged code while adapting economically to additions, edits, moves, renames and deletions?

### Proposed contributions (to be validated, not assumed novel)

- **Version-stable structural identities:** repository, snapshot, symbol lineage and version-specific structural address.
- **True generative retrieval:** supervised training maps queries and structural context to symbol addresses; the model generates ranked identifiers rather than merely describing dense-search results.
- **Continual indexing:** incremental structural updates and a dynamic memory for recent or changed symbols.
- **Selective memory consolidation:** budgeted adapter updates with replay, acceptance checks and rollback.
- **Version-consistent decoding:** restrict generation and evidence resolution to symbols active in the requested, authorized snapshot; allow abstention.
- **Reproducible evaluation:** a chronological, leakage-controlled repository evolution benchmark with explicit update costs and correctness metrics.

### Non-goals

- A generic chatbot, AI code-writing agent, autonomous executor, or ordinary vector-RAG application.
- Automatically modifying repositories, running imported code, or executing repository tests or hooks.
- Claiming perfect semantic retrieval, universal language support, machine unlearning, guaranteed research publication, or superiority before experiments.
- Adding unrelated product features that delay the core engine. Code dependency edges are useful structural metadata; a separate general-purpose graph intelligence engine is out of scope.

## 2. Scope and design decisions

| Topic | Initial scope |
| --- | --- |
| Source languages | Python first; parser interface permits additional languages after core acceptance. |
| Repositories | Public or explicitly authorized Git repositories, with licensed data and opt-in parametric training. |
| Version semantics | Immutable full Git commit SHAs; experimental evolution uses one explicitly selected first-parent chain. Additional branch snapshots are only queryable after explicit ingestion. Never assume timestamps define Git ancestry. |
| Structural unit | Module/file, class, method and function; nested symbols and duplicate names must be disambiguated. |
| User input | Natural-language retrieval queries, repository ID, commit SHA or a ref resolved to an immutable ingested SHA, top-k, explicit retrieval mode. |
| Output | Ranked symbol references, paths, ranges, source evidence, commit SHA, retrieval mode, confidence/score type, validation status and latency. |
| Model | Start with a small compatible open-weight causal LM (target Qwen-family 1.5–4B class or equivalent), then test a larger 4–8B model only if profiling permits. Select exact model, revision and license in Phase 0. |
| Infrastructure | Local-first. Single-node Docker Compose deployment and NVIDIA GPU training/inference profile; CPU smoke profile with an actual small trained checkpoint. |
| Hardware | Target: Intel i7-12700K, RTX 5070 Ti 16 GB VRAM, 32 GB RAM; measure actual memory and runtime rather than assuming a model fits. |
| Retrieval modes | BM25, dense, hybrid baseline, DSI-style, structural zero-shot, trained STAIR, STRATUM. Modes must be labeled; no silent fallback. |
| Storage | PostgreSQL as durable source of truth; local content-addressed artifact storage; PostgreSQL-backed persistent job queue; FAISS for dense baseline only. |
| Security boundary | Scoped access checks before every operation and evidence lookup; untrusted repository content remains inert; no credentials or source code sent to external model APIs by default. |
| Interface | Real FastAPI backend, typed React/TypeScript frontend, background Python worker, CLI and Python SDK. |

### Definition of a complete system

- [ ] Reproducible clean installation and startup.
- [ ] Frontend and backend both run and communicate through the real versioned API.
- [ ] At least one real trained STAIR-style model is used end-to-end; a zero-shot prompt or vector-only system does not satisfy this requirement.
- [ ] Real commit changes update structural and dynamic indexes, with historical retrieval retained.
- [ ] Validated version-aware retrieval, selective consolidation, rollback and honest baseline comparison.
- [ ] All mandatory phase gates pass with saved evidence; unresolved critical issues block release.

## 3. System architecture

```mermaid
flowchart TD
    UI[React web application] --> API[FastAPI API]
    CLI[CLI and Python SDK] --> API
    API --> AUTH[Authentication and repository authorization]
    AUTH --> PG[(PostgreSQL: repositories, snapshots, symbols, jobs)]
    AUTH --> W[Persistent background worker]
    W --> G[Git acquisition and immutable snapshot]
    G --> P[Tree-sitter / Python AST parser]
    P --> I[Structural index and lineage resolver]
    I --> PG
    I --> D[Version-scoped dynamic memory]
    I --> T[Training data and checkpoint pipeline]
    T --> M[Trained parametric STAIR retriever]
    D --> R[Adaptive retrieval router]
    M --> R
    R --> C[Version-constrained identifier decoding]
    PG --> C
    C --> V[Authorization, snapshot and evidence validation]
    V --> API
    W --> E[Benchmark and consolidation jobs]
    E --> A[(Versioned artifacts and run manifests)]
    E --> PG
```

### 3.1 Ingestion and identity

The worker reads Git objects or a hardened, isolated snapshot; it never executes imported repository code. Parse supported files into a hierarchy:

```text
repository@commit_sha
  package/
    auth/
      tokens.py
        TokenService
          validate_token
          refresh_token
```

Store an immutable symbol version record and a stable lineage ID separately from the human-readable address. A rename/move may retain identity only with deterministic, auditable matching; ambiguous matches become explicit new lineages rather than fabricated continuity. Qualified names, kind, parent, file, range and content hash identify source versions. Duplicate paths, overload-like cases and nested functions must resolve without collision. Content SHA and exact commit determine evidence, not the latest working tree.

### 3.2 Retrieval algorithm

1. Authenticate caller and authorize repository and requested snapshot.
2. Resolve an allowed ref to a fixed indexed commit SHA; load only that snapshot's valid identifier namespace and permitted content.
3. Generate candidate structural addresses from the trained STAIR-style model using a version-scoped prefix trie and bounded decoding (top-k unique candidates).
4. Route to recent/changed-symbol dynamic memory where necessary, with explicit version-scoped candidate selection; allow retrieval from both paths when appropriate.
5. Rank or fuse candidates with calibrated, versioned scores. Do not compare raw scores from incompatible methods without calibration or rank fusion.
6. Enforce repository, snapshot, authorization, active-symbol membership and source hash checks after generation. Apply the same checks to dynamic and baseline results.
7. Resolve source references from the requested snapshot, emit ranked evidence, or abstain if no evidence is valid or confidence is below the validated threshold.
8. Record trace metadata (route, model/checkpoint, index generation, latency and rejection reason) without logging secrets or private source unnecessarily.

The dynamic path may use lexical or structural candidate selection; disclose this in the method and ablations. The parametric path must be independently runnable and evaluated. A trie can prevent invalid identifiers under correct implementation; it cannot guarantee relevance or replace authorization.

### 3.3 Continual updates and rollback

- New commit ingestion stages immutable data, computes a structural diff from the prior indexed snapshot, updates active membership and dynamic memory, and publishes a new index generation atomically.
- Added and changed symbols enter the dynamic memory; deleted symbols are inactive at new snapshots but may remain accessible at authorized historical snapshots. Renamed symbols get new snapshot-specific addresses.
- Concurrent queries are pinned to a snapshot and index generation for their entire request. Staged or failed generations must never be visible as committed state.
- Consolidation trains a candidate adapter using permitted incremental samples plus a bounded replay set. It must pass evaluation and compatibility gates before promotion. Retain previous compatible checkpoint and index manifests for rollback.
- Deletion of a symbol from retrieval is not machine unlearning. A request to purge private data must also cover checkpoints, training sets and artifacts as applicable; never claim that masking output removes memorized information.

## 4. Technology stack

| Layer | Selection |
| --- | --- |
| Language | Python 3.11; TypeScript |
| API | FastAPI, Pydantic, Uvicorn, generated OpenAPI |
| Frontend | React + Vite + TypeScript, TanStack Query, React Router, accessible component styles, chart library |
| Persistence | PostgreSQL, SQLAlchemy 2.x, Alembic |
| Jobs | Dedicated Python worker with durable DB jobs, leases/heartbeats, bounded retries and cancellation checkpoints |
| Git and parsing | Git CLI with argument arrays and hardened config; Tree-sitter Python grammar and Python AST |
| Models | PyTorch, Transformers, PEFT, Accelerate, BitsAndBytes on supported NVIDIA environment |
| Retrieval | Custom STAIR training/inference, token trie, BM25, FAISS/sentence-transformers baseline |
| Training | QLoRA/LoRA, controlled replay, tracked hyperparameters and reproducible checkpoints |
| Experiments | MLflow or local tracking store (no mandatory hosted service), pandas, NumPy |
| Tests | Pytest, Hypothesis, Vitest, React Testing Library, Playwright |
| Quality | Ruff, mypy (typed core), ESLint, TypeScript checks, locked dependency sets |
| Packaging | Docker, Docker Compose, GitHub Actions, Python package and CLI |
| Observability | Structured redacted logs, request IDs, health/readiness, metrics |

Exact package versions, model revisions and licenses will be pinned after compatibility checks. GPU containers require a working NVIDIA runtime; CPU smoke mode is explicitly smaller and is not a substitute for research experiments.

## 5. Target repository structure

This is the intended structure. Create files only when their implementation phase requires them; do not populate it with empty modules or placeholder tests.

```text
STRATUM/
├── README.md
├── LICENSE
├── CONTRIBUTING.md
├── SECURITY.md
├── CHANGELOG.md
├── .gitignore
├── .dockerignore
├── .env.example
├── .editorconfig
├── pyproject.toml
├── uv.lock
├── compose.yaml
├── compose.gpu.yaml
├── Makefile
├── .github/
│   └── workflows/
│       ├── ci.yml
│       ├── security.yml
│       └── release.yml
├── apps/
│   ├── api/
│   │   ├── Dockerfile
│   │   └── stratum_api/
│   │       ├── main.py
│   │       ├── config.py
│   │       ├── dependencies.py
│   │       ├── middleware/
│   │       ├── auth/
│   │       ├── schemas/
│   │       └── routes/
│   │           ├── health.py
│   │           ├── repositories.py
│   │           ├── snapshots.py
│   │           ├── symbols.py
│   │           ├── retrieval.py
│   │           ├── jobs.py
│   │           ├── training.py
│   │           ├── models.py
│   │           └── evaluations.py
│   ├── worker/
│   │   ├── Dockerfile
│   │   └── stratum_worker/
│   │       ├── main.py
│   │       ├── queue.py
│   │       ├── lifecycle.py
│   │       └── handlers/
│   │           ├── ingestion.py
│   │           ├── training.py
│   │           ├── consolidation.py
│   │           └── evaluation.py
│   └── web/
│       ├── Dockerfile
│       ├── nginx.conf
│       ├── package.json
│       ├── package-lock.json
│       ├── tsconfig.json
│       ├── vite.config.ts
│       ├── index.html
│       ├── public/
│       └── src/
│           ├── main.tsx
│           ├── App.tsx
│           ├── api/
│           │   ├── client.ts
│           │   └── generated/
│           ├── components/
│           ├── layouts/
│           ├── features/
│           │   ├── auth/
│           │   ├── repositories/
│           │   ├── snapshots/
│           │   ├── structure/
│           │   ├── search/
│           │   ├── jobs/
│           │   ├── training/
│           │   └── evaluation/
│           ├── pages/
│           ├── styles/
│           └── test/
├── packages/
│   ├── core/
│   │   └── stratum_core/
│   │       ├── config.py
│   │       ├── types.py
│   │       ├── errors.py
│   │       ├── storage/
│   │       ├── ingestion/
│   │       │   ├── git_reader.py
│   │       │   ├── snapshot.py
│   │       │   ├── limits.py
│   │       │   └── parsers/
│   │       ├── structure/
│   │       │   ├── hierarchy.py
│   │       │   ├── identifiers.py
│   │       │   ├── lineage.py
│   │       │   └── incremental.py
│   │       ├── retrieval/
│   │       │   ├── interfaces.py
│   │       │   ├── stair.py
│   │       │   ├── trie.py
│   │       │   ├── decoding.py
│   │       │   ├── router.py
│   │       │   ├── validation.py
│   │       │   └── baselines/
│   │       ├── memory/
│   │       │   ├── dynamic.py
│   │       │   ├── replay.py
│   │       │   └── consolidation.py
│   │       ├── training/
│   │       │   ├── dataset.py
│   │       │   ├── trainer.py
│   │       │   ├── checkpoints.py
│   │       │   └── promotion.py
│   │       └── evaluation/
│   │           ├── splits.py
│   │           ├── metrics.py
│   │           ├── runner.py
│   │           └── statistics.py
│   ├── sdk/
│   │   └── stratum_sdk/
│   └── cli/
│       └── stratum_cli/
├── db/
│   ├── alembic.ini
│   └── migrations/
├── configs/
│   ├── smoke.yaml
│   ├── training/
│   ├── retrieval/
│   └── evaluation/
├── data/
│   ├── README.md
│   ├── manifests/
│   ├── fixtures/
│   └── generated/              # ignored; never commit private source
├── models/
│   ├── README.md
│   └── manifests/              # metadata only; weights ignored
├── experiments/
│   ├── README.md
│   ├── protocols/
│   ├── scripts/
│   └── results/                # publishable manifests/results only
├── artifacts/                  # ignored local run/checkpoint storage
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   ├── property/
│   ├── security/
│   ├── regression/
│   ├── benchmark/
│   ├── e2e/                    # Playwright browser tests
│   └── fixtures/
├── scripts/
│   ├── bootstrap.sh
│   ├── bootstrap.ps1
│   ├── seed_fixture.py
│   ├── prepare_demo_checkpoint.py
│   ├── generate_api_types.sh
│   ├── smoke_test.sh
│   ├── backup.sh
│   ├── restore.sh
│   └── verify_release.sh
├── infra/
│   ├── docker/
│   └── reverse-proxy/
└── docs/
    ├── architecture.md
    ├── setup.md
    ├── api.md
    ├── data-model.md
    ├── algorithms.md
    ├── research-methodology.md
    ├── model-card.md
    ├── data-card.md
    ├── threat-model.md
    ├── deployment.md
    ├── operations.md
    ├── user-guide.md
    ├── limitations.md
    ├── adr/
    └── phases/
        ├── PHASE_00.md
        ├── ...
        └── PHASE_11.md
```

## 6. Full-stack contract

### Backend and API

All public application routes are versioned under `/api/v1`; OpenAPI is the source of truth for request/response DTOs. Health routes may be unauthenticated, but must not reveal sensitive implementation details. Use scoped authentication (secure session or token design selected and documented in Phase 0), strict Pydantic validation, parameterized database queries and consistent error responses.

| Method | Endpoint | Required behavior |
| --- | --- | --- |
| GET | /health/live | Process alive; minimal metadata |
| GET | /health/ready | Database, migrations and worker readiness; report model availability separately |
| POST | /api/v1/auth/login | Authenticate local user; no default public credentials |
| POST | /api/v1/auth/logout | Invalidate session/token as defined by auth design |
| GET | /api/v1/auth/me | Current user and authorized scope |
| POST | /api/v1/repositories | Register allowed repository and enqueue initial ingestion |
| GET | /api/v1/repositories | Paginated authorized repositories |
| GET | /api/v1/repositories/{id} | Repository status and metadata |
| POST | /api/v1/repositories/{id}/sync | Enqueue ingestion of permitted ref/commit; idempotency key |
| GET | /api/v1/repositories/{id}/snapshots | Indexed commits and readiness; paginated |
| GET | /api/v1/repositories/{id}/snapshots/{sha}/structure | Paginated/lazy structural tree |
| GET | /api/v1/repositories/{id}/snapshots/{sha}/symbols/{symbol_version_id} | Version-bound source evidence and metadata |
| GET | /api/v1/repositories/{id}/diff?from=...&to=... | Structural additions, edits, renames and deletions; validated refs |
| POST | /api/v1/retrieval/query | Return real top-k retrieval results for pinned snapshot |
| GET | /api/v1/jobs/{id} | Durable state, progress, timestamps, sanitized errors |
| GET | /api/v1/jobs | Paginated authorized job history |
| POST | /api/v1/jobs/{id}/cancel | Best-effort cancellation with transparent terminal status |
| POST | /api/v1/training/runs | Enqueue permitted model training |
| POST | /api/v1/training/consolidations | Enqueue candidate continual-learning checkpoint |
| GET | /api/v1/models | Authorized checkpoint registry and active versions |
| POST | /api/v1/models/{id}/promote | Restricted, audited, gate-checked publication |
| POST | /api/v1/models/{id}/rollback | Restricted, audited, compatibility-checked rollback |
| POST | /api/v1/evaluations | Enqueue frozen benchmark protocol |
| GET | /api/v1/evaluations/{id} | Real metrics, provenance, artifacts and limitations |
| GET | /api/v1/evaluations | Paginated authorized run history |
| DELETE | /api/v1/repositories/{id} | Authorized deletion workflow with artifact disposition |

A create/sync/training/evaluation request returns a job ID (HTTP 202 where asynchronous). Jobs progress through queued/running/succeeded/failed/cancelled; heartbeat, attempts, checkpoint, idempotency key and error code survive process restart. API rejects unauthorized IDs, invalid refs/symbols, oversized requests and unsupported modes. Polling is sufficient; optional streaming must preserve identical authorization and contracts. Model readiness and timeouts must produce a clear unavailable response, not synthetic data or silent baseline output.

#### Retrieval response contract (illustrative schema, not a fabricated result)

```json
{
  "repository_id": "<id>",
  "resolved_commit_sha": "<full-sha>",
  "index_generation": "<immutable-generation>",
  "mode": "stratum",
  "model_checkpoint_id": "<compatible-checkpoint>",
  "latency_ms": null,
  "abstained": false,
  "results": [
    {
      "rank": 1,
      "symbol_version_id": "<id>",
      "lineage_id": "<id>",
      "qualified_address": "<path::qualified.symbol>",
      "file_path": "<relative-path>",
      "start_line": null,
      "end_line": null,
      "content_hash": "<hash>",
      "route": "<parametric|dynamic|fused>",
      "score": null,
      "score_type": "<documented-score>",
      "validation_status": "verified"
    }
  ]
}
```

Real successful responses contain measured values; null placeholders above are illustrative only. Source text is recovered through an authorization-checked endpoint with size limits, never invented by an LLM.

### Persistent data model

| Entity | Required fields / invariants |
| --- | --- |
| users, sessions, repository_memberships | Auth identity; role; repository ownership/access; expiry/revocation |
| repositories | Owner scope, normalized origin, allowed policy, ingestion status |
| snapshots | Repository ID, full SHA, parent metadata, index generation, state; unique repository+SHA |
| symbol_lineages | Stable internal ID, origin repository, documented matching confidence |
| symbol_versions | Snapshot ID, lineage ID, address, parent, kind, path, line span, content hash; unique valid address in snapshot |
| structural_edges | Snapshot-scoped parent/child and supported import relationships; integrity checks |
| changes | Base and target snapshot, change kind, old/new symbol version, evidence |
| dynamic_memory | Repository/model namespace, snapshot validity, symbol version, revision |
| checkpoints | Model/base/tokenizer/config hashes, permitted training manifest, status, compatibility metadata |
| jobs | Owner, type, state, progress, retry/lease info, correlation ID, artifact refs |
| evaluation_runs, metrics | Frozen protocol/manifest, checkpoint, index generation, seed, per-split results |
| audit_events | Actor, action, resource scope, timestamp, redacted metadata |

Use transactions, foreign keys, uniqueness constraints, schema migrations and tested indexes. Use DB migrations for all schema changes; never rely on destructive startup table recreation. Model/artifact writes must use staged files, checksums and recovery logic so DB pointers never publish incomplete files.

### Frontend screens and functional acceptance

| Screen | Must work with the real backend |
| --- | --- |
| Authentication | Login/logout, scoped session, unauthorized redirects, clear errors |
| Dashboard | Real repository counts, ingestion jobs, checkpoint readiness and recent evaluations |
| Repository manager | Register authorized origin, see status, trigger sync, inspect failed jobs, delete with confirmation |
| Snapshot explorer | Select immutable commit, browse hierarchy, inspect old/new symbol versions and structural diff |
| Retrieval workspace | Query, choose repo and snapshot, mode and top-k; ranked real results, latency, route, checkpoint and abstention |
| Evidence viewer | Read-only code, exact file/line/hash/commit provenance; safely render text, never execute source |
| Jobs monitor | Live API polling, progress, errors, cancellation, retry via authorized actions |
| Model management | View checkpoints, start allowed training/consolidation, promote/rollback with role checks |
| Benchmark lab | Run approved protocol, compare actual mode/commit metrics, export real artifacts, inspect missing/failed runs |

- [ ] All pages use a typed client generated from OpenAPI; contract drift fails CI.
- [ ] Handle loading, empty, validation, timeout, server-error and retry states; no infinite spinners.
- [ ] Use real results and measured metrics only; placeholder/demo data must be clearly labeled and excluded from production acceptance.
- [ ] Responsive desktop/tablet/mobile layouts, keyboard navigation, visible focus, semantic labels, contrast and accessible status announcements.
- [ ] Code and repository content are rendered as escaped text; sanitize any supported Markdown; no insecure HTML injection.
- [ ] Authentication, authorization, job progress and version selection work after reload; stale queries cannot overwrite newer results.
- [ ] API base URL configured per environment; production serves web and API under same-origin proxy where practical; narrowly scoped CORS for local development.
- [ ] Browser E2E tests use actual frontend, API, database and worker. Component mocks are acceptable in isolated tests only.

## 7. Startup and deployment contract

These commands are **target interfaces to implement and verify**, not working commands yet. The repository is not complete until a fresh machine can follow this exact documented procedure (or the final updated equivalent).

### Prerequisites

- Git, Docker Engine/Desktop with Compose; Node and Python versions pinned for native development.
- Sufficient storage for cloned snapshots and model artifacts.
- NVIDIA driver/container runtime for GPU mode; WSL2 or supported Linux environment on Windows if the selected GPU stack requires it.
- No paid API key is required for the local demo; model assets must have lawful access and checksum/revision verification.
- Setup script generates local secrets or prompts securely; never publish working credentials in .env.example.

### Expected smoke profile (CPU-compatible)

```bash
git clone <STRATUM-repository-url>
cd STRATUM
cp .env.example .env
# On PowerShell: Copy-Item .env.example .env
# Run documented bootstrap to configure secrets, initialize the fixture, and
# obtain or train a checksum-verified real small-model demo checkpoint.
docker compose --profile smoke up --build -d
docker compose ps
```

The smoke profile must launch **web, API, database, worker** and actual inference for the demo fixture. The model-preparation step must be deterministic and documented, with a no-network rerun after assets are cached. Smoke does not claim main-model accuracy.

Expected local endpoints (configurable):

- Web UI: `http://localhost:3000`
- API: `http://localhost:8000`
- Development OpenAPI docs: `http://localhost:8000/docs`
- Readiness: `http://localhost:8000/health/ready`

### Expected GPU profile

```bash
docker compose -f compose.yaml -f compose.gpu.yaml --profile gpu up --build -d
docker compose -f compose.yaml -f compose.gpu.yaml ps
```

GPU startup must verify CUDA visibility and memory availability. Explicitly reject unsupported execution configurations rather than silently falling back and misreporting GPU results. Training and serving share a declared GPU concurrency/resource policy; long training cannot starve API readiness.

### Expected validation commands

```bash
# Clean bootstrap, actual migrations, fixture import, trained-model retrieval
# and browser end-to-end assertions against running services.
bash scripts/smoke_test.sh

# Repeatable release verification: static checks, tests, security scans,
# build, runtime smoke, artifact verification and reproducibility evidence.
bash scripts/verify_release.sh
```

Native setup and PowerShell equivalents must be documented in docs/setup.md. Shutdown must preserve persistent data by default. Explicit destructive deletion must require confirmation. Document backup and restore for DB and referenced artifacts; verify restoration against a real fixture.

## 8. Research and evaluation protocol

### 8.1 Data construction

- [ ] Review original STAIR methodology; record differences and replication constraints. Verify benchmark availability and permissions; use an independently built licensed dataset when needed and label it accordingly.
- [ ] Build a fixed, deterministic multi-commit fixture covering all change types for correctness tests.
- [ ] Select at least three appropriately licensed real Python repositories with meaningful history and record origins, commits, licenses and exclusions.
- [ ] Construct query-to-symbol labels and version-specific queries with independently reviewed samples; record label method and ambiguous cases.
- [ ] Freeze chronological train/validation/test partitions along each selected commit chain. All training data and history-derived features are available only as of their training cutoff.
- [ ] Keep distinct held-out query families; near-duplicate, paraphrase and source leakage checks; never use held-out queries as training/replay or checkpoint selection data.
- [ ] Report separate experiments for seen repositories across future snapshots and unseen-repository generalization; do not conflate them.
- [ ] Use the same eligible snapshot, candidate granularity, test queries and relevance judgments for all retrieval modes. Document unavoidable differences.
- [ ] Distinguish natural/human-reviewed queries from synthetic queries and report per subset.
- [ ] Include out-of-scope and no-answer queries, duplicate headings, version ambiguity, unchanged/new/changed/renamed/deleted symbol cases.
- [ ] Hash manifests and dataset versions; publish only redistributable materials. Never commit secrets, private source, private training rows or licensed weights without authorization.

### 8.2 Baselines and ablations

| ID | Method |
| --- | --- |
| B1 | BM25 at common symbol granularity |
| B2 | Dense embedding retrieval |
| B3 | Lexical+dense hybrid retrieval |
| B4 | DSI-style generative retrieval without explicit structure |
| B5 | Zero-shot structure-conditioned generative retrieval |
| B6 | Fine-tuned STAIR-style structure-conditioned generative retrieval |
| B7 | Sequential adapter update without replay / naïve continual baseline |
| B8 | Full rebuild or retraining reference on a measured tractable subset |
| P1 | STRATUM (parametric + dynamic routing + version constraints + consolidation) |

Required ablations of P1: remove structural conditioning; dynamic memory; adaptive router (fixed strategy); replay/selective consolidation; and version constraints (offline diagnostic only, while final external output still passes authorization and validation). Compare raw decoding validity separately from published validated results. Train/test protocol and tuning budget must be documented and comparable; do not assert a faithful original STAIR reproduction unless its method and data are adequately matched.

### 8.3 Metrics

| Metric | Definition / reporting requirement |
| --- | --- |
| Recall@1/5/10 | Fraction of relevant symbols retrieved within k, macro-average by query; report per change type |
| Hit@k | Fraction of answerable queries with at least one relevant symbol in k |
| MRR@10, nDCG@10 | Rank quality; graded relevance only if justified |
| Invalid identifier rate | Raw generated identifiers not present in the requested namespace / generated identifiers |
| Published version violation | Returned symbol not active at the requested commit; must be zero in acceptance tests |
| Stale retrieval rate | Retrieval selecting superseded or semantically outdated evidence according to version-specific labels, defined separately from invalid IDs |
| Retention loss | Recall of the same unchanged held-out query set before update minus after update (percentage points) |
| New/changed acquisition | Recall and rank metrics on newly introduced or modified symbols |
| Abstention | Coverage, precision/recall for no-answer queries, and error at different coverage levels |
| Update economics | Wall-clock incremental indexing, adapter training time, full rebuild reference, update bytes and peak GPU/CPU/RAM |
| Serving cost | p50/p95 latency, throughput, peak memory; cold and warm runs reported separately |

Use fixed seeds, multiple runs for stochastic methods (minimum three where feasible), exact model/tokenizer/dataset/code revision, hardware and configuration reporting, paired comparisons and uncertainty intervals. Use real measurements only. Predefine hypotheses and primary metrics before testing. Report contradictory or negative findings; no cherry-picking or manufactured performance.

### 8.4 Acceptance policy

**Engineering correctness gates (mandatory):** all fixture commits and deterministic changes parsed correctly; exact pinned source evidence and no dangling identifiers; zero published cross-snapshot or unauthorized results in tested cases; no failed mandatory tests; actual model inference and training evidence; working rollback; full-stack E2E success.

**Research success hypotheses (not guaranteed performance claims):** STRATUM improves new/changed-symbol recall over static STAIR, retains more unchanged knowledge than naïve sequential updates, and reduces measured update cost relative to full rebuild/retrain under the same protocol. Report a confidence interval or justified statistical test. If a hypothesis fails, document it and the trade-off; do not hide the results or mark the hypothesis as proven. Pre-register numerical thresholds, resource budgets and primary outcome in Phase 0 before experiments.

## 9. Implementation phases — exactly 12

Phases are numbered **00–11**. Every phase must close with reproducible evidence in its corresponding docs/phases/PHASE_XX.md, including commit SHA, commands, test results, relevant hashes, blockers, deviations and remaining risks. Checkboxes are changed only after verified work; never mark a phase done merely because files exist.

| Phase | Focus | Depends on |
| --- | --- | --- |
| 00 | Research, scope and specification | — |
| 01 | Runnable platform foundation | 00 |
| 02 | Secure ingestion and structural parsing | 01 |
| 03 | Versioned indexing and lineage | 02 |
| 04 | Dataset and retrieval baselines | 03 |
| 05 | Trained STAIR retriever and constrained decoding | 04 |
| 06 | Dynamic memory and continual indexing | 05 |
| 07 | Consolidation, routing and model lifecycle | 06 |
| 08 | Complete frontend/backend integration | 07 |
| 09 | Evaluation, ablations and analysis | 08 |
| 10 | Security, reliability and performance hardening | 08–09 |
| 11 | Release, reproduction and documentation | 10 |

### Phase 00 — Research, scope and specification

- [ ] Lock selected topic, objectives, scope and non-goals.
- [ ] Review STAIR, DSI, NCI, DSI++, ICICLE, dynamic GR, PAMT, DOME and relevant repository retrieval; produce related-work comparison and testable gap.
- [ ] Record original STAIR access/replication feasibility and data/model licenses.
- [ ] Freeze hypotheses, primary metrics, fair baseline protocol, chronology/leakage rules and experimental resource limits; define numeric targets before running experiments.
- [ ] Decide exact model candidates, supported environment, auth model, inference/worker strategy and data retention policy in architecture decision records.
- [ ] Define API schemas, persistent model, threat model and security boundaries; review dependencies/licenses.
- [ ] Create project backlog, test plan, acceptance matrix, reproducibility and evidence templates.
- [ ] Initialize Git repository with license decision, ignore rules, README and phase documentation conventions.

**Exit gate:** approved versioned spec, feasible licensed data plan, experimental protocol, API/data contract, threat model and no unresolved scope blocker.

### Phase 01 — Runnable platform foundation

- [ ] Initialize monorepo with Python workspace/package configuration and React/TypeScript Vite app.
- [ ] Lock Python and Node dependencies; implement lint, typecheck, unit test and build scripts.
- [ ] Implement FastAPI app, versioned routing, config validation, request IDs, error envelope and health/readiness endpoints.
- [ ] Implement PostgreSQL connection, initial Alembic migrations and transactional models.
- [ ] Implement authentication, repository ownership/access skeleton, durable jobs, worker leases, heartbeats and terminal statuses.
- [ ] Implement frontend navigation/layout, login/logout and real API health/status display.
- [ ] Set up same-origin proxy/development CORS, .env.example without secrets, Dockerfiles and Compose for database, API, worker and web.
- [ ] Add native/Windows-compatible setup instructions, GitHub CI and test fixture initialization.
- [ ] Test auth, API contract, migrations and actual browser-to-API connection.

**Exit gate:** fresh Compose boots all four services; DB migrations apply; web login and actual backend health/job lifecycle work; CI compiles/builds both apps. No claim of retrieval yet.

### Phase 02 — Secure ingestion and structural parsing

- [ ] Implement authorized Git origin registration and hardened acquisition with size/time limits and safe ref resolution.
- [ ] Read immutable commit contents without running repository code, submodules, hooks, LFS filters or arbitrary transports.
- [ ] Build parser interface and Python Tree-sitter/AST implementation; track syntax errors and unsupported files explicitly.
- [ ] Extract modules, classes, functions, methods, nested symbols, relative paths, ranges and content hashes.
- [ ] Construct structural hierarchy and supported edges; create robust collision-free IDs.
- [ ] Deduplicate safely, validate paths and Unicode, record parse coverage and excluded files.
- [ ] Persist ingest jobs, progress and failures; stage atomic publication.
- [ ] Build deterministic multi-commit fixture and test malformed/binary/large/pathological input.
- [ ] Connect repository manager UI to real register/status/list endpoints.

**Exit gate:** a real fixture and licensed sample repository are ingested from exact commits with independently checked hierarchy and source spans; hostile input is rejected safely.

### Phase 03 — Versioned indexing and lineage

- [ ] Implement immutable snapshots, commit ancestry and selected first-parent history.
- [ ] Separate stable lineage identity from commit-specific symbol version and address.
- [ ] Compute additions, modifications, moves, renames and deletions; conservative matching with explicit ambiguities.
- [ ] Store version-bound structural trie inputs and active-symbol sets; preserve historical membership.
- [ ] Implement staged incremental sync, index generation pinning, transactional publication, idempotency and restart recovery.
- [ ] Implement authorized snapshot, structure, symbol evidence and diff endpoints with pagination.
- [ ] Implement snapshot explorer and real diff display.
- [ ] Test duplicate names, nested functions, rename/delete, branching constraints, re-ingestion and interrupted publication.

**Exit gate:** fixture old/new commits resolve exact expected code, every expected change is identified and failed sync leaves prior valid generation intact.

### Phase 04 — Dataset and retrieval baselines

- [ ] Implement manifest-driven dataset generation and reproducible chronological splits.
- [ ] Construct reviewed query-to-symbol labels, no-answer cases and separate held-out datasets.
- [ ] Run leakage and license checks; freeze dataset hashes and seed.
- [ ] Implement common retrieval interface and normalized evidence contract.
- [ ] Implement and test BM25, dense FAISS and rank-fusion hybrid baselines.
- [ ] Implement DSI-style and zero-shot structural benchmark paths without calling them trained STAIR.
- [ ] Implement initial evaluation metrics and real baseline output artifacts.
- [ ] Expose baseline query endpoint and retrieval workspace with proper mode labels.

**Exit gate:** baselines return actual version-validated evidence for held-out queries; repeatable runs, frozen split manifests and per-method metrics exist.

### Phase 05 — Trained STAIR retriever and constrained decoding

- [ ] Select pinned tokenizer/model revision and validate training compatibility on available hardware.
- [ ] Construct supervised tasks mapping source/structure and natural-language queries plus hierarchical context to valid target addresses.
- [ ] Implement batching, prompt format, target-token masking, validation, checkpoint saving and deterministic evaluation.
- [ ] Run real LoRA/QLoRA training; capture loss curves, configs, actual GPU usage and checkpoint hashes.
- [ ] Implement tokenized version-scoped prefix trie and constrained beam/top-k decoding; handle EOS, duplicates, colliding prefixes and empty namespace.
- [ ] Independently run raw/unconstrained diagnostics and validated inference; compare against DSI and zero-shot structural baselines.
- [ ] Implement score calibration/abstention and explicit model-not-ready handling.
- [ ] Register checkpoint with model, tokenizer, data and repository namespace metadata; load/infer from saved artifact.
- [ ] Produce a genuine CPU-compatible demo checkpoint (separate from research model); verify it through the smoke path.
- [ ] Test that real parametric mode uses model-generated identifiers, not hidden lexical or dense reranking as the primary path.

**Exit gate:** a real trained checkpoint generates and resolves structural identifiers for actual fixture and evaluation queries; reproducible training log, held-out metrics and decoding tests exist.

### Phase 06 — Dynamic memory and continual indexing

- [ ] Implement delta memory keyed by authorized repository, lineage, symbol version and snapshot validity.
- [ ] Insert new/changed symbols; update renamed addresses and remove deleted symbols from latest active membership while preserving allowed historical access.
- [ ] Implement bounded dynamic candidate retrieval and ranking; expose its algorithm in traces.
- [ ] Build query routing prototype for both learned and recent information; pin index generation for the complete request.
- [ ] Implement atomic updates, consistency across concurrent queries, stale cache prevention, bounded memory and maintenance.
- [ ] Compare complete rebuild and incremental index update costs.
- [ ] Verify old/current retrieval after replaying each fixture commit.
- [ ] Test duplicate sync, failed updates, out-of-order snapshots, invalid ref, removal and restart.

**Exit gate:** incremental indexing produces correct version-specific retrieval across additions, edits, moves, renames and deletions; time and retained state are measured.

### Phase 07 — Consolidation, routing and model lifecycle

- [ ] Implement adaptive routing using validation-calibrated signals; document fallback and routing decisions.
- [ ] Implement budgeted replay sampling from permitted pre-cutoff training data; ensure held-out labels never enter replay.
- [ ] Implement selective adapter consolidation and comparison with naïve continual updates.
- [ ] Track old/new-domain recall, stability-plasticity trade-off, time and memory.
- [ ] Validate candidate checkpoints against frozen promotion criteria; use validation only for promotion, never held-out test tuning.
- [ ] Implement immutable registry, compatible checkpoint selection, audited promote/rollback and failure recovery.
- [ ] Prevent serving an incompatible checkpoint/snapshot/index combination.
- [ ] Implement scoped training, model management and consolidation job endpoints.
- [ ] Test concurrent inference during training; enforce GPU job/resource limits and cancellation.

**Exit gate:** real incremental model update and selective consolidation run; failed candidate does not replace active model; promotion/rollback are demonstrated and measured.

### Phase 08 — Complete frontend/backend integration

- [ ] Finish every required screen from Section 6 using typed API client and actual persisted data.
- [ ] Generate API types from OpenAPI and enforce drift check in CI.
- [ ] Connect repository lifecycle, version navigation, structural diff, retrieval modes, result evidence and job cancellation.
- [ ] Connect checkpoint registry, training/consolidation controls, evaluation job submission and actual run visualization.
- [ ] Implement safe code rendering, responsive layouts, error/empty/loading states, accessibility, pagination and bounded polling.
- [ ] Implement minimal CLI/SDK clients with same auth and API contract; repository import, sync, query, job status and evaluation.
- [ ] Implement documented real smoke setup; configure proxy and model readiness states.
- [ ] Add integration and browser tests with production web build and actual API/DB/worker/model.

**Exit gate — mandatory full-stack demonstration:** from browser, authenticate, import fixture at commit A, wait for ingestion, browse hierarchy, run trained STAIR and STRATUM queries, open exact source evidence, sync commit B, verify additions/edits/renames/deletions, revisit A, run an evaluation, inspect actual metrics and restart services without data loss. No mocks, static results, hardcoded charts or hidden manual DB edits are allowed.

### Phase 09 — Evaluation, ablations and analysis

- [ ] Freeze protocol, model configuration, datasets, baselines and test cutoffs before running final experiments.
- [ ] Run B1–B8 and P1 where feasible under matched corpus, label, budget and resource conditions; report any infeasible method explicitly.
- [ ] Run required ablations and separate raw validity from externally validated results.
- [ ] Evaluate each change type, old/new retention, no-answer handling and distinct seen/unseen-repo settings.
- [ ] Record latency, throughput, index/update/training costs, VRAM/RAM and storage with warm/cold conditions.
- [ ] Repeat stochastic experiments using declared seeds; compute uncertainty intervals and paired comparisons.
- [ ] Store immutable manifests, logs, raw metrics and a reproducible report; verify calculations from raw artifacts.
- [ ] Populate benchmark UI from real backend artifacts, including incomplete or failed runs.
- [ ] Document negative findings, threats to validity, dataset limits and fair comparison caveats.

**Exit gate:** real auditable benchmark and ablation report exists, with raw results, rerun commands, exact revisions and honest conclusions. Research hypotheses may fail; fabrication or unreported omissions fail this gate.

### Phase 10 — Security, reliability and performance hardening

- [ ] Complete threat-model-based security checklist in Section 10.
- [ ] Test authorization on every resource and nested endpoint; test cross-user and cross-repository isolation, including job/artifact IDs.
- [ ] Verify hostile-repository acquisition, path/URL restrictions, resource limits, injection controls and non-execution boundaries.
- [ ] Test database migration, backup/restore, job crash/lease recovery, cancellation, atomic publication and model/index rollback.
- [ ] Add rate limiting, bounded request/job quotas, timeout policies, safe logging and health/metrics.
- [ ] Stress test real query and ingestion concurrency; profile bottlenecks and document limits.
- [ ] Run frontend accessibility, browser error-state and API compatibility tests.
- [ ] Run dependency, secret, static-analysis, container and license scans; remediate or formally document accepted findings.
- [ ] Validate CI clean build and CPU smoke; execute GPU integration test on target hardware.

**Exit gate:** no unresolved Critical/High release-blocking findings, mandatory security/integration/E2E tests pass, recovery and target hardware evidence exist, and residual limitations are documented.

### Phase 11 — Release, reproduction and documentation

- [ ] Finalize README, user guide, API docs, ADRs, data/model cards, experimental methods, security policy and limitations.
- [ ] Finalize Docker deployment, clean setup, native Windows/PowerShell and GPU instructions; verify exact commands on a clean checkout.
- [ ] Package CLI/SDK, model manifest and licensed small demo assets; verify checksums and repeatable smoke.
- [ ] Reproduce saved core experiments from frozen configs and confirm artifacts; document tolerated stochastic variance.
- [ ] Generate release manifest, dependency SBOM, checksums, license notices and build provenance.
- [ ] Complete all phase evidence files and trace every original requirement to tests/artifacts.
- [ ] Perform recorded full-stack demo on fresh deployment; ensure scripts exit nonzero on failure.
- [ ] Verify Git history excludes secrets/private content and large generated files; prepare release notes/tag.
- [ ] Produce research-style technical report with evidence-backed claims and known limitations.

**Exit gate:** independent clean-checkout setup, real full-stack demonstration, verified release artifacts, benchmark reproduction and all prior gates satisfied. No required feature is represented only by a stub, mock or TODO.

## 10. Security and reliability checklist

Security is a release requirement, not a claim of absolute immunity. Apply controls during development, not just at Phase 10.

### Authentication and authorization

- [ ] Passwords hashed using a vetted memory-hard algorithm or use an independently validated identity provider; no plaintext secrets.
- [ ] Secure session/token lifecycle: expiration, rotation/revocation, authentication rate limiting; secure cookie flags and CSRF protection when cookie-based.
- [ ] Role-based permissions and resource-level authorization at every API, job, artifact, cache, model and evidence access; fail closed.
- [ ] Prevent IDOR/BOLA with cross-user, cross-repo and deleted-resource tests.
- [ ] Keep private repository-trained checkpoints and dynamic memory isolated by permission namespace; no cross-tenant adapter sharing.
- [ ] Audit changes and privileged model promotion/rollback; sanitize log fields.
- [ ] No anonymous write or inference endpoints in release configuration; development shortcuts are explicitly gated and disabled by default.

### Input, database and web security

- [ ] Parameterized SQL/ORM statements; never interpolate untrusted identifiers or SQL fragments.
- [ ] Strict schemas, bounded lengths/top-k/pagination, safe allowlists; reject unknown or unsupported values as appropriate.
- [ ] Prevent SQL injection, command injection, path traversal, XSS, CSRF where applicable, unsafe deserialization and unrestricted file access.
- [ ] Use same-origin proxy, explicit CORS, security headers, CSP, HTTPS in non-local deployments and appropriate caching rules for private evidence.
- [ ] Treat retrieved source and comments as untrusted text; prompt injection cannot grant tools, new permissions or alter trusted routing policies. Never execute model output.
- [ ] Reject unsafe pickle/untrusted code checkpoints; use safe formats when supported, pinned revisions, hash verification and explicit trust settings; no arbitrary remote training code.
- [ ] Redact private prompts/source, auth headers, secrets and credentials from errors, telemetry, exports and logs.
- [ ] Test malformed JSON, unusual Unicode, oversized inputs, malicious content and conflicting route/resource IDs.

### Git and artifact isolation

- [ ] Prefer allowlisted HTTPS hosts; validate parsed URL, DNS/IP resolution and redirects; block loopback, link-local/private/metadata destinations except explicitly approved local mode. Constrain acquisition network egress to approved destinations.
- [ ] Reject arbitrary Git transports, embedded credentials, dangerous arguments, symlinks escaping permitted roots and untrusted local paths; treat archive paths/links as untrusted.
- [ ] Use argument arrays, hardened Git config, no shell interpolation, no untrusted hooks, submodule initialization, filters or execution of imported code.
- [ ] Impose clone size, object count, file count/size, parse depth/time, disk, memory and job limits; isolated non-root worker with minimum privileges and no access to unrelated files.
- [ ] Prevent decompression/resource-exhaustion abuse; quarantine invalid inputs without exposing internal paths.
- [ ] Validate artifact paths and checksums; secure writes with atomic publication; enforce ownership in downloads.
- [ ] Document retention, deletion, backups and checkpoint purge limitations; never conflate retrieval deletion with model unlearning.

### Dependency and operations security

- [ ] Lock dependencies and model revisions; enforce secret scans, SBOM/license review, vulnerability scanning and reproducible builds.
- [ ] Containers run as non-root where supported, no privileged mode, minimal capabilities, private DB network, explicit bind mounts, least-privilege DB credentials.
- [ ] Configure safe secrets handling, scoped worker/model permissions, rotation, timeouts, retry budgets and rate limits.
- [ ] Recovery tests include killed worker, interrupted DB transaction, failed artifact write, duplicate jobs, corrupt checkpoint, full storage, retry exhaustion and backup restore.
- [ ] Release-blocking Critical/High security findings remediated; lower-risk exceptions documented with owner, mitigation and rationale.

## 11. Test and quality gates

| Test layer | What must be proven |
| --- | --- |
| Unit | Parser, identity, trie, ranking, metrics, router, authorization helpers |
| Property-based | Identifier uniqueness, trie membership, version isolation, idempotent update, metric bounds |
| Integration | Real PostgreSQL migrations, Git fixture, worker queue, artifact store, model lifecycle, API |
| Contract | OpenAPI schema snapshots, generated frontend types, response/error compatibility |
| ML | Real training and inference, deterministic fixture, checkpoint compatibility, held-out evaluation |
| Security | Injection, authorization bypass attempts, hostile repository inputs, resource abuse, credential redaction |
| Regression | All fixed bugs, change-type fixtures, stale result prevention, rollback |
| Frontend | Components, loading/empty/error states, keyboard navigation, typed client |
| E2E | Actual browser + web build + API + DB + worker + real demo checkpoint |
| Performance | Bounded concurrent queries/jobs, measured p50/p95, GPU/RAM usage, index and training costs |
| Reproducibility | Fresh setup, frozen manifests, recalculated metrics, artifact checksums, experiment rerun |

- [ ] All mandated tests collected and run; zero failed tests, no hidden skips of mandatory suites.
- [ ] Target at least 85% line coverage for first-party Python core/API/worker and 80% for frontend critical logic; report branches and exclusions. Coverage is supplementary, not proof of correctness.
- [ ] Type checks, lint, frontend production build, backend packaging and migration checks all pass.
- [ ] CI automatically executes fast deterministic checks, contract generation, isolated integration tests and CPU full-stack smoke; GPU-dependent jobs run on documented supported runner/hardware with saved evidence.
- [ ] No hardcoded result values, silent exceptions, synthetic benchmark output, undisclosed fallback, insecure default or unimplemented required route.
- [ ] Baseline/dynamic/parametric modes run independently and are clearly reported.
- [ ] Performance thresholds and hardware budgets are pre-registered in Phase 0; measure and report misses rather than implying guarantees.

## 12. Final completion checklist

| Requirement | Proof required | Done |
| --- | --- | --- |
| All 12 phases | PHASE_00.md–PHASE_11.md with passing gates | [ ] |
| Running backend | API readiness, DB migrations, worker job runs, contract tests | [ ] |
| Running frontend | Production build and actual browser walkthrough with real API | [ ] |
| Secure repository import | Licensed sample and hostile-input tests | [ ] |
| Version retrieval and evidence | Multi-commit fixture, exact source/hash and no published version violations | [ ] |
| Genuine trained STAIR mode | Training log, hashed checkpoint, real decoded identifiers | [ ] |
| Continual indexing | Delta update and version tests, measured cost | [ ] |
| Adaptive routing/consolidation | Actual replay/update runs, retention measurements and rollback | [ ] |
| Benchmark comparison | Frozen dataset, baselines, ablations, raw metrics, reproducible report | [ ] |
| CLI and SDK | Real API integration tests using installed clients | [ ] |
| Security/recovery | Security scans/tests, backups, restart/rollback evidence | [ ] |
| Installation/release | Clean checkout, Compose smoke, GPU verification, docs and manifest | [ ] |

**Project completion rule:** finish every mandatory checkbox and phase gate. If an item is impossible, revise the scope transparently through a documented decision; do not silently remove it. The project must be demonstrably functional end to end. Passing tests and scans reduce known risks but do not establish that no vulnerabilities remain.

## 13. Key reference papers

These are starting references for the Phase 0 literature review, not evidence that the proposed combination is unprecedented. Read full papers, verify publication status, compare exact methods and record citations in the methodology document.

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

---

**Current execution point: Phase 00.** Establish the specifications and frozen experimental protocol, then make the platform runnable in Phase 01 before adding the scientific core.
