# ADR-0014: Phase 09 Final Hard Semantic & Version-Absence Benchmark and Evaluation Plan

- **Status:** Accepted (Stage A — frozen before Stage B evaluation runs)
- **Date:** 2026-12-26
- **Scope:** Phase 09 (`stratum_py_real_final_v1`, Stage A human review gate, Stage B matched `B1–B8` / `P1` / `A1–A5` evaluation)
- **Related:** [ADR-0005](ADR-0005-dataset-evaluation-and-licensing.md), [ADR-0009](ADR-0009-phase04-dataset-baselines-and-ml-runtime.md), [ADR-0010](ADR-0010-phase05-stair-retriever-and-constrained-decoding.md), [ADR-0011](ADR-0011-phase06-dynamic-memory-and-fixed-routing.md), [ADR-0012](ADR-0012-phase07-adaptive-routing-consolidation-lifecycle.md), [ADR-0013](ADR-0013-phase08-fullstack-integration-and-serving.md), `experiments/protocols/stratum_eval_v1.yaml`, `experiments/protocols/stratum_eval_v1_addendum_p09.yaml`

## Context

Previous engineering diagnostics (`stratum_py_real_v1`, `v2`, `v3`) established platform correctness, baseline wiring, and preliminary continual-learning behavior, but are explicitly **repeated public-repository diagnostic benchmarks**:

- `v3` (`373` queries, `4,230` candidate versions) consists of `293` `copied_docstring_wrapped` queries, `54` `lexical_structural` queries, and `26` `no_answer` queries (`10` labeled `absent_in_snapshot` were largely out-of-domain too).
- High BM25/hybrid scores (`~86–94%` Recall@1) on docstring-wrapped `v3` do **not** demonstrate hard semantic generalization or temporal version-specific absence detection.
- Prior Phase 07 selective consolidation ran on a single engineering seed (`42`) and compared constrained parametric candidates rather than the full adaptive `P1` router over a 3-seed study.

Phase 09 requires a **two-stage gate**:

1. **Stage A (this ADR & dataset build):** Freeze construction rules, build a **fresh, separately versioned** hard semantic and real temporal version-absence benchmark (`stratum_py_real_final_v1`), audit leakage against `v1–v3` and across splits, produce a concise source-grounded review packet (`28` stratified rows), and **stop** until Prayas Kar records explicit per-row human review sign-off.
2. **Stage B (blocked until Stage A sign-off):** Execute matched `B1–B8`, full adaptive `P1`, and all five ablations (`A1–A5`) across seeds `[13, 42, 1337]` (with deterministic methods labeled clearly), compute paired family-cluster bootstrap CIs and Holm-Bonferroni corrections, persist runs, and report both positive and negative outcomes honestly.

## Decisions

### 1. Separate Versioned Final Benchmark (`stratum_py_real_final_v1`)

- All prior datasets (`v1`, `v2`, `v3`), manifests, qrels, signed `v3` review, `120` prior `evaluation_runs`, and `8` registered `model_checkpoints` remain **strictly unmodified**.
- Reuse the exact verified `4,230`-row licensed candidate universe (`data/generated/phase04_v3/corpus.jsonl`, SHA-256 `3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032`) spanning:
  - `pallets/click` (`BSD-3-Clause`, seen: `s0=6ec99f89`, `s1=61b69e96`, `s2=433aba86`)
  - `encode/httpx` (`BSD-3-Clause`, seen: `s0=6212e8fa`, `s1=4fb9528c`, `s2=e347fb5e`)
  - `pytest-dev/pluggy` (`MIT`, seen, `cand-03` tractable `B8` reference: `s0=54fb4ddd`, `s1=83ecca46`, `s2=0484f3b0`)
  - `pallets/itsdangerous` (`BSD-3-Clause`, `test_unseen_repo`, zero parametric training: `672971d6`)
- Author **fresh behavioral / semantic paraphrases** grounded in actual symbol source code and docstrings, strictly avoiding:
  - copied docstring spans (enforced by automated n-gram/token overlap checks),
  - destructive placeholder masks (`this unit`, `the helper`, etc.),
  - answer-identifier or exact file-path leakage in `hard_semantic` queries,
  - overlap with any query in `v1–v3`.

### 2. True Temporal Version-Absence Pairs (Replacing Out-of-Domain Proxies)

To genuinely test whether retrievers honor the exact target snapshot instead of leaking stale or future knowledge:

- **Deleted-absent pairs (`deleted_absent_at_s2`):** Real symbols present at `s0` and completely removed with zero active equivalent at `s2` (verified by full `s2` address + body search in `data/manifests/phase09_absence_evidence_v1.json`). Each pair contributes an **answerable `s0` query** and a **no-answer (`gold=[]`) `s2` query** inside the **same `query_family_id` and same split**.
- **Not-yet-introduced pairs (`not_yet_introduced_at_s0`):** Real symbols absent at `s0` (verified zero equivalent in `s0`) and introduced by `s2`. Each pair contributes a **no-answer (`gold=[]`) `s0` query** and an **answerable `s2` query** inside the **same `query_family_id` and same split**.
- **Replaced/renamed disambiguation:** Symbols moved/renamed (`KeepOpenFile → _KeepOpenFile`, `httpx/_utils.py::same_origin → httpx/_client.py::_same_origin`, `pluggy::_describe_str_failure → _describe_failure`) are **never** falsely labeled absent; they test `moved_or_renamed` / acquisition mapping instead.

### 3. Matched Evaluation Matrix (`B1–B8`, `P1`, `A1–A5`)

- `B1` (`bm25`), `B2` (`dense` `BAAI/bge-small-en-v1.5`), `B3` (`hybrid` RRF `k0=60`), `B5` (`zero_shot_structural`): deterministic baselines run once per split/snapshot and labeled deterministic.
- `B4` (`dsi`), `B6` (`trained_stair` static cutoff), `B7` (`naive_sequential_update`, `replay_ratio=0.0`), `P1` (`stratum` full adaptive routed parametric + versioned dynamic + replay consolidation), `B8` (`full_rebuild_retrain` on `cand-03` `pytest-dev/pluggy`): 3 seeds `[13, 42, 1337]` where GPU-tractable on RTX 5070 Ti 16 GB.
- Existing verified Phase 05 `B6` adapters (`b6_stair_v3_seed{13,42,1337}`) may be evaluated directly on `stratum_py_real_final_v1` **without** re-tuning because `stratum_py_real_final_v1` uses the exact same `s0` cutoff snapshots and was strictly authored after Phase 05 training completed.
- All five ablations are included:
  - `A1_no_structure` (remove path/AST hierarchy conditioning from prompt/target)
  - `A2_no_dynamic` (disable version-scoped dynamic memory path)
  - `A3_fixed_router` (replace adaptive router with fixed static weight routing)
  - `A4_no_replay` (remove replay buffer during consolidation)
  - `A5_no_trie_diag` (offline diagnostic only — disable prefix trie to measure raw invalid ID rate)
- Hypotheses `H1–H4`, bootstrap parameters (`seed=2026`, `10,000` iterations, `95%` CI, family-cluster paired resampling), and Holm-Bonferroni correction remain **unchanged** from `stratum_eval_v1.yaml`.

### 4. Threats to Validity & Pre-Declared Deviations

1. **Query authorship:** Stage A queries are AI-authored from source code and verified against a 28-row stratified human review packet signed by Prayas Kar (recorded as `ai_authored_human_sampled`, not independently crowdsourced).
2. **Base-LM pretraining overlap:** `Qwen2.5-Coder-1.5B-Instruct` may have seen public GitHub repositories (`click`, `httpx`, `pluggy`, `itsdangerous`) during pretraining. `test_unseen_repo` strictly denotes unseen by STRATUM's fine-tuned adapters and dynamic indexes.
3. **Single-machine hardware:** Wall-clock and VRAM numbers reflect the local RTX 5070 Ti 16 GB workstation and are reported alongside hardware metadata and seed variance.
4. **Retained Phase 08 caveats:** Phase 08 proved full desktop CPU/GPU workflows, tablet/mobile viewport overflow checks, and CLI/SDK persistence; interactive mobile tap-through and a dual-branch `P1` UI fixture demo are not retroactively claimed.

## Consequences

- **Positive:** Eliminates docstring-copy inflation and out-of-domain absence proxies; enforces an auditable human review gate before final numbers are ever computed; keeps all historical runs and checkpoints intact.
- **Negative / Cost:** Absolute scores on hard semantic paraphrases and temporal absence will likely drop substantially relative to diagnostic `v3` (`~86–94%`). Negative results and hypothesis non-rejections will be reported in full without post-hoc threshold edits.
