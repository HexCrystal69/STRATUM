# Architecture Decision Records (ADRs)

Numbered records documenting major Phase 00 decisions for STRATUM. Historical decisions are superseded by new ADRs rather than silently overwritten.

| ADR | Title | Status | Scope |
| --- | --- | --- | --- |
| [ADR-0001](ADR-0001-model-selection-and-hardware-strategy.md) | Model Selection, CPU Smoke Checkpoint & Hardware Strategy | Proposed (Accepted for Phase 01–05 planning) | Primary LM, smoke LM, embedding baseline, GPU/WSL2 policy |
| [ADR-0002](ADR-0002-version-identity-and-lineage-semantics.md) | Version Identity, Collision Handling & Lineage Semantics | Proposed | `symbol_version_id`, `lineage_id`, `qualified_address`, first-parent history |
| [ADR-0003](ADR-0003-retrieval-dynamic-memory-and-consolidation.md) | Retrieval Architecture, Dynamic Memory & Consolidation | Proposed | Constrained trie, versioned dynamic BM25, RRF fusion, LoRA replay, abstention |
| [ADR-0004](ADR-0004-platform-stack-persistence-and-auth.md) | Platform Stack, Persistence, Jobs & Local-First Auth | Accepted | Python 3.11 (`uv` `.venv`), PG/SQLAlchemy/Alembic, job leases, Argon2id+sessions, retention |
| [ADR-0005](ADR-0005-dataset-evaluation-and-licensing.md) | Independent Benchmark, Evaluation Controls & Licensing | Accepted (Apache-2.0) | SearchTome gap, candidate repos, splits, frozen metrics, Apache-2.0 `LICENSE` |
| [ADR-0006](ADR-0006-phase01-platform-diagnostic-job.md) | Phase 01 Platform Diagnostic Job Contract Addition | Accepted | `POST /api/v1/jobs/diagnostics` (`platform_diagnostic` allowlisted probe) |
| [ADR-0007](ADR-0007-phase02-ingestion-policy-and-parser.md) | Phase 02 Secure Ingestion Policy, Parser Stack & Minimal Evidence API | Accepted | HTTPS allowlist, dev fixture gate, Tree-sitter+AST split, read-only evidence |
| [ADR-0008](ADR-0008-phase03-lineage-generations-and-ssrf-pinning.md) | Phase 03 Versioned Generations, Conservative Lineage Matching, Ancestry & HTTPS Transport Pinning | Accepted | `http.curloptResolve` SSRF pinning, `index_generations`, `changes`, first-parent sync |
| [ADR-0009](ADR-0009-phase04-dataset-baselines-and-ml-runtime.md) | Phase 04 Frozen Dataset Design, Baselines (B1–B5) & Isolated ML Runtime | Accepted | Real licensed chains, `.venv-ml`, B1–B5, `evaluation_runs`/`metrics`, no-`+` DNS pin |
| [ADR-0010](ADR-0010-phase05-stair-retriever-and-constrained-decoding.md) | Phase 05 STAIR-Style Structure-Conditioned Retriever (`B6`), Prefix Trie & CPU Demo | Accepted | `stratum_addr_v1`, exact trie beam top-k, `0005_phase05_model_checkpoints`, TinyLM CPU demo |
| [ADR-0011](ADR-0011-phase06-dynamic-memory-and-fixed-routing.md) | Phase 06 Version-Scoped Dynamic Memory, Incremental Postings & Fixed Routing Prototype | Accepted | `0006_phase06_dynamic_memory`, cumulative anchor deltas, RRF `stair_dynamic_prototype` |
| [ADR-0012](ADR-0012-phase07-adaptive-routing-consolidation-lifecycle.md) | Phase 07 Adaptive Routing (`P1`), Bounded Replay, Selective Consolidation & Atomic Model Lifecycle | Accepted | `0007_phase07_model_lifecycle`, `P1` router, `B7` vs replay, CAS promote/rollback, GPU lease |
| [ADR-0013](ADR-0013-phase08-fullstack-integration-and-serving.md) | Phase 08 Full-Stack Integration, Active-Tuple Serving, Evaluation Jobs & CLI/SDK | Accepted | `0008_phase08_evaluation_jobs`, dynamic adapter serving, `DELETE /repositories`, `POST /evaluations`, SDK/CLI |
| [ADR-0014](ADR-0014-phase09-final-benchmark-and-evaluation-plan.md) | Phase 09 Final Hard Semantic & Version-Absence Benchmark and Evaluation Plan | Accepted | `stratum_py_real_final_v1/v2`, temporal absence pairs, Stage A review gate, matched `B1–B8`/`P1`/`A1–A5` |
| [ADR-0015](ADR-0015-phase10-security-hardening-and-supply-chain.md) | Phase 10 Security Hardening, Container Least Privilege & Supply-Chain Policy | Accepted | CSV bypass fix, `Idempotency-Key` 409, `react-router-dom@7.18.8`, `cap_drop: ALL`, SBOM, `security.yml` |
