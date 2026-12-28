# ADR-0006: Phase 01 Platform Diagnostic Job Contract Addition

- **Status:** Accepted (Phase 01 scope addition authorized by Prompt 01)
- **Date:** 2026-12-24
- **Related:** [docs/api.md](../api.md); [docs/data-model.md](../data-model.md); `README.md` §9 Phase 01

## Context

Phase 01 requires proving the **real end-to-end durable PostgreSQL job queue, worker leasing/heartbeat, cancellation, retry/idempotency, and browser UI lifecycle** *before* repository ingestion (Phase 02), retrieval (Phase 04+), or training (Phase 05+) exist.

## Decision

Add a narrowly scoped, authenticated endpoint for Phase 01 foundation verification:

- **Endpoint:** `POST /api/v1/jobs/diagnostics`
- **Authorization:** Any authenticated active user; the created job is strictly owned by `current_user.id` and visible only to the owner or global `admin`.
- **Idempotency:** Supports optional `Idempotency-Key` header (unique per `(owner_id, job_type, idempotency_key)`).
- **Allowlisted Job Type:** `platform_diagnostic` (enforced by DB CHECK constraint and worker dispatch allowlist).
- **Request Payload:** Strict bounded schema (`note?: str` max 120 chars, printable ASCII/basic text only — stored sanitized; `simulated_steps?: int` 1–3). **NEVER** accepts shell commands, SQL, file paths, URLs, executable code, or repository references.
- **Worker Execution:** Performs bounded safe checks only: DB `SELECT 1` ping, current Alembic revision lookup, UTC timestamp, elapsed milliseconds, and worker instance ID. Returns non-sensitive JSON metadata only.
- **No Fake Semantics:** Does **not** pretend to run Git ingestion, AST parsing, retrieval, or model training.

## Consequences

- **Positive:** Enables genuine full-stack verification of PostgreSQL queue claims, leases, heartbeats, cancellation, restart survival, and browser polling without premature Phase 02+ stubs.
- **Negative:** One extra allowlisted job type (`platform_diagnostic`) retained alongside future `ingest`/`sync`/`train`/`consolidate`/`evaluate` job types.
