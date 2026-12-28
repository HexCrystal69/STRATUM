# ADR-0012: Phase 07 Adaptive Routing (`P1`), Bounded Replay, Selective Consolidation & Atomic Model Lifecycle

- **Status:** Accepted (frozen prior to Phase 07 training, routing selection, or promotion runs)
- **Date:** 2026-12-26
- **Related:** [ADR-0010](ADR-0010-phase05-stair-retriever-and-constrained-decoding.md); [ADR-0011](ADR-0011-phase06-dynamic-memory-and-fixed-routing.md); [stratum_eval_v1_addendum_p07.yaml](../../experiments/protocols/stratum_eval_v1_addendum_p07.yaml)

## Context

Phase 06 delivered persistent version-scoped dynamic memory (`0006_phase06_dynamic_memory`) and the fixed equal-weight `rrf_k0=60` prototype (`stair_dynamic_prototype`). Empirical evidence showed two clear gaps motivating Phase 07:
1. Fixed equal-weight RRF tied dynamic's rank-1 `TokenService.rotate_token` against `C0`-anchor parametric's rank-1 `TokenService` at `C2`, falling back to alphabetical tie-breaking.
2. Parametric weights remain frozen until a safe, selective, replay-backed consolidation promotes a compatible new checkpoint tuple atomically without forgetting prior repository knowledge.

## Decisions

1. **Adaptive Routing (`P1` / `stratum`, `packages/core/stratum_core/retrieval/router.py`):**
   - Strictly query-observable + bounded runtime signals only (ZERO gold labels, qrels, future source, or held-out categories):
     - Dynamic memory probe runs first (cheap, local, zero GPU): `dyn_available`, `dyn_member_count`, `dyn_top1_score`, `dyn_margin` (`top1 - top2`), `dyn_hit_count`.
     - Parametric `B6` signal (when sidecar available and invoked): `param_available`, `param_top1_lnorm` (unmasked `length_norm_logprob`), `param_margin` (`top1 - top2`), `param_hit_count`.
     - Query-observable properties: `query_token_count`, `has_identifier_token` (underscore/camelCase/dot/`::`).
   - Deterministic interpretable threshold policy (`router_policy_v1`) with actions: `dynamic_only`, `parametric_only`, `dual_rrf_weighted`, `abstain`, `degraded_dynamic_only`, `unavailable`.
   - Selected strictly on disjoint `val` split (excluding rejected Row 4 `q3_8a91ebd1b87f70ab`) via finite pre-registered grid optimizing validation utility (`MRR@10 + 0.25 * no_answer_recall`) subject to zero published violations. **Zero test-set tuning.**
   - When the parametric sidecar is offline, `P1` **explicitly** returns `degraded_dynamic_only` (only if `dynamic_memory` is ready and caller requests `allow_degraded=True` or via truthful `degraded=true` trace flag) or `503 MODE_RUNTIME_UNAVAILABLE` — never pretending full adaptive dual inference ran!

2. **Authorized Continual Data & Bounded Stratified Replay (`packages/core/stratum_core/memory/replay.py`):**
   - Source cutoff rule: for update `snap 0 → snap 1` on `encode/httpx` (`6212e8fa3b → 4fb9528c2f`, `MIT`, `seen_repo`), **only** source-to-address indexing tasks (`Task 1`) for newly added/modified/moved symbols at `4fb9528c2f` enter update training. **Zero** `val`/`test`/`test_unseen_repo` query text, qrels, or families ever enter training or replay.
   - Reserved unseen repo (`pallets/itsdangerous`) is strictly prohibited from training and replay.
   - Replay pool: original `snap 0` pre-cutoff `1,374` indexing symbols + `135` `train` queries across seen repos (`pluggy`, `click`, `httpx`), stratified deterministically by `(repository_slug, task_kind, symbol_kind)` within explicit budget (`max_examples=120`, `max_tokens=16384`).
   - Provenance/consent/revocation/cutoff/held-out adversarial guards reject malformed or leaking manifests before trainer execution.

3. **Selective Consolidation vs. Naïve `B7` (`packages/core/stratum_core/memory/consolidation.py`):**
   - Predeclared consolidation trigger policy (`consolidation_policy_v1`): evaluates observed dynamic member count (`min_dynamic_members=5`), change ratio (`min_change_ratio=0.01`), GPU lease availability, and minimum elapsed cooldown. Emits genuine **`trigger`** or **`defer`** decisions with full trace.
   - Matched GPU comparison starting from immutable parent `b6_stair_v3_seed42` (`5c85d21a...`):
     - `B6_static`: frozen parent (zero update).
     - `B7_naive`: sequential BF16 LoRA update on new/changed `httpx` `snap 1` source tasks **without replay**.
     - `B7_naive_matched_steps`: same no-replay update with step count matched to selective branch (controls for compute budget!).
     - `P1_selective`: identical new/changed `httpx` `snap 1` source tasks **plus bounded stratified replay** (`max_examples=120`).
   - All adapters saved immutably as `safetensors` with fresh-process reload verification; serving pointer never mutated during training.

4. **Forward Migration `0007_phase07_model_lifecycle` & Atomic Serving Tuple:**
   - Adds 3 tables (preserving `0001`–`0006`, all `120` prior `evaluation_runs`, `4` original `model_checkpoints`, and all dynamic revisions):
     - `active_model_tuples`: per-`(repository_id, namespace_key)` atomic CAS serving pointer binding `(checkpoint_id, anchor_key, anchor_commit_sha, dynamic_config_sha256, router_policy_version, calibrator_sha256, epoch, previous_tuple_id)`.
     - `model_lifecycle_audits`: append-only audit trail (`validate`, `reject`, `promote`, `rollback`, `defer`, `cancel`, `training_enqueued`).
     - `gpu_resource_leases`: persistent cross-process single-GPU lease preventing concurrent training OOM (`ttl_seconds`, `holder_id`, `job_id`, `expires_at`).
   - Widens `jobs.ck_jobs_job_type` to permit `'training_run'` and `'consolidation'`.
   - Atomic CAS promotion verifies `expected_epoch`, compatibility `(base_model_id, base_model_revision, tokenizer_sha256, target_format_version, weights_sha256)`, frozen validation-only acceptance gates, and compatible dynamic memory revision. Rollback atomically restores the exact previous compatible tuple.

5. **Real Background Job APIs & Single-GPU Policy:**
   - Adds `POST /api/v1/training/runs`, `POST /api/v1/training/consolidations`, `GET /api/v1/models`, `POST /api/v1/models/{checkpoint_id}/promote`, and `POST /api/v1/models/{checkpoint_id}/rollback` (RBAC admin/maintainer, CSRF, strict Pydantic allowlisted budgets, zero arbitrary paths/commands/URLs).
   - Cooperative cancellation enforced at step/batch boundaries; stale lease recovery preserves active serving pointer untouched.

## Consequences

- **Positive:** Completes STRATUM's core `P1` architecture end-to-end with genuine replay, honest `B7` comparison, validation-calibrated adaptive routing, atomic compatible tuple promotion/rollback, and cross-process GPU lease fencing.
- **Limitations:** `v3` remains an engineering diagnostic benchmark; final scientific superiority claims await Phase 09's independently reviewed hard semantic & version-absence benchmark. Single-GPU workstation serializes training jobs.