# ADR-0011: Phase 06 Version-Scoped Dynamic Memory, Incremental Postings & Fixed Routing Prototype

- **Status:** Accepted (Phase 06 implementation; frozen prior to Phase 06 experiments)
- **Date:** 2026-12-26
- **Related:** [ADR-0002](ADR-0002-version-identity-and-lineage-semantics.md); [ADR-0003](ADR-0003-retrieval-dynamic-memory-and-consolidation.md); [ADR-0010](ADR-0010-phase05-stair-retriever-and-constrained-decoding.md); [stratum_eval_v1_addendum_p06.yaml](../../experiments/protocols/stratum_eval_v1_addendum_p06.yaml)

## Context

Phase 05 established `B6` (`trained_stair`), exact prefix-trie constrained beam top-k decoding, and `model_checkpoints` (`0005`). However, parametric weights remain frozen between consolidations: new, modified, moved, renamed, or deleted symbols after a checkpoint's knowledge anchor are absent or stale in parametric memory alone. Phase 06 adds a **persistent, version-scoped, incremental dynamic memory** plus a **transparent fixed routing prototype** (`stair_dynamic_prototype`). Adaptive routing, replay, and selective consolidation (`Phase 07`) remain strictly out of scope.

## Decisions

1. **Logical Identity & Cumulative Anchor Semantics:**
   - Every dynamic memory namespace is keyed by `(repository_id, anchor_key, config_sha256)` and produces immutable sequential **`dynamic_memory_revisions`** pinned 1:1 to `(repository_id, snapshot_id, index_generation_id)`.
   - **Anchor definition (`anchor_key`):**
     - When a repository has a designated `anchor_snapshot_id` (e.g., `C0` for `stratum-fixture-py` or a pre-cutoff commit for real repos), the anchor is the immutable set of active symbol versions at that anchor snapshot (`(lineage_id, qualified_address, body_hash, signature_text)`).
     - **Cumulative delta membership** relative to the anchor (NOT merely immediate parent diff):
       - Active symbol whose `lineage_id` is absent from anchor → `added_since_anchor`
       - Active symbol whose `lineage_id` is in anchor AND `qualified_address` changed → `moved_or_renamed_since_anchor` (if `body_hash` also changed, provenance records both `address_changed` and `body_changed`)
       - Active symbol whose `lineage_id` is in anchor AND `body_hash` or `signature_text` changed → `modified_since_anchor`
       - Anchor symbol no longer active at target snapshot → recorded as **non-retrievable tombstone** (`deleted_since_anchor` or `superseded_by_rename`), NEVER returned in current active queries.
       - Symbol that reverts to **exact** `(lineage_id, qualified_address, body_hash, signature_text)` equality with the anchor leaves dynamic delta membership cleanly (`reverted_to_anchor`), with provenance audited.
       - Previously dynamic symbol unchanged since the immediately preceding commit **remains** in cumulative dynamic memory until the anchor changes (Phase 07).
     - **Cold-start repositories** (no compatible anchor / unseen repo): explicit `cold_start_full_eligible` mode indexing all active symbols at the snapshot, clearly labeled `anchor_kind="cold_start"` — never mislabeled as a small incremental delta or proof of parametric coverage.

2. **Persistent Incremental Storage (`0006_phase06_dynamic_memory`):**
   - Forward-only Alembic migration adding 3 tables (preserving `0001`–`0005` and all `120` prior `evaluation_runs` + `4` `model_checkpoints` untouched):
     - `dynamic_memory_revisions`: immutable per-`(repo, snapshot, generation, anchor_key, config_sha256)` revision header, state (`staging|published|failed|superseded`), `anchor_kind`, `anchor_commit_sha`, `logical_checksum_sha256`, bounded counts (`eligible_count`, `member_count`, `tombstone_count`, `reused_entry_count`, `computed_entry_count`, `bytes_written`, `bytes_reused`), `build_wall_ms`, `parent_revision_id`.
     - `dynamic_memory_entries`: persistent content-addressed feature/posting records keyed per revision + `symbol_version_id` (`lineage_id`, `qualified_address`, `membership_reason`, `change_provenance_json`, `doc_len`, `term_freqs_json`, `entry_payload_sha256`, `reused_from_revision_id`).
     - `dynamic_memory_tombstones`: non-retrievable audit metadata for symbols removed or address-superseded relative to the anchor (`old_lineage_id`, `old_address`, `tombstone_kind`, `last_seen_commit_sha`).
   - **Why DB-backed incremental postings (BM25 over delta entries):** Reuses STRATUM's proven `tokenize_code_text` Okapi BM25 tokenizer with zero heavy new vector/model dependencies, works in the lightweight default Docker API container, guarantees exact transactional atomicity with `index_generations`, and enables true **per-entry reuse** (`reused_from_revision_id` + `entry_payload_sha256` match when `(symbol_version_id, body_hash, qualified_address)` unchanged — or content pointer reuse on exact move/rename with unchanged body!).
   - **Rebuild-equivalence invariant:** Every revision computes `logical_checksum_sha256` over canonically sorted `(qualified_address, symbol_version_id, lineage_id, membership_reason, entry_payload_sha256)` so incremental updates are mathematically provably equivalent to a full rebuild from the exact same eligible snapshot subset.

3. **Atomic Publication, Concurrency & Maintenance:**
   - Integrated directly inside Phase 03's `sync_repository_commit(...)` and `ingest_repository_commit(...)` atomic publish transactions under the `Repository` row lock (`SELECT ... FOR UPDATE`). Staging failure rolls back cleanly without affecting the previous published generation or dynamic revision.
   - Backfill helper (`scripts/backfill_phase06_dynamic_memory.py`) idempotently attaches compatible derived revisions to existing ready snapshots without mutating source blobs or prior `index_generations`.
   - Bounded caps: `max_dynamic_entries_per_revision=20000`, `max_dynamic_terms_per_entry=512`, `max_query_tokens=64`, `top_k<=50`.
   - Queries pin `(actor, repository_id, commit_sha, index_generation_id, dynamic_revision_id, checkpoint_key)` once for the full request and enforce current ACL/revocation immediately before returning evidence.

4. **Retrieval Modes & Fixed Routing Prototype (`stair_dynamic_prototype`):**
   - `dynamic_memory` (live in lightweight API container when revision ready): deterministic Okapi BM25 (`k1=1.5, b=0.75`) strictly over **published `dynamic_memory_entries`** of the pinned revision. Explicit `score_type="dynamic_bm25_okapi_uncalibrated"`, `algorithm_version="dynamic_bm25_v1"`.
   - `stair_dynamic_prototype` (explicit fixed prototype, NOT Phase 07 adaptive routing, NOT `P1 stratum`):
     - Runs **both** independent branches under bounded budgets:
       1. `parametric_stair`: fixed `B6` checkpoint (`b6_stair_v3_seed42` on GPU sidecar, or `cpu_fixture_c0_anchor_v1` in CPU fixture smoke profile) with version-scoped `SnapshotAddressTrie`.
       2. `dynamic_memory`: bounded delta BM25 over pinned `dynamic_memory_entries`.
     - Fuses both validated candidate lists via fixed **Reciprocal Rank Fusion** (`rrf_k0=60`, `w_parametric=1.0`, `w_dynamic=1.0`), **never** mixing raw generative log-probs with BM25 scores directly. Deduplicates by exact `symbol_version_id`, preserves per-branch rank & provenance.
     - If the parametric branch is unavailable (no sidecar), returns truthful `503 MODE_RUNTIME_UNAVAILABLE` by default (zero silent fallback). Does **not** pretend both branches executed.
   - `stratum` (`P1`) remains strictly `400 UNSUPPORTED_MODE` / `not_implemented`.

5. **Anchor-Only CPU Fixture Checkpoint (`cpu_fixture_c0_anchor_v1`):**
   - Original `cpu_fixture_demo_v1` trained on `C0` and `C4`. To avoid future leakage in the `C0 → C4` continual experiment, Phase 06 trains a separate **strictly `C0`-only** `TinyCharCausalLM` (`cpu_fixture_c0_anchor_v1`) under `artifacts/checkpoints/cpu_fixture_c0_anchor/`. All 4 Phase 05 checkpoints remain untouched. Weights SHA-256 is verified **identical before C0 and after C4**.

## Consequences

- **Positive:** True incremental persistent dynamic memory with mathematically verified rebuild equivalence, exact historical access, zero cross-version leakage, measurable cost comparison, and real full-stack integration.
- **Limitations:** Incremental updates in PostgreSQL still incur snapshot-header/transaction overhead on tiny fixture repos (`20–30` symbols), which must be measured and reported honestly alongside larger real-repo transitions. Dynamic memory BM25 is lexical-structural, not semantic; adaptive routing and replay consolidation wait for Phase 07.