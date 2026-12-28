# STRATUM Research Methodology and Experimental Protocol

> **Status:** Phase 00 pre-registration (`PROPOSED`, protocol `stratum_eval_v1`). **No experiments, benchmarks, model downloads, or repository clones have been executed.** Every metric threshold below is a pre-registered target or decision rule, **not** a measured result.

## 1. Related-Work Review

All 10 starting references from [README.md](../README.md) Section 13 were inspected via web search against primary publisher/arXiv/ACL Anthology pages (2026-12-24). Where a paper's internal implementation detail, exact update cost, or handling of an edge case was **not verifiable** from the abstract/summary sources accessed in Phase 00, it is explicitly marked `unverified` rather than guessed.

### 1.1 Literature Comparison Matrix

| Paper / Venue / ID | Retrieval Representation & Identifier Scheme | Integrating New / Changed Knowledge | Deletion, Renaming, Temporal Versioning & Historical Queries | Reported Datasets & Costs / Headline Results | Relevance to STRATUM & Specific Distinctions |
| --- | --- | --- | --- | --- | --- |
| **STAIR** — Pulivarthi, Kumar, Kumar, Sen, Bhat, Joshi (2026). *STAIR: A novel dataset and LLM based retriever for document structure augmentation*. [arXiv:2609.03874](https://arxiv.org/abs/2609.03874) (`cs.AI`) | Generative LLM retriever conditioned on global document Table of Contents (ToC); generates structured hierarchical section/leaf addresses constrained via prefix trie. | Static corpus assumption in reported benchmark; no incremental continual-update or dynamic memory mechanism reported (`unspecified`). | `unspecified` / not designed for multi-commit deletion, symbol renaming, or historical snapshot queries. | **SearchTome** (18 books, 6 domains). Reported Recall@1: STAIR **82.6%** vs. DSI 76.9%, DPR 68.7%, BM25 59.5%, out-of-the-box Mistral 13.8%; hallucination rate <0.05%. Training compute cost: `unverified` (full PDF not parsed in Phase 00). | **Primary parametric foundation.** STRATUM adapts hierarchical structure-conditioned generative retrieval from static book ToCs to evolving Git code hierarchies (`file → module → class → method/function`) plus versioned dynamic memory and continual consolidation. |
| **DSI** — Tay et al. (2022). *Transformer Memory as a Differentiable Search Index*. NeurIPS 2022; [arXiv:2202.06991](https://arxiv.org/abs/2202.06991) | Single seq2seq Transformer (T5) memorizing corpus; explores unstructured atomic, naive string, and semantic hierarchical clustering `docid`s. | Static indexing; adding new documents requires retraining (`not addressed`). | `unspecified` (static document collection). | NQ / document retrieval benchmarks (exact cost table `unverified` here). | Establishes core indexing + retrieval dual-task framing (`doc → id`, `query → id`). **Baseline B4** (without explicit repository structure). |
| **NCI** — Wang et al. (2022). *A Neural Corpus Indexer for Document Retrieval*. NeurIPS 2022; [arXiv:2206.02743](https://arxiv.org/abs/2206.02743) | Seq2seq with hierarchical k-means semantic `docid`s, prefix-aware weight-adaptive decoder, synthetic query generation & consistency regularization. | Static indexing; clustering/decoder tied to fixed corpus (`not addressed`). | `unspecified` (static corpus). | NQ320k, TriviaQA (`unverified` exact training GPU hours). | Demonstrates value of hierarchical prefix decoding and query augmentation for generative retrieval. STRATUM uses **deterministic code AST/path hierarchy** instead of latent k-means clusters, enabling stable structural diffs. |
| **DSI++** — Mehta et al. (2023). *DSI++: Updating Transformer Memory with New Documents*. EMNLP 2023; [arXiv:2212.09744](https://arxiv.org/abs/2212.09744) | Continual DSI with seq2seq docid decoding (same paradigm as DSI). | Sharpness-Aware Minimization (SAM) for flatter loss basins + generative memory (pseudo-query rehearsal) over sequential corpus blocks. | Handles **additions** across sequential slices; deletion, renaming, and explicit historical snapshot pinning `unspecified`. | Continual NQ and MS MARCO (5 incremental blocks). Reported: **+21.1% avg Hits@10** on NQ vs. baselines, **+12%** doc memorization stability, **6× fewer model updates** than full retrain. | Motivates replay/rehearsal to mitigate catastrophic forgetting. STRATUM adds explicit version-scoped dynamic memory between consolidations and enforces Git-commit snapshot validity. |
| **Dynamic GR** — Kim et al. (2024). *Exploring the Practicality of Generative Retrieval on Dynamic Corpora*. EMNLP 2024; [ACL 2024.emnlp-main.755](https://aclanthology.org/2024.emnlp-main.755/) | Generative retrieval evaluated on streaming dynamic document corpora vs. Dual Encoders (DE). | Incremental/streaming corpus updates (specific optimizer details `unverified` from summary). | Evaluates temporal/dynamic streams and distribution shifts; software symbol renaming and exact commit-snapshot rollback `unspecified`. | StreamingQA / DynamicIR. Reported: **4–11%** higher adaptability vs. DE, **~4× smaller storage**, **~6× faster indexing**, higher inference latency than DE. | Provides empirical evidence that GR can outperform DE on evolving corpora while identifying latency trade-offs. Motivates reporting storage, indexing, and p50/p95 serving latency separately. |
| **ICICLE** — Den et al. (2026). *ICICLE: Expanding Retrieval with In-Context Documents*. Findings of EMNLP 2026; [ACL 2026.findings-emnlp.213](https://aclanthology.org/2026.findings-emnlp.213/) / [arXiv:2605.26902](https://arxiv.org/abs/2605.26902) | Generative retriever combining parametric index with in-context `(doc, docid)` pairs, `[COPY]` routing mechanism, preference calibration & long-context adaptation. | Inference-time corpus expansion via context window; avoids immediate retraining/forgetting. | Handles newly added docs via context; bounded by context length; deletion/rename semantics and exact historical commit pinning `unspecified`. | Datasets & latency overhead `unverified` from abstract-level check. | Conceptually closest to dual-path (parametric + dynamic) routing! **Distinction:** STRATUM keeps dynamic memory **external and version-pinned** (no context-window blowup on large repos) with transparent lexical/structural scoring and periodic consolidation. |
| **PAMT** — Mekonnen, Tang, de Rijke (2026). *A Parametric Memory Head for Continual Generative Retrieval*. [arXiv:2604.23388](https://arxiv.org/abs/2604.23388) (SIGIR) | Frozen backbone + modular Parametric Memory Head (product-key memory) yielding sparse hidden-space residual corrections during prefix-trie constrained decoding. | Two-stage Post-Adaptation Memory Tuning: updates sparse, budgeted memory values prioritized by decoding-time access statistics. | Sequential disjoint corpus increments; deletion/renaming/exact versioned historical queries `unspecified`. | MS MARCO & NQ sequential increments. Exact compute cost table `unverified` from abstract check. | Shows modular budgeted continual memory reduces cross-slice interference. STRATUM uses standard **LoRA/QLoRA adapters + replay** for hardware/library simplicity in v1; PAMT-style memory heads are future work (documented in [limitations.md](limitations.md)). |
| **DOME** — Zhang et al. (2026). *Model Editing for New Document Integration in Generative Information Retrieval*. WWW; [arXiv:2603.02773](https://arxiv.org/abs/2603.02773) | DocID-oriented model editing targeting critical layers with discriminative edit vectors for new docID mappings. | One-shot/localized weight editing instead of sequential full fine-tuning. | Focused on **new document integration**; deletions, renames, and version-pinned code snapshots `unspecified`. | Exact datasets/costs `unverified` from abstract check. | Demonstrates parameter-localized integration. STRATUM differs by addressing full repository churn (add/modify/move/rename/delete) with non-parametric versioned delta memory first, then gated consolidation. |
| **RepoBench** — Liu, Xu, McAuley (2023/ICLR 2024). *RepoBench: Benchmarking Repository-Level Code Auto-Completion Systems*. [arXiv:2306.03091](https://arxiv.org/abs/2306.03091) | Repository-level code retrieval (`RepoBench-R`), completion (`RepoBench-C`), and pipeline (`RepoBench-P`); [GitHub](https://github.com/Leolty/repobench) (`CC-BY-4.0`). | Static benchmark snapshots; evaluates cross-file context retrieval, not continual generative index updates. | Static per-example snapshot; no longitudinal multi-commit rename/delete evolution benchmark. | Python & Java GitHub repos; standard IR/EM/Edit-Similarity metrics. | Validates repository-level retrieval evaluation framing for code. STRATUM instead focuses on **natural-language-to-symbol retrieval across evolving first-parent Git histories**. |
| **RepoGraph** — Ouyang et al. (2024/ICLR 2025). *RepoGraph: Enhancing AI Software Engineering with Repository-level Code Graph*. [arXiv:2410.14684](https://arxiv.org/abs/2410.14684) | Line-level code graph navigation plug-in; [GitHub](https://github.com/ozyyshr/RepoGraph) (`Apache-2.0`). | Static/per-task graph construction for SWE agents. | Per-task snapshot; not a generative retriever or continual memory benchmark. | SWE-bench, CrossCodeEval. | Confirms value of structural code representations. STRATUM uses lightweight AST hierarchy & supported edges as **retrieval metadata/conditioning**, deliberately keeping a full graph-intelligence engine out of scope. |

### 1.2 Detailed Review of STAIR (`arXiv:2609.03874`) & Reproduction Feasibility

- **Verified methodology (from arXiv/HF/secondary summaries):**
  - STAIR replaces flat arbitrary chunking with the document's **Table of Contents (ToC)** as global semantic structure.
  - It trains an LLM-based generative retriever (adapting DSI principles, fine-tuned via QLoRA on instruction/supervision pairs in Mistral-class setups per community summaries) to predict structured hierarchical leaf identifiers directly from model parameters.
  - At inference time, a **prefix trie** over valid ToC headings/titles constrains decoding, yielding reported `<0.05%` hallucination rate and `82.6%` Recall@1 on SearchTome.
- **Unverified / unavailable details (honest replication constraints):**
  1. **Official code & SearchTome link status:** Web verification indicates the preprint's original `anonymous.4open.science` link is **no longer active**. Third-party community rebuilds exist (e.g., `SGK86/searchtome-subset` on Hugging Face, `Auto-STAIR` implementations), whose licensing/completeness do not establish an official IBM release.
  2. **Exact loss weighting, prompt templates, beam size, negative sampling, and exact training GPU hours** were **not** verified from the raw full-text PDF in Phase 00 (no PDF download performed).
  3. **Domain gap:** SearchTome contains 18 static books across 6 domains—**not** evolving Git software repositories with AST symbols, duplicate names, renames, deletions, or snapshot versioning.
- **Decision (see [ADR-0005](adr/ADR-0005-dataset-evaluation-and-licensing.md)):** STRATUM does **not** depend on SearchTome or claim an exact faithful reproduction of original STAIR. We explicitly label our parametric model **"STAIR-style structure-conditioned generative retriever (adapted for evolving Python repositories)"** and construct an **independent, permissively licensed Python repository evolution benchmark**.

## 2. Primary Research Gap & Testable Research Question

- **Primary Research Gap:** Prior structure-aware generative retrieval (STAIR) assumes static corpora with fixed ToC hierarchies, while continual generative retrieval methods (DSI++, Dynamic GR, ICICLE, PAMT, DOME) evaluate primarily document-stream **additions** on NLP datasets (NQ, MS MARCO, StreamingQA) without addressing **software-repository-specific structural versioning**—specifically immutable Git-commit pinning, symbol-level edits/moves/renames/deletions, duplicate/nested symbol disambiguation, abstention on unanswerable/deleted targets, and strict zero cross-snapshot evidence guarantees.
- **Testable Research Question (RQ):**
  > *On evolving Python repositories modeled along explicit first-parent Git commit chains, can a version-constrained, structure-aware generative retriever combining parametric STAIR-style memory, version-scoped dynamic memory, and budgeted replay consolidation (P1: STRATUM) simultaneously improve new/changed-symbol recall over static STAIR (B6), reduce retention loss on unchanged symbols compared to naïve sequential updates (B7), maintain zero published version violations, and incur lower measured update cost than full retraining (B8) under matched corpus, candidate granularity, and label budgets?*
- **Established Prior Work vs. Proposed Contribution:**
  - *Established:* Generative indexing & docid decoding (DSI, NCI), hierarchy-conditioned GR + trie decoding (STAIR), replay/flatter-basin continual updates (DSI++), dynamic GR vs. DE trade-offs (Kim et al.), hybrid parametric + external/context memory (ICICLE), code benchmarks/graphs (RepoBench, RepoGraph).
  - *Proposed (to be empirically tested, **not** assumed superior or globally novel):* End-to-end integration of (a) separate `symbol_version_id` / `lineage_id` / `qualified_address` identities across first-parent Git history, (b) snapshot-scoped constrained decoding + mandatory post-validation for strict version consistency, (c) transparent version-scoped dynamic memory with RRF calibration, (d) gated LoRA replay consolidation with rollback, and (e) a chronological, leakage-controlled multi-commit Python evaluation benchmark.

## 3. Deterministic Multi-Commit Fixture (`fixture_spec_v1`)

Full machine-readable specification: [data/manifests/fixture_spec_v1.yaml](../data/manifests/fixture_spec_v1.yaml).

The synthetic Python fixture (`stratum-fixture-py`) contains 5 deterministic commits (`C0`–`C4`) covering:
- **C0 (Base):** Modules, classes, methods, async functions, nested closure (`make_validator.check`), duplicate names (`@overload` + implementation, `@property` getter/setter, conditional redefinition).
- **C1 (Additions & Modification):** New module `billing/invoice.py`, modified body of `auth/tokens.py::TokenService.validate_token`, new nested helper.
- **C2 (Rename & Move):** Exact-body move of `utils/hash.py::digest_bytes` → `security/crypto.py::digest_bytes` (must retain `lineage_id`), rename of `TokenService.refresh_token` → `TokenService.rotate_token` (fuzzy/exact rule check).
- **C3 (Deletion & Ambiguous Match):** Deletion of legacy `auth/legacy.py::old_verify` (must be absent in `C3`, still retrievable in `C0`–`C2`); simultaneous replacement/swap of two near-identical trivial helpers `helpers.py::noop_a` / `noop_b` (must flag `ambiguous_match` and assign new `lineage_id`s rather than fabricating continuity).
- **C4 (Re-introduction / Empty-file edge / Syntax-error file):** Syntax-error file (`broken.py`) recorded with `parse_status = 'partial'|'failed'`, binary asset excluded, doc/query negative controls (`no-answer` queries targeting deleted or nonexistent symbols).

Fixture expected outputs define **structural truth and invariants** (symbol counts, `change_kind`, lineage continuity, collision disambiguation, active membership per commit), **not** fake retrieval scores.

## 4. Candidate Public Python Repositories

Full manifest: [data/manifests/candidate_repositories.yaml](../data/manifests/candidate_repositories.yaml). **None have been cloned in Phase 00.**

| ID | Repository | Verified License | Role in Benchmark | Selection Rationale |
| --- | --- | --- | --- | --- |
| `cand-01` | [`pallets/click`](https://github.com/pallets/click) | BSD-3-Clause | Seen-repo evolution (Train/Val/Test chronological chain) | Clean Python package, rich multi-year first-parent history, classes/decorators/nested helpers. |
| `cand-02` | [`encode/httpx`](https://github.com/encode/httpx) | BSD-3-Clause | Seen-repo evolution (Train/Val/Test chronological chain) | Async/sync methods, typing overloads, clear refactors/renames/deletions across versions. |
| `cand-03` | [`pytest-dev/pluggy`](https://github.com/pytest-dev/pluggy) | MIT | Seen-repo compact evolution & fast smoke validation | Small, self-contained codebase ideal for tractable B8 full-retrain reference & ablation sweeps. |
| `cand-04` | [`pallets/itsdangerous`](https://github.com/pallets/itsdangerous) | BSD-3-Clause | **Unseen-repository generalization** (held out completely from training!) | Compact security/signing codebase with zero overlap with training repos (`cand-01..03` or `python-attrs/attrs`). |
| `cand-05` | [`python-attrs/attrs`](https://github.com/python-attrs/attrs) | MIT | Reserve candidate (if a primary repo lacks sufficient change-type balance) | High-quality Python library with extensive structural evolution. |

*Restriction note:* Exact target commit SHAs, file exclusions (vendored/generated/test fixtures), and dataset SHA-256 hashes will be recorded only when cloned in Phase 02–04. Never fabricate hashes or commit SHAs before ingestion.

## 5. Dataset Schema, Chronological Splits & Leakage Controls

### 5.1 Query-Label Record Schema

Each evaluation/training record (`queries.jsonl`) contains:
- `query_id`: deterministic immutable ID
- `dataset_split`: `train` | `val` | `test` | `test_unseen_repo`
- `repository_id`, `commit_sha` (full 40-char), `first_parent_index`
- `query_text`, `query_source`: `human_reviewed` | `synthetic_llm_draft_reviewed` | `synthetic_template` (reported **separately** per subset!)
- `query_family_id`: groups paraphrases/templates so no family crosses splits
- `change_type`: `unchanged` | `added` | `modified` | `moved` | `renamed` | `deleted_at_snapshot` | `negative_no_answer` | `duplicate_ambiguous`
- `relevant_symbol_version_ids`: list (empty `[]` for `negative_no_answer` / `deleted_at_snapshot` queried at post-deletion commit)
- `superseded_symbol_version_ids`: optional list of outdated versions for computing `stale_retrieval_rate`
- `review_status`: `verified` | `ambiguous_excluded` | `pending`
- `cutoff_commit_sha`: latest commit permitted for any training/feature derivation of this split

### 5.2 Chronological Split & Cutoff Policy

For each seen repository's selected first-parent chain $C_0, C_1, \dots, C_T$:
- **Pre-cutoff Train (`T_train`):** $[C_0, C_{t_1}]$ — used for base STAIR training, replay pool construction, and BM25/dense corpus indexing for `t <= t_1`.
- **Validation (`T_val`):** $(C_{t_1}, C_{t_2}]$ — **sole** split allowed for hyperparameter tuning, router weights, RRF $(w_p, w_d)$, abstention threshold $\tau_{\text{abstain}}$, and checkpoint promotion gates.
- **Held-Out Test (`T_test`):** $(C_{t_2}, C_T]$ — evaluated **once** under frozen protocol `stratum_eval_v1`. Zero test queries, labels, or post-$t_2$ commits may enter training, replay, calibration, or model selection.
- **Unseen-Repo Test (`T_unseen`):** `cand-04` (`pallets/itsdangerous`) — zero training/replay/tuning examples from this repo; measures zero-shot/dynamic/transfer generalization separately from seen-repo temporal evolution.

### 5.3 Leakage, Contamination & Shortcut Controls

1. **Query-family isolation:** Split grouping by `query_family_id` + automated near-duplicate check (normalized token Jaccard ≥ 0.80 and embedding cosine ≥ 0.90 across train↔test triggers quarantine/exclusion before freezing).
2. **Lexical shortcut control:** Report performance separately on (a) *lexical-overlap* queries (query shares identifier substring with symbol name) and (b) *paraphrased/semantic* queries (identifier tokens masked/avoided).
3. **Pretrained contamination risk:** Candidate open-weight models (Qwen2.5-Coder) were likely pretrained on public GitHub code including `click`, `httpx`, `pluggy`, and `itsdangerous`. We mitigate and disclose this by:
   - Recording exact base model zero-shot baseline (`B5`) **before** fine-tuning to quantify prior memorization.
   - Using newly authored natural-language queries (not verbatim docstrings/README lines) and version-specific commit changes (especially post-cutoff/modified/renamed/deleted deltas) where pretraining alone cannot identify snapshot-active state.
   - Explicitly reporting contamination as a threat to validity in [limitations.md](limitations.md) and the Phase 09 report.

## 6. Pre-Registered Hypotheses, Baselines & Ablations

### 6.1 Primary Hypotheses (Frozen Before Experiments)

| ID | Hypothesis | Primary Comparison | Primary Metric | Pre-Registered Research Decision Rule (Target, Not Measured) |
| --- | --- | --- | --- | --- |
| `H1` | **Acquisition on new/changed symbols:** P1 (`stratum`) outperforms static fine-tuned STAIR (`B6`) on `added`/`modified`/`moved`/`renamed` symbols at post-update test commits. | `P1` vs. `B6` (paired per-query bootstrap, 95% CI) | Macro `Recall@5` on changed subset | Supported if `ΔRecall@5 > +10 pp` **and** 95% paired CI lower bound `> 0`. |
| `H2` | **Retention on unchanged symbols:** P1 (`stratum` with replay consolidation) incurs less retention loss on unchanged held-out queries than naïve sequential adapter updates (`B7`). | `P1` vs. `B7` | `Retention loss (pp)` = `Recall@5_pre - Recall@5_post` | Supported if `RetentionLoss(P1) < RetentionLoss(B7)` with 95% paired CI excluding 0, and target `RetentionLoss(P1) ≤ 2.0 pp`. |
| `H3` | **Version consistency:** Constrained decoding + post-validation yields zero published version violations across all commits and negative/deleted queries. | `P1` published output vs. `P1_no_trie` raw diagnostic | `Published version violation count` & `Raw invalid ID rate` | Engineering gate: `0` published violations across fixture + test suite (mandatory). Research observation: constrained decoding reduces raw invalid rate vs. unconstrained. |
| `H4` | **Update economics:** Incremental dynamic indexing + budgeted consolidation takes substantially less wall-clock update time than full retrain reference (`B8`) on the tractable repo (`cand-03`). | `P1` update time vs. `B8` full retrain time | Wall-clock update seconds & GPU-minutes | Supported if `P1` dynamic-update time `< 0.05×` of `B8`, and one consolidation cycle `< 0.35×` of `B8` on matched hardware. |

*Negative results policy:* If any hypothesis fails or produces an inconclusive CI, Phase 09 **must** report the exact numbers, CI, and trade-off honestly—never adjust thresholds post hoc or drop baselines silently.

### 6.2 Methods & Baselines (Matched Corpus, Granularity, Queries & Labels)

| ID | Method | Key Implementation / Fairness Note |
| --- | --- | --- |
| `B1` | BM25 (symbol granularity) | Tuned `k1, b` on `val` only; same symbol text representation as dynamic memory. |
| `B2` | Dense retrieval (`BAAI/bge-small-en-v1.5`, MIT + FAISS) | Fixed pinned embedding model; cosine similarity over active snapshot vectors only. |
| `B3` | Hybrid BM25 + Dense (RRF) | Same `k0=60`, weights tuned on `val` only. |
| `B4` | DSI-style generative retrieval (no explicit structure) | Same base LM, tokenizer, epochs, and LoRA rank budget as B6, using flat atomic/numeric or unconditioned symbol IDs without AST/path hierarchy. |
| `B5` | Zero-shot structure-conditioned generative retrieval | Same base LM + constrained trie decoding, **no fine-tuning** (measures pretraining prior / contamination floor). |
| `B6` | Fine-tuned STAIR-style retriever (static) | Trained on `T_train` only; **not updated** on subsequent commits. |
| `B7` | Naïve sequential adapter update (no replay) | Same LoRA step budget on new-commit data only, `replay_ratio = 0`. |
| `B8` | Full rebuild / retrain reference | Fresh training from base LM on full `T_train ∪ T_new` on tractable subset (`cand-03` at minimum; larger repos marked infeasible if exceeding budget). |
| `P1` | **STRATUM** | Trained STAIR-style parametric + version-scoped dynamic memory + RRF adaptive routing + constrained decoding + post-validation + replay consolidation. |

### 6.3 Required Ablations of `P1`

1. `A1_no_structure`: Remove path/AST hierarchy conditioning (reverts toward B4 target/prompt format).
2. `A2_no_dynamic`: Remove dynamic memory path (parametric + consolidation only).
3. `A3_fixed_router`: Replace adaptive router with static fixed-weight routing.
4. `A4_no_replay`: Remove replay buffer during consolidation (isolates effect vs. B7).
5. `A5_no_trie_diag`: **Offline diagnostic only** — remove prefix trie to measure raw invalid ID rate (external API always enforces post-validation).

## 7. Frozen Metrics, Statistics & Resource Budgets

### 7.1 Metrics Suite

- **Ranking quality:** `Recall@1/5/10` (macro by query, broken out by `change_type`), `Hit@1/5/10`, `MRR@10`, `nDCG@10` (binary relevance unless graded labels are separately justified).
- **Correctness / Version integrity:** `raw_invalid_identifier_rate`, `published_version_violations` (must be `0`), `stale_retrieval_rate` (separate from invalid IDs: returning a superseded or semantically outdated symbol).
- **Continual learning:** `retention_loss_pp` (unchanged held-out queries pre minus post update), `new_changed_acquisition` (Recall/MRR on added/modified/moved/renamed).
- **Abstention:** coverage, precision/recall on `negative_no_answer` + post-deletion queries, error-at-coverage curve.
- **Economics & Serving:** wall-clock incremental indexing time, adapter training time, full retrain reference time, update artifact bytes, peak VRAM/RAM/disk, cold and warm `p50`/`p95` latency and throughput (QPS).

### 7.2 Seeds, Uncertainty & Reproducibility

- **Fixed seeds:** `[13, 42, 1337]` (minimum 3 runs for stochastic training/consolidation methods where VRAM/time permits; deterministic BM25/FAISS = 1 run with asserted determinism).
- **Statistical testing:** Paired bootstrap resampling (`10,000` iterations, fixed seed `2026`) over query-level metric differences for 95% CIs; Wilcoxon signed-rank or McNemar's test (for binary `Hit@k`) with Holm-Bonferroni correction across primary comparisons.
- **Run manifest:** Every run logs `experiment_id`, `protocol_version`, `git_sha`, `model_id`, `model_revision`, `tokenizer_sha256`, `dataset_manifest_sha256`, `seed`, `hyperparameters`, `hardware_snapshot`, `start/end_utc`, and raw per-query predictions JSONL.

### 7.3 Pre-Registered Engineering Targets & Compute Budgets (Proposed, Not Measured)

| Category | Target / Budget | Notes |
| --- | --- | --- |
| Published version/auth violations | `0` | Hard gate on fixture & security suite. |
| Smoke profile total startup (cached assets) | `<= 120 s` | Measured in Phase 08/10. |
| Retrieval API `p95` latency (warm, CPU BM25) | `<= 150 ms` | Small/medium fixture & candidate repos. |
| Retrieval API `p95` latency (warm, GPU `stratum`, top-k=5) | `<= 2,500 ms` | Initial budget; report actual measured value honestly if missed. |
| Peak GPU VRAM (training QLoRA 1.5B, batch=1–4, seq≤1024) | `<= 13.0 GB` | Leaves headroom inside 16 GB RTX 5070 Ti (`16,303 MiB` observed). |
| Single consolidation job wall-clock budget (`cand-03`) | `<= 30 min` | Stop/flag if exceeded; do not silently downscale dataset. |
| Total benchmark GPU wall-clock budget (Phases 05–09) | `<= 24 GPU-hours` | Single local workstation; if B8 exceeds budget on large repos, report measured subset explicitly. |
| Disk budget for artifacts/caches/repos | `<= 50 GB` | `E:\` has `931.3 GB` free (observed). |

Machine-readable frozen configuration: [experiments/protocols/stratum_eval_v1.yaml](../experiments/protocols/stratum_eval_v1.yaml).
