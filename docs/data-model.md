# STRATUM Persistent Data Model & Artifact Lifecycle

> **Status:** Phase 00 logical schema specification (`PROPOSED`). **No Alembic migrations or SQLAlchemy models are written in Phase 00** (implemented starting Phase 01–03). PostgreSQL is the authoritative source of truth.

## 1. Design Principles

1. **Immutable snapshots, versioned generations:** Git commit snapshots and published `index_generations` are immutable once marked `published`/`ready`. Updates create new rows and generations rather than mutating historical state in place.
2. **Strict tenant/repository scoping:** Every data table carrying repository content includes `repository_id` (directly or via non-nullable FK chain) with composite foreign keys/indexes where needed to prevent cross-repository joins or IDOR leaks.
3. **Database-backed durable job queue:** Jobs survive process restarts via `lease_owner`, `lease_expires_at`, `heartbeat_at`, `attempt`, `max_attempts`, and `idempotency_key`.
4. **Two-phase artifact publication:** Binary artifacts (`artifacts/`) are written to a staging path, fsynced, and SHA-256 verified before the PostgreSQL transaction flips state to `published` or `active`.
5. **Migration discipline:** All schema changes go through versioned Alembic migrations under `db/migrations/`. Never use destructive `drop_all`/`create_all` at startup.

## 2. Logical Entity-Relationship Overview

```mermaid
erDiagram
    users ||--o{ sessions : has
    users ||--o{ repository_memberships : holds
    repositories ||--o{ repository_memberships : grants
    repositories ||--o{ snapshots : contains
    snapshots ||--o{ index_generations : publishes
    repositories ||--o{ symbol_lineages : tracks
    snapshots ||--o{ symbol_versions : records
    symbol_lineages ||--o{ symbol_versions : groups
    snapshots ||--o{ structural_edges : contains
    snapshots ||--o{ changes : compares_base_target
    symbol_versions ||--o{ dynamic_memory : indexes
    repositories ||--o{ checkpoints : scopes
    index_generations ||--o{ dynamic_memory : bounds
    users ||--o{ jobs : owns
    repositories ||--o{ jobs : targets
    checkpoints ||--o{ evaluation_runs : evaluates
    index_generations ||--o{ evaluation_runs : pins
    evaluation_runs ||--o{ metrics : records
    users ||--o{ audit_events : performs
```

## 3. Logical Tables, Keys, Constraints & Indexes

### 3.1 Authentication & Authorization

| Table | PK | Key Columns & Constraints | Indexes |
| --- | --- | --- | --- |
| `users` | `id` (UUID) | `username` (UNIQUE, NOT NULL), `email` (UNIQUE nullable), `password_hash` (Argon2id, NOT NULL), `global_role` (`user` \| `admin`), `is_active` (bool), `created_at`, `updated_at` | Unique on `lower(username)` |
| `sessions` | `id` (UUID) | `user_id` (FK→`users.id` ON DELETE CASCADE), `token_hash` (UNIQUE, SHA-256 of opaque session token), `expires_at`, `revoked_at` (nullable), `created_at`, `last_seen_at`, `user_agent_hash` | `(user_id, revoked_at)`, `(expires_at)` |
| `repository_memberships` | `(repository_id, user_id)` | `role` (`viewer` \| `maintainer` \| `owner`), `granted_by` (FK→`users.id`), `created_at` | `(user_id, repository_id)` |

*Auth rule:* Opaque session tokens are stored **only** as SHA-256 hashes. No plaintext passwords or tokens ever persist.

### 3.2 Repositories, Snapshots & Generations

| Table | PK | Key Columns & Constraints | Indexes |
| --- | --- | --- | --- |
| `repositories` | `id` (UUID) | `owner_id` (FK→`users.id`), `name`, `normalized_origin_url` (NOT NULL), `origin_kind` (`https_allowlisted` \| `local_fixture`), `default_ref`, `license_id` (nullable), `allow_parametric_training` (bool, default `false`), `ingestion_status` (`pending` \| `ready` \| `error` \| `deleting`), `active_checkpoint_id` (FK→`checkpoints.id`, nullable), `latest_snapshot_sha` (nullable), `created_at`, `deleted_at` (nullable) | `(owner_id, normalized_origin_url)` UNIQUE where `deleted_at IS NULL` |
| `snapshots` | `id` (UUID) | `repository_id` (FK→`repositories.id`), `commit_sha` (CHAR(40), lowercase hex CHECK), `first_parent_sha` (CHAR(40) nullable), `parent_shas` (JSONB array), `first_parent_index` (INT nullable), `author_date` (TIMESTAMPTZ, metadata only), `commit_date` (TIMESTAMPTZ, metadata only), `tree_sha` (CHAR(40)), `parse_summary` (JSONB: counts of parsed/partial/failed/excluded files), `state` (`staging` \| `ready` \| `failed`), `created_at` | UNIQUE `(repository_id, commit_sha)`; `(repository_id, first_parent_index)` |
| `index_generations` | `id` (UUID) | `repository_id` (FK→`repositories.id`), `snapshot_id` (FK→`snapshots.id`), `generation_seq` (BIGINT monotonic per repo), `state` (`staging` \| `validating` \| `published` \| `failed` \| `retired`), `trie_artifact_sha256` (nullable), `tokenizer_sha256` (nullable), `active_symbol_count` (INT), `delta_symbol_count` (INT), `published_at` (nullable), `retired_at` (nullable), `UNIQUE(repository_id, generation_seq)` | `(repository_id, snapshot_id, state)` |

*Snapshot visibility rule:* Public query APIs select **only** `index_generations.state = 'published'` and `snapshots.state = 'ready'`. In-flight requests pin `index_generation_id` at start and retain read access until retired + grace window (default 15 minutes).

### 3.3 Structural Index, Lineages, Edges & Diffs

| Table | PK | Key Columns & Constraints | Indexes |
| --- | --- | --- | --- |
| `symbol_lineages` | `id` (TEXT `ln_...`) | `repository_id` (FK→`repositories.id`), `first_seen_snapshot_id` (FK→`snapshots.id`), `initial_address`, `initial_kind`, `created_at` | `(repository_id, id)` |
| `symbol_versions` | `id` (TEXT `sv_...`) | `repository_id` (FK→`repositories.id`), `snapshot_id` (FK→`snapshots.id`), `lineage_id` (FK→`symbol_lineages.id`), `parent_symbol_version_id` (nullable self-FK), `qualified_address` (TEXT, NOT NULL), `symbol_name`, `symbol_kind` (`module` \| `class` \| `method` \| `function`), `decorator_role`, `file_path` (POSIX relative, CHECK no `..`/leading `/`), `start_line` (INT ≥ 1), `end_line` (INT ≥ `start_line`), `start_byte` (INT ≥ 0), `end_byte` (INT > `start_byte`), `blob_sha256` (CHAR(64)), `body_hash` (CHAR(64)), `normalized_ast_hash` (CHAR(64) nullable), `signature_text`, `docstring_text` (nullable, capped), `parse_status` (`ok` \| `partial`), `is_active` (bool, default `true`), `UNIQUE(snapshot_id, qualified_address)` | `(repository_id, snapshot_id, is_active)`; `(snapshot_id, parent_symbol_version_id)`; `(lineage_id, snapshot_id)` |
| `structural_edges` | `id` (UUID) | `repository_id`, `snapshot_id`, `source_symbol_version_id` (FK→`symbol_versions.id`), `target_symbol_version_id` (nullable FK), `target_external_name` (nullable TEXT), `edge_kind` (`contains` \| `imports` \| `inherits`), `UNIQUE(snapshot_id, source_symbol_version_id, edge_kind, target_symbol_version_id, target_external_name)` | `(snapshot_id, source_symbol_version_id)`, `(snapshot_id, target_symbol_version_id)` |
| `changes` | `id` (UUID) | `repository_id`, `base_snapshot_id` (FK→`snapshots.id`, nullable for initial), `target_snapshot_id` (FK→`snapshots.id`), `change_kind` (`unchanged` \| `added` \| `modified` \| `moved` \| `renamed` \| `moved_and_renamed` \| `renamed_or_moved_fuzzy` \| `deleted` \| `ambiguous_match`), `old_symbol_version_id` (nullable FK), `new_symbol_version_id` (nullable FK), `match_rule`, `match_confidence` (FLOAT ∈ [0,1]), `evidence_json` (JSONB) | `(repository_id, base_snapshot_id, target_snapshot_id, change_kind)` |

### 3.4 Dynamic Memory & Model Registry

| Table | PK | Key Columns & Constraints | Indexes |
| --- | --- | --- | --- |
| `dynamic_memory` | `id` (UUID) | `repository_id`, `model_namespace_id` (TEXT, isolates tenant/repo checkpoints!), `symbol_version_id` (FK→`symbol_versions.id`), `qualified_address`, `change_kind`, `valid_from_generation_seq` (BIGINT NOT NULL), `valid_to_generation_seq` (BIGINT nullable, CHECK `> valid_from_generation_seq`), `indexed_tokens_text` (TEXT), `revision` (INT), `created_at` | `(repository_id, model_namespace_id, valid_from_generation_seq, valid_to_generation_seq)` |
| `checkpoints` | `id` (UUID) | `repository_id` (nullable only for global base/public demo), `model_namespace_id` (TEXT NOT NULL), `parent_checkpoint_id` (nullable self-FK), `kind` (`base_zs` \| `dsi` \| `trained_stair` \| `consolidation_candidate` \| `naïve_seq` \| `smoke_demo`), `base_model_id`, `base_model_revision`, `tokenizer_sha256` (CHAR(64)), `config_sha256` (CHAR(64)), `adapter_artifact_sha256` (CHAR(64) nullable), `training_manifest_sha256` (CHAR(64) nullable), `training_cutoff_commit_sha` (CHAR(40) nullable), `status` (`training` \| `validating` \| `validated_candidate` \| `active` \| `rejected` \| `archived` \| `corrupt` \| `purged`), `compatibility_json` (JSONB), `validation_gate_json` (JSONB nullable), `created_by` (FK→`users.id`), `created_at`, `promoted_at` (nullable) | `(model_namespace_id, status)`; `(repository_id, status)` |

### 3.5 Jobs, Evaluations & Audit Trail

| Table | PK | Key Columns & Constraints | Indexes |
| --- | --- | --- | --- |
| `jobs` | `id` (UUID) | `owner_id` (FK→`users.id`), `repository_id` (nullable FK), `job_type` (`ingest` \| `sync` \| `train` \| `consolidate` \| `evaluate` \| `delete_repo`), `status` (`queued` \| `running` \| `succeeded` \| `failed` \| `cancelled`), `resource_class` (`cpu` \| `gpu_exclusive`), `idempotency_key` (nullable TEXT), `request_payload_json` (JSONB, redacted), `progress_pct` (INT 0–100), `progress_message`, `attempt` (INT default 0), `max_attempts` (INT default 3), `lease_owner` (nullable TEXT), `lease_expires_at` (nullable TIMESTAMPTZ), `heartbeat_at` (nullable TIMESTAMPTZ), `cancel_requested` (bool), `checkpoint_ref` (nullable TEXT), `error_code` (nullable TEXT), `error_message_sanitized` (nullable TEXT), `artifact_refs` (JSONB), `correlation_id` (UUID), `created_at`, `started_at`, `finished_at` | UNIQUE `(owner_id, job_type, idempotency_key)` where `idempotency_key IS NOT NULL`; `(status, resource_class, created_at)` for dequeue; `(lease_expires_at)` where `status = 'running'` |
| `evaluation_runs` | `id` (UUID) | `repository_id` (nullable for cross-repo), `protocol_id` (e.g., `stratum_eval_v1`), `protocol_sha256`, `dataset_manifest_sha256`, `checkpoint_id` (nullable FK), `index_generation_id` (nullable FK), `mode`, `seed` (INT), `split` (`val` \| `test` \| `test_unseen_repo`), `status`, `hardware_json`, `config_json`, `raw_artifact_sha256` (nullable), `limitations_note`, `created_by`, `created_at`, `finished_at` | `(protocol_id, split, mode, created_at)` |
| `metrics` | `id` (UUID) | `evaluation_run_id` (FK→`evaluation_runs.id` ON DELETE CASCADE), `metric_name`, `slice_key` (e.g., `overall`, `change:added`, `query_source:human_reviewed`), `metric_value` (DOUBLE PRECISION nullable for N/A), `ci_low` (nullable), `ci_high` (nullable), `sample_count` (INT), `UNIQUE(evaluation_run_id, metric_name, slice_key)` | `(evaluation_run_id, metric_name)` |
| `audit_events` | `id` (UUID) | `actor_user_id` (nullable FK), `action` (e.g., `repo.register`, `model.promote`, `model.rollback`, `repo.delete`, `auth.login_failed`), `resource_type`, `resource_id`, `repository_id` (nullable), `outcome` (`allow` \| `deny` \| `error`), `correlation_id`, `metadata_json` (strictly redacted), `created_at` | `(repository_id, created_at DESC)`; `(actor_user_id, created_at DESC)` |

## 4. Transactional Boundaries & Failure Recovery

| Operation | Transaction Boundary | Failure Recovery |
| --- | --- | --- |
| Sync & Publish Generation | Staging inserts run in chunked TXs with `state='staging'`. Artifact writes (`trie`, blobs) happen outside DB TX in `.staging/<job_id>/` → SHA-256 check → atomic rename. Final promotion is **one short TX**: verify integrity counts, flip `index_generations.state = 'published'`, update `dynamic_memory` validity bounds, mark `snapshots.state = 'ready'`, mark `jobs.status = 'succeeded'`. | Crash before final TX leaves prior `published` generation intact; sweeper deletes stale `staging` rows and orphaned `.staging/<job_id>/` files. |
| Model Promote / Rollback | Single serializable/row-locked TX on `repositories` + `checkpoints`: verify target artifact checksum on disk *before* TX, verify `tokenizer_sha256` & `model_namespace_id` match, demote old `active` → `archived`, promote target → `active`, update `repositories.active_checkpoint_id`, insert `audit_events`. | On artifact corruption or DB conflict, transaction aborts and old `active` checkpoint stays live; corrupt artifact flagged `corrupt`. |
| Repository Deletion | TX marks `repositories.ingestion_status = 'deleting'` and revokes memberships; async `delete_repo` job deletes unreferenced repo blobs/tries/dynamic memory, marks repo-scoped checkpoints `purged` (with explicit note if shared/exported weights exist externally), writes final `audit_events` row. | Idempotent step-by-step cleanup; resumes safely on worker restart. Backups retain data until retention expiry (documented in [limitations.md](limitations.md)). |

## 5. Artifact Storage Layout & Naming (`artifacts/`)

All local artifacts are stored outside the served web root and validated against path traversal:

```text
artifacts/
├── .staging/<job_id>/              # ephemeral; cleaned on failure/startup
├── blobs/<sha256[0:2]>/<sha256>    # immutable raw Git blob bytes (read-only)
├── tries/<sha256[0:2]>/<sha256>.trie.json   # serialized snapshot token prefix trie + metadata
├── faiss/<sha256[0:2]>/<sha256>.faiss       # dense baseline index ONLY
├── checkpoints/<checkpoint_id>/
│   ├── adapter_model.safetensors   # safe format only (NO pickle)
│   ├── adapter_config.json
│   └── manifest.json               # hashes, base revision, tokenizer hash, cutoff SHA, gates
└── evaluations/<evaluation_run_id>/
    ├── manifest.json
    ├── predictions.jsonl
    └── summary.json
```

**No-pickle policy:** Checkpoint loading rejects `.pkl`, `.pickle`, `.pt`/`.bin` arbitrary pickle payloads unless explicitly converted to `safetensors` and checksum-verified.
