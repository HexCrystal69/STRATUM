# ADR-0004: Platform Stack, Persistence, Jobs & Local-First Auth

- **Status:** Accepted (Phase 01 implementation authorized by user on 2026-12-24)
- **Date:** 2026-12-24
- **Related:** `README.md` §§4–7, 10; [docs/data-model.md](../data-model.md); [docs/api.md](../api.md); [docs/setup.md](../setup.md)

## Context

We need to preserve the README stack without introducing unnecessary infrastructure (no Redis/Celery/Kafka/Kubernetes needed for a single-node local-first platform), resolve the observed Python 3.10 vs. 3.11 discrepancy, and establish concrete auth, job, artifact, and retention policies before Phase 01 coding starts.

## Decision

1. **Preserve README Stack (Zero Extra Infrastructure):**
   - Backend: FastAPI, Pydantic v2, Uvicorn, SQLAlchemy 2.x, Alembic, PostgreSQL 16+ (single durable store for metadata + job queue).
   - Frontend: React + Vite + TypeScript, TanStack Query, React Router, OpenAPI-generated typed client (`openapi-typescript`), Vitest/RTL, Playwright.
   - Packaging & locking: **`uv`** (`pyproject.toml` + `uv.lock`) for Python, **`npm`** (`package-lock.json`) for frontend. Note: On Windows PowerShell where `npm.ps1` is blocked by execution policy, document `npm.cmd` and Docker workflows.
   - **Python Version Resolution (User-Approved 2026-12-24):** Use **Python 3.11** (`>=3.11,<3.13`) in an isolated project-local `.venv` (via project-local `uv`) and `python:3.11-slim` Docker containers. Leave the user's existing global **Python 3.10.0** and its installed packages completely untouched.
2. **Durable PostgreSQL Job Queue Semantics:**
   - Worker claims jobs via `SELECT ... FOR UPDATE SKIP LOCKED`, sets `lease_owner`, `lease_expires_at` (default 120 s), and sends periodic heartbeats (every 20 s).
   - Bounded retries (`max_attempts = 3`, exponential backoff on transient failures only; non-retryable validation/security failures terminate immediately).
   - Best-effort cooperative cancellation via `cancel_requested = true` checked at stage/epoch boundaries; explicit terminal states (`succeeded`, `failed`, `cancelled`).
   - Resource classes: `cpu` and `gpu_exclusive` (max 1 concurrent `gpu_exclusive` job per workstation GPU).
3. **Artifact Naming, Checksums & Logging:**
   - Content-addressed blobs/tries (`<sha256[0:2]>/<sha256>`), UUID-keyed checkpoint/eval directories with `manifest.json` + SHA-256 checksums, two-phase `.staging/` → atomic rename.
   - Structured JSON logging with `correlation_id` and mandatory redaction of `Authorization`, `Cookie`, passwords, tokens, and raw private source/query bodies.
4. **Local-First Authentication & Authorization:**
   - Passwords hashed with **Argon2id** (`argon2-cffi`).
   - Opaque CSPRNG 256-bit session tokens stored only as **SHA-256 hashes** in PostgreSQL `sessions` table; browser uses `HttpOnly`, `SameSite=Lax`, `Secure` (HTTPS) cookie + `X-STRATUM-CSRF` double-submit header on mutating requests; CLI/SDK accepts `Authorization: Bearer <token>`.
   - Bootstrap script generates random secrets into `.env` (never committed). No default public credentials.
   - Repository RBAC: `viewer` / `maintainer` / `owner` / global `admin`; fail closed on every resource.
5. **Data Retention & Deletion Policy:**
   - Retired `index_generations`: retained for a 15-minute grace window for in-flight pinned queries, then eligible for garbage collection.
   - Failed `.staging/` artifacts: swept after 24 hours.
   - Deleted repositories: async job removes repo-scoped blobs/tries/dynamic memory and marks repo-scoped checkpoints `purged`. Audit metadata (redacted, no source code) retained for 90 days by default. Backups expire on configured retention schedule (retrieval deletion ≠ machine unlearning).

## Consequences

- **Positive:** Minimal moving parts (4 Compose services total), strong durability and crash recovery, clean security boundaries, reproducible locks.
- **Negative:** Requires installing `uv` or using Docker for Python 3.11 in Phase 01; PG polling queue has higher latency than Redis (acceptable for seconds-to-minutes ingestion/training jobs).
