# ADR-0008: Phase 03 Versioned Generations, Conservative Lineage Matching, Ancestry & HTTPS Transport Pinning

- **Status:** Accepted (Phase 03 implementation)
- **Date:** 2026-12-25
- **Related:** [ADR-0002](ADR-0002-version-identity-and-lineage-semantics.md); [ADR-0007](ADR-0007-phase02-ingestion-policy-and-parser.md); [docs/data-model.md](../data-model.md); [docs/algorithms.md](../algorithms.md); [docs/threat-model.md](../threat-model.md)

## Context

Phase 03 turns single-commit immutable ingestion into a version-aware, incrementally synchronized structural index with conservative symbol lineage matching, explainable structural diffs, snapshot/generation pinning, and historical source inspection — while closing the inherited Phase 02 HTTPS transport SSRF gap (DNS rebinding between pre-check and libcurl connect).

## Decisions

1. **Inherited SSRF Closure — Transport-Level `http.curloptResolve` Pinning:**
   - Before every allowlisted HTTPS `git fetch`, STRATUM re-resolves the exact canonical hostname via `verify_host_public_dns(host)` and rejects any non-global, private, loopback, link-local, CGNAT (`100.64.0.0/10`), multicast, reserved, unspecified, or IPv4-mapped IPv6 (`::ffff:127.0.0.1`) response — including mixed safe+unsafe DNS responses.
   - The validated address list is pinned directly into libcurl via Git 2.39+ `-c http.curloptResolve=<host>:443:<ip1>[,<ip2>...]` (**without** the leading `+`, which per libcurl `CURLOPT_RESOLVE` docs creates an expiring cache entry; omitting `+` makes the entry non-expiring for that single fetch process!) alongside `-c http.sslVerify=true`, `-c http.followRedirects=false`, `-c http.proxy=`, `-c https.proxy=`, `-c credential.helper=`, and isolated environment variables.
   - **Boundary statement:** Transport-level pinning closes the application DNS-rebinding TOCTOU window and preserves TLS certificate/hostname verification; it does **not** claim kernel/firewall egress isolation or defense against a compromised OS/Git binary.

2. **Immutable Index Generations & Atomic Current Pointer:**
   - Added `index_generations` (`generation_seq` monotonic per repository) and `changes` (per-transition explainable structural change records).
   - Every published generation records a canonical sorted manifest JSON artifact (containing ordered `qualified_address`, `symbol_version_id`, `lineage_id`, `symbol_kind`, `parent_address`, `file_path`, `body_hash`) and its `manifest_sha256` as the deterministic input for future Phase 05 prefix-trie construction.
   - `repositories.current_generation_id` and `repositories.anchor_snapshot_id` point atomically to the active published generation and anchor commit. `repositories.resolved_commit_sha` remains synchronized for backward compatibility with Phase 02 clients.
   - Historical snapshots (`state='ready'`) and their superseded generations (`state='superseded'`) remain immutable and readable via historical snapshot routes; staging/failed attempts never move the current pointer or expose partial symbols.
   - **Phase 02 backfill:** Forward migration `0003_phase03_versioned_indexing` backfills `generation_seq = 1` for every existing Phase 02 ready snapshot **without modifying** any existing `symbol_versions.id`, `lineage_id`, `blob_sha256`, `body_hash`, or `qualified_address`.

3. **First-Parent Ancestry Policy:**
   - Sync verifies `git rev-list --first-parent --max-count=<depth+1> --end-of-options <target_sha>` directly against immutable Git objects (never commit timestamps).
   - Only proven descendants on the selected first-parent chain advance `current_generation_id`. Non-descendants, divergent side-branch commits, and shallow-history cutoffs fail closed (`ANCESTRY_NOT_PROVEN` / `SHALLOW_ANCESTRY_UNPROVEN`).
   - Direct multi-commit syncs record `intermediate_commits_skipped = distance - 1` explicitly and represent **net** base-to-target changes without claiming unobserved intermediate edits.
   - Identical target SHA (`target_sha == current_sha`) is an idempotent no-op returning the existing ready snapshot and generation without duplicating rows.

4. **Conservative One-to-One Lineage Matching & Ambiguity:**
   - Structural fingerprints (`normalized_ast_hash`, `normalized_ast_nodes`, `normalized_tokens_json`, `docstring_stripped_hash`) are computed from the Tree-sitter CST with comments, docstrings, whitespace, and the symbol's **own definition name** stripped so exact renames match independently of raw `body_hash` evidence.
   - Ordered matching passes:
     1. Exact `qualified_address` + exact `body_hash` + same `symbol_kind` → `unchanged` (`exact_addr_body`).
     2. Exact `qualified_address` + same `symbol_kind` (skipping colliding `#role-n` sibling groups when multiple unmatched siblings share a base address to avoid reordering misattribution!) → `modified` (`exact_addr_kind`).
     3. Strictly unique 1-to-1 `normalized_ast_hash` match (`normalized_ast_nodes >= 5`, or exact non-empty module file bytes) → `moved`, `renamed`, `moved_and_renamed`, or reordered-duplicate `moved` (`unique_norm_ast`).
     4. Conservative fuzzy Jaccard (`>= 0.85`, margin `>= 0.15` in **both** directions, `>= 5` nodes) → `renamed_or_moved_fuzzy` (`fuzzy_margin`). Ties, near-ties, or trivial identical helpers (`< 5` nodes) emit explicit `ambiguous_match` records and assign **new** `lineage_id`s rather than fabricating continuity.
     5. Unmatched old symbols whose target file has `partial`, `error`, `excluded_oversized`, `excluded_encoding`, `excluded_binary`, or `excluded_lfs` emit **`indeterminate`** (`coverage_insufficient`) rather than fabricating a `deleted` claim. Cleanly removed or cleanly parsed files emit `deleted` (`unmatched_old`).
     6. Unmatched new symbols receive fresh `lineage_id`s and emit `added` (`unmatched_new`).
   - Raw `match_score` values are explicitly uncalibrated structural overlap ratios, never probabilities.

5. **Real Incremental Reuse & Crash-Safe Publication:**
   - During sync, target Python blobs matching the base snapshot's `(file_path, git_blob_oid, raw_sha256, status='parsed', parser_version, parser_config_sha256)` reuse the verified blob and parsed symbol structure (creating new target-snapshot `sv_` IDs and records while skipping `cat-file blob` and Tree-sitter parsing). `reused_file_count`, `reparsed_file_count`, `reused_bytes`, and `reparsed_bytes` are recorded truthfully on `index_generations`.
   - Final publication acquires a `SELECT ... FOR UPDATE` row lock on `repositories`, checks `expected_base_snapshot_id` compare-and-set against the current published generation, flips states atomically in one transaction, and cleans unreferenced `.staging/<job_id>/` artifacts.
   - Cancellation occurring after atomic publication truthfully reports the published result rather than claiming rollback.

## Consequences

- **Positive:** Closes the DNS-rebinding TOCTOU window in `git fetch`; guarantees immutable historical evidence, deterministic prefix-trie inputs, auditable conservative lineages, crash-safe atomic syncs, and truthful incremental reuse accounting.
- **Negative:** Small/trivial helpers and aggressive refactors split lineages conservatively (recorded explicitly via `ambiguous_match`); shallow remotes beyond `max_fetch_depth` require raising the configured bound or explicit non-chain policy.
