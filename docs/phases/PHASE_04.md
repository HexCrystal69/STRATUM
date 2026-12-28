# Phase 04 — Dataset Construction and Retrieval Baselines

- **Gate Status:** **`PARTIAL`** *(All engineering, migrations, security fix, real dataset generation, 5 real retrieval baselines B1–B5 on GPU/CPU, PostgreSQL persistence, live Retrieval Workspace, pytest `109/109`, and live Playwright E2E `8/8` are **VERIFIED**. Marked `PARTIAL` strictly because the 20-row [phase04_human_review_packet.md](file:///E:/STRATUM/data/manifests/phase04_human_review_packet.md) remains `pending_human_review` awaiting user sign-off; no agent-generated query is labeled human-authored or human-reviewed.)*
- **Phase 05 Readiness:** Code & GPU runtime (`Qwen2.5-Coder-1.5B-Instruct` BF16 LoRA on RTX 5070 Ti `sm_120`, `torch 2.11.0+cu128`, `use_kernels=False`) are **verified ready**; obtain human sign-off on the 20-row review packet before treating Phase 04 as formally `PASS`.
- **Governing Contract:** `README.md` LF-normalized SHA-256 = `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf` (`MATCH=True`, untouched). Frozen protocol `experiments/protocols/stratum_eval_v1.yaml` SHA-256 = `b49e841b0f08576d0f35adb71eb2aed408db1c509993a0fd50b0ebc742b2256d`.
- **ADR:** [ADR-0009-phase04-dataset-baselines-and-ml-runtime.md](file:///E:/STRATUM/docs/adr/ADR-0009-phase04-dataset-baselines-and-ml-runtime.md).
- **Dataset Card:** [data-card.md](file:///E:/STRATUM/docs/data-card.md).

## 1. Inherited Security Fix (Non-Expiring `http.curloptResolve`)

- Removed the leading `+` prefix from `format_curlopt_resolve` in [policy.py](file:///E:/STRATUM/packages/core/stratum_core/ingestion/policy.py) so libcurl uses a **non-expiring per-process** `HOST:PORT:IP[,IP...]` DNS pin instead of an expiring cache entry (also rejects `+` in hostname).
- Unit test suite: `tests/unit/test_ssrf_pinning.py` (`31 passed`).
- **Live worker proof (`git 2.39.5` container):**
  `NON_EXPIRING_PIN_HTTPS_FETCH_OK: host=github.com has_plus=False sha=0484f3b0ac17c056a1ddcb0edf1cde924146b63f`
- Updated [ADR-0008](file:///E:/STRATUM/docs/adr/ADR-0008-phase03-versioned-indexing-and-lineage.md), [PHASE_03.md](file:///E:/STRATUM/docs/phases/PHASE_03.md), and [threat-model.md](file:///E:/STRATUM/docs/threat-model.md). Kernel/firewall egress defense in depth remains separately documented.

## 2. Dataset Construction & Leakage Audit

- **Manifest:** [phase04_dataset_manifest_v1.json](file:///E:/STRATUM/data/manifests/phase04_dataset_manifest_v1.json) (`manifest_sha256`: `eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6`).
- **Repositories (licensed GitHub, verified first-parent chains; `stratum-fixture-py` excluded):**
  - `pytest-dev/pluggy` (`MIT`, `seen_repo`): `54fb4ddda7` → `83ecca4612` → `0484f3b0ac` *(Phase 02 anchor preserved)*
  - `pallets/click` (`BSD-3-Clause`, `seen_repo`): `6ec99f8926` → `61b69e967e` → `433aba86a6`
  - `encode/httpx` (`BSD-3-Clause`, `seen_repo`): `6212e8fa3b` → `4fb9528c2f` → `e347fb5e93`
  - `pallets/itsdangerous` (`BSD-3-Clause`, `test_unseen_repo` only, `allow_parametric_training: false`): `672971d66a`
- **Size:** `4,230` active symbol-version candidates; `314` queries (`train: 120`, `val: 51`, `test: 110` [104 answerable + 6 no-answer], `test_unseen_repo: 33` [30 answerable + 3 no-answer]).
- **Leakage audit:** `query_family_violations=0`; `dropped_near_duplicates_vs_train=10`; `remaining_cross_split_near_duplicates_ge_080=6` (`3` exact `no_answer_out_of_scope` templates shared between `test↔test_unseen_repo`, `3` `unchanged` docstring-based templates `sim=0.818–0.857` between `val↔test`, **`0` involving `train`**).
- **STAIR/SearchTome status:** Re-checked `arXiv:2609.03874`; anonymous repo link remains expired; community subset `SGK86/searchtome-subset` contains static books, not evolving Git repos. Phase 05 will be labeled a **STAIR-style adaptation**, not an exact SearchTome reproduction.
- **Human review:** [phase04_human_review_packet.md](file:///E:/STRATUM/data/manifests/phase04_human_review_packet.md) contains 20 stratified rows labeled `synthetic_code_verified` and **`pending_human_review`**.

## 3. Isolated ML Runtime & Hardware Validation

- **Isolated venv:** `E:\STRATUM\.venv-ml` (`Python 3.11.18`), leaving base `.venv`, Docker images, and global Python `3.10.0` untouched.
- **Hardware:** `NVIDIA GeForce RTX 5070 Ti` (`16275.8 MiB` VRAM, compute capability `sm_120`, Driver `621.47`), `torch==2.11.0+cu128` (`CUDA: True`), `transformers==5.27.1`, `peft==0.22.0`, `accelerate==1.16.0`, `safetensors==0.8.0`, `faiss-cpu==1.16.1`.
- **Windows / `transformers 5.27.1` finding:** Entering `.train()` triggers automatic `kernels-community/liger-kernels` import which fails on Windows (`ModuleNotFoundError: No module named 'triton'`). Passing `use_kernels=False` + `reset_kernels()` cleanly disables auto-kernelization and runs pure PyTorch native BF16 SDPA.
- **Pinned model manifests (`safetensors` only, `trust_remote_code=False`):**
  - [bge_small_en_v1_5.json](file:///E:/STRATUM/models/manifests/bge_small_en_v1_5.json): `BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` (`MIT`, 384-dim CLS L2-normalized, `faiss.IndexFlatIP`, index time `22.04s`).
  - [b4_dsi_seed42.json](file:///E:/STRATUM/models/manifests/b4_dsi_seed42.json): `Qwen/Qwen2.5-Coder-1.5B-Instruct@2e1fd397ee46e1388853d2af2c993145b0f1098a` (`Apache-2.0`, BF16 LoRA `r=16`, 4 epochs, `240` pairs, `120` opaque `DOC_XXXXX` IDs, losses `[0.7093, 0.5457, 0.4726, 0.3949]`, train time `166.66s`, peak VRAM `3584.8 MiB`, adapter SHA-256 `fbf69fa632b24c5a53100dc2329f43b034f15221107de74701b10cede2405d46`).

## 4. Measured Baseline Results (Seed `42`, `index_sha256`: `f85f9c4dc86d3079...eef28a`)

All 15 runs (`5` modes × `3` splits) are persisted in `experiments/results/phase04_baselines_v1/` (per-query JSONL + independently recomputed summaries) **and** loaded into PostgreSQL (`evaluation_runs` / `metrics`, `TOTAL_IN_DB=15`).

| Mode | Split | R@1 | R@5 | R@10 | MRR@10 | nDCG@10 | Raw Invalid | Pub. Viol. | Cov. | No-Ans R | p50 (ms) | p95 (ms) | Idx / Train (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `bm25` (B1) | `val` (`n=51`) | 0.9804 | 0.9804 | 0.9804 | 0.9804 | 0.9804 | — | 0 | 1.000 | — | 1.20 | 2.43 | 0.24 / 0 |
| `bm25` (B1) | `test` (`n=110`) | 0.8750 | 0.9615 | 0.9904 | 0.9169 | 0.9347 | — | 0 | 1.000 | 0.000 | 1.13 | 2.23 | 0.24 / 0 |
| `bm25` (B1) | `test_unseen_repo` (`n=33`) | 0.9333 | 0.9667 | 1.0000 | 0.9556 | 0.9662 | — | 0 | 1.000 | 0.000 | 0.16 | 0.23 | 0.24 / 0 |
| `dense` (B2) | `val` (`n=51`) | 0.8824 | 1.0000 | 1.0000 | 0.9330 | 0.9501 | — | 0 | 1.000 | — | 15.93 | 20.41 | 22.04 / 0 |
| `dense` (B2) | `test` (`n=110`) | 0.8462 | 1.0000 | 1.0000 | 0.9130 | 0.9352 | — | 0 | 1.000 | 0.000 | 16.82 | 20.49 | 22.04 / 0 |
| `dense` (B2) | `test_unseen_repo` (`n=33`) | 0.9333 | 0.9667 | 1.0000 | 0.9537 | 0.9644 | — | 0 | 1.000 | 0.000 | 14.95 | 17.79 | 22.04 / 0 |
| `hybrid` (B3) | `val` (`n=51`) | 0.9804 | 1.0000 | 1.0000 | 0.9853 | 0.9888 | — | 0 | 1.000 | — | 16.03 | 20.53 | 22.29 / 0 |
| `hybrid` (B3) | `test` (`n=110`) | 0.8750 | 1.0000 | 1.0000 | 0.9346 | 0.9515 | — | 0 | 1.000 | 0.000 | 16.92 | 20.60 | 22.29 / 0 |
| `hybrid` (B3) | `test_unseen_repo` (`n=33`) | 0.9667 | 1.0000 | 1.0000 | 0.9750 | 0.9810 | — | 0 | 1.000 | 0.000 | 15.05 | 17.90 | 22.29 / 0 |
| `dsi` (B4) | `val` (`n=51`) | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | **1.000** | 0 | 0.000 | — | 410.11 | 495.72 | 0 / 166.66 |
| `dsi` (B4) | `test` (`n=110`) | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | **1.000** | 0 | 0.000 | 1.000 | 402.46 | 509.21 | 0 / 166.66 |
| `dsi` (B4) | `test_unseen_repo` (`n=33`) | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | **1.000** | 0 | 0.000 | 1.000 | 407.85 | 428.03 | 0 / 166.66 |
| `zero_shot_structural` (B5) | `val` (`n=51`) | 0.1176 | 0.1176 | 0.1176 | 0.1176 | 0.1176 | **0.373** | 0 | 0.824 | — | 6059.30 | 6973.32 | 0 / 0 |
| `zero_shot_structural` (B5) | `test` (`n=110`) | 0.2596 | 0.2885 | 0.2885 | 0.2716 | 0.2759 | **0.402** | 0 | 0.773 | 0.667 | 3114.81 | 6055.83 | 0 / 0 |
| `zero_shot_structural` (B5) | `test_unseen_repo` (`n=33`) | 0.4333 | 0.7000 | 0.7000 | 0.5583 | 0.5949 | **0.303** | 0 | 0.909 | 0.333 | 3083.43 | 3211.45 | 0 / 0 |

### Key Analytical Takeaways (Honest Reporting)

- **Lexical vs. semantic complementarity (`test`):** `bm25` achieves `R@1=0.9672` on `paraphrased_doc` (`n=61`) vs `dense` `0.8197`; `dense` achieves `R@1=0.8837` on `lexical_structural` (`n=43`) vs `bm25` `0.7442`. Deterministic RRF (`hybrid`, `k0=60`) outperforms both on `MRR@10` (`0.9346`) and `nDCG@10` (`0.9515`).
- **Why static DSI (`B4`) collapses under evolution:** Trained solely on pre-cutoff `train` commits with opaque `DOC_XXXXX` IDs (loss `0.7093 → 0.3949`), 100% of predictions fall outside post-cutoff/unseen snapshot vocabularies (`raw_invalid_identifier_rate=1.0`, `R@1=0.0`). Post-validation rejects every invalid ID (`published_version_violations=0`).
- **Zero-shot context ceiling (`B5`):** When the entire repo fits in the 120-symbol prompt (`itsdangerous`, 87 symbols), `R@5` reaches `0.700`; when truncated (`click`/`httpx` >550 symbols), `R@5` drops to `0.288`, with `30.3%–40.2%` hallucinated raw addresses caught by post-validation.
- **Abstention not yet calibrated:** `val` has `0` no-answer examples, so B1–B3 report `coverage=1.0`, `no_answer_recall=0.0` honestly.
- **Lexical shortcut limitation:** High BM25/Dense recall reflects docstring/name overlap in `synthetic_code_verified` queries; Phase 05+ evaluation must not conflate this with natural developer queries.

## 5. Verification Evidence & Commands

| Check | Result |
| --- | --- |
| Compose upgrade `0003 → 0004` (`STRATUM_API_PORT=8001`, web `3000`) | **PASS** — `alembic current: 0004_phase04_evaluations (head)`, `pluggy` preserved |
| Non-expiring DNS pin live in `git 2.39.5` worker | **PASS** — `has_plus=False sha=0484f3b0ac17c056a1ddcb0edf1cde924146b63f` |
| `scripts/smoke_phase01.sh` regression | **PASS** — `PHASE_01_SMOKE_PASS` |
| `pytest --cov` against isolated `--tmpfs` PG 16 | **PASS** — **`109 passed, 1 warning in 23.31s`**, **`87%` total line cov**, `0` failed/skipped |
| `mypy` (`packages/core`, `apps/api`, `apps/worker`) | **PASS** — `Success: no issues found in 65 source files` |
| `ruff check .` | **PASS** for all Phase 04 files (only pre-existing frozen `0003` migration `SIM113`) |
| `apps/web` `lint`, `typecheck`, `vitest`, `build` | **PASS** — `3/3` component tests, production build clean |
| PostgreSQL evaluation runs loaded | **PASS** — `15` runs (`bm25`, `dense`, `hybrid`, `dsi`, `zero_shot_structural` × `3` splits) |
| Live Playwright E2E (`desktop-chrome` + `mobile-chrome`) | **PASS** — **`8 passed (8.7s)`** (`phase01`, `phase02`, `phase03` pluggy, `phase04` Retrieval Workspace live BM25 + `hash_verified=true` + `503 MODE_RUNTIME_UNAVAILABLE` + `400 UNSUPPORTED_MODE`) |
| Sanitized report | [phase04_verification_report.txt](file:///E:/STRATUM/artifacts/phase04_verification_report.txt) |

## 6. Remaining Items Before Formal `PASS`

1. User review/sign-off of the 20 stratified rows in [phase04_human_review_packet.md](file:///E:/STRATUM/data/manifests/phase04_human_review_packet.md).
2. Hosted GitHub Actions CI remains `NOT RUN` (no remote configured; local checks passed).
3. Phase 05 (trained STAIR-style retrieval, prefix trie, constrained beam top-k decoding, CPU demo checkpoint) has **not** started.

---

# Phase 04A Addendum — Dataset Validity, Baseline Reliability & Closure Audit (`2026-12-26`)

- **Updated Gate Status:** **`PARTIAL`** *(All technical, scientific, multi-seed, B4 diagnosis, live ML sidecar, Docker, PG `112/112`, and Playwright `8/8` items are **VERIFIED**. Phase 04 stays `PARTIAL` strictly pending actual human sign-off on the 24-row consolidated [phase04_human_review_packet_v2.md](file:///E:/STRATUM/data/manifests/phase04_human_review_packet_v2.md) and [phase04_human_review_response_template.json](file:///E:/STRATUM/data/manifests/phase04_human_review_response_template.json). Phase 05 has **not** started.)*
- **Phase 05 Readiness:** **`NO` (awaiting human review sign-off)** *(Technical/GPU/runtime readiness is YES; governance gate requires actual user sign-off on the review packet before closing Phase 04.)*

## A1. Untouched v1 Preservation Verification
- `README.md` LF-normalized SHA-256: `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf` (`MATCH=True`).
- v1 manifest (`eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6`), v1 LF corpus (`3351290f...69032`), v1 LF queries (`5b380953...ff10b`), v1 index (`f85f9c4d...eef28a`, `15` runs), `b4_dsi_seed42` adapter (`fbf69fa6...05d46`), and **all `15` original PostgreSQL `evaluation_runs` rows** remain completely untouched (`V1_PRESERVED=15`).
  - *Line-ending note:* v1 JSONL files on Windows were written with CRLF (`raw != LF`); v2 writes canonical LF (`newline="\n"`) so raw bytes SHA-256 == LF SHA-256 on all OSes.

## A2. Exact Adjudication of the 6 v1 Cross-Split Near-Duplicate Pairs
1. **`val↔test` (`jaccard=0.8571`):** `httpx/_decoders.py::ByteChunker` vs `TextChunker` — distinct sibling classes, different lineages (benign template phrasing).
2. **`val↔test` (`jaccard=0.8182`):** `src/click/core.py::Context.get_parameter_source` vs `set_parameter_source` — distinct getter/setter methods (benign phrasing).
3. **`val↔test` (`jaccard=0.8182`):** `src/pluggy/_manager.py::PluginManager.unblock` vs `_hookexec` — unrelated methods sharing boilerplate `"Which Python method handles ... behavior in the manager component?"`.
4. **3× `test↔test_unseen_repo` (`jaccard=1.0000`):** Exact duplicated `no_answer_out_of_scope` templates (`neg-blockchain`, `neg-cuda`, `neg-quantum`) — **genuine population-independence flaw**, resolved in v2 with completely disjoint no-answer queries across `val`, `test`, and `test_unseen_repo`.

## A3. Frozen Protocol Addendum & Versioned v2 Dataset (`stratum_py_real_v2`)
- **Addendum:** [stratum_eval_v1_addendum_p04a.yaml](file:///E:/STRATUM/experiments/protocols/stratum_eval_v1_addendum_p04a.yaml) (`evaluation_label: repeated_public_repo_diagnostic_v2` — honestly labeled because the 4 public repos were already inspected in v1).
- **Manifest:** [phase04_dataset_manifest_v2.json](file:///E:/STRATUM/data/manifests/phase04_dataset_manifest_v2.json) (`manifest_sha256`: `2f9c9a23bae0c38d3ca2024990f4ed287327bc708cc6bc33679c28219aea5e3b`).
  - `corpus_jsonl_sha256` (raw==LF): `3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032` (`4,230` candidates — identical universe to v1!).
  - `queries_jsonl_sha256` (raw==LF): `c35ea7fb843f3dea038d6cd77debfebcadd54167ceabd54415230b5ea2dfff5d` (`383` queries: `train=135`, `val=82 [72 ans + 10 neg]`, `test=130 [120 ans + 10 neg]`, `test_unseen_repo=36 [30 ans + 6 neg]`).
  - **Leakage audit:** `query_family_violations = 0`, `dropped_cross_split_near_duplicates_ge_080 = 3`, **`remaining_cross_split_near_duplicates_ge_080 = 0`**.
  - **Honest defect flagged for human review:** Regex symbol-name masking in `low_overlap_hard` produced over-masked text on Row 1 (`"Locate the implementation described as: A this unit this unit in a :class:`this unit`"`). Left visible in the packet rather than silently altered so real human review captures it.

## A4. B4 DSI Scientific Root-Cause Diagnosis & 3-Seed Results (`[13, 42, 1337]`)
- **v1 Train-Anchor Diagnostic (`b4_v1_train_anchor_diagnostic.json`):**
  - `tokenization_roundtrip_ok = 120/120`, `valid_known_opaque_id_count = 118/120` (`0` malformed, `0` empty), **`exact_gold_id_accuracy = 49/120 (40.83%)`** on `train`.
  - Proves **no tokenization, adapter reload, prompt, or parser bug**. v1 held-out `0.000` recall / `1.000` raw invalid rate occurred **by construction**: opaque IDs were assigned strictly to commit-specific `train`-query symbol IDs (`0` `same_lineage_as_gold` on `val`/`test`).
- **v2 3-Seed Stochastic Matrix (`batch_size=4`, `use_kernels=False`, RTX 5070 Ti `sm_120`, `viol = 0` across all runs):**
  - **`dsi_strict_v1_compat` (`135` opaque IDs, [b4_v2_dsi_strict_v1_compat.json](file:///E:/STRATUM/models/manifests/b4_v2_dsi_strict_v1_compat.json)):**
    - `train_anchor` exact acc: `13.3% / 11.1% / 41.5%` (seeds `13 / 42 / 1337`).
    - `val`: `R@1 = 0.0000 ± 0.0000`, `raw_inv = 1.0000`.
    - `test`: `R@1 = 0.0000 ± 0.0000`, `raw_inv = 0.9974`.
    - `test_unseen_repo`: `R@1 = 0.0000 ± 0.0000`, `raw_inv = 1.0000`.
  - **`dsi_lineage_indexed` (`1,374` pre-cutoff train-commit symbols, zero `val`/`test` queries, stable lineage → exact target-snapshot resolution, [b4_v2_dsi_lineage_indexed.json](file:///E:/STRATUM/models/manifests/b4_v2_dsi_lineage_indexed.json)):**
    - `train_anchor` exact acc: `15.6% / 9.6% / 6.7%` (seeds `13 / 42 / 1337`); train time `122.8–130.6s/seed`, peak VRAM `4.7–7.7 GB`.
    - `val`: **`R@1 = 0.0324 ± 0.0080`**, **`raw_inv = 0.1748`** (`seen_lineage_new_query R@1 = 0.035–0.053`, `post_cutoff_new_symbol R@1 = 0.000`).
    - `test`: **`R@1 = 0.0361 ± 0.0210`**, **`raw_inv = 0.1462`** (`seen_lineage_new_query R@1 = 0.020–0.069`, `post_cutoff_new_symbol R@1 = 0.000`).
    - `test_unseen_repo`: `R@1 = 0.0000 ± 0.0000`, `raw_inv = 1.0000`.

## A5. B5 Context-Cap Exposure Audit (`max_ctx_symbols = 120`, label-free selection)
- **v1 `test`:** `encode/httpx` had `0/35` targets in first 120 alphabetical symbols, `pallets/click` `2/34 (5.9%)`, `pytest-dev/pluggy` `34/35 (97.1%)`, `itsdangerous` `30/30 (100%)`. **`test R@5` was `30/36 (83.3%)` in-cap vs `0/68 (0.0%)` out-of-cap.**
- **v2 (balanced hash sampling):** `val` `in_top120 = 21` (`R@5 = 0.333`) vs `out_top120 = 51` (`R@5 = 0.000`); `test` `in_top120 = 41` (`R@5 = 0.537`) vs `out_top120 = 79` (`R@5 = 0.000`); `test_unseen_repo` `30/30` (`R@5 = 0.467`).

## A6. v2 Calibrated Non-Parametric Results (`val`-only threshold; `index_sha256`: `decfbfbf...20af0`)
- **`bm25` (B1, `thr=17.197` fitted on `val`):** `test` `R@1=0.867 / R@5=0.942`, `no_answer_recall`: `0.0 → 1.0` (`P=0.588, cov=0.869`); `test_unseen_repo`: `R@1=0.867 / R@5=0.967`, `no_answer_recall=1.0, P=0.857`.
- **`dense` (B2, `thr=0.666` fitted on `val`):** `test` `R@1=0.675 / R@5=0.908`, `no_answer_recall`: `0.0 → 0.900` (`P=0.818, cov=0.915`); `test_unseen_repo`: `no_answer_recall=1.0, P=0.857`. `low_overlap_hard R@1 = 0.296` on `test`.
- **`hybrid` (B3 RRF `k0=60`, `thr=0.031281` fitted on `val`):** `test` `R@1=0.825 / R@5=0.950`, `no_answer_recall=0.800, P=0.615, cov=0.900`; `test_unseen_repo`: **`R@1=0.900 / R@5=1.000, no_answer_recall=1.000, P=1.000`**.
- **PostgreSQL persistence:** `LOADED_V2=39 V1_PRESERVED=15 V2_IN_DB=39 TOTAL_IN_DB=54`.
- **Note on determinism proof:** The v2 runner computed `determinism_proof` in memory during the initial pass before hitting the transient CUDA WDDM error in B4 `batch_size=16`, so the merged `--skip-non-llm --skip-b5` `index_summary.json` has `{}` for top-level `determinism_proof`; individual `bm25_*`/`dense_*`/`hybrid_*` summary files retain their per-run `config.deterministic_proof` values.

## A7. Bounded Optional Local ML Serving Sidecar & Final Verification
- Added [serve_ml_sidecar.py](file:///E:/STRATUM/scripts/serve_ml_sidecar.py) (`.venv-ml`, loopback `127.0.0.1`, constant-time Bearer token, pinned `safetensors` checksum check, generation-scoped FAISS cache, zero caller-supplied paths/URLs/SQL/code) + SSRF-guarded optional hook in [retrieval.py](file:///E:/STRATUM/apps/api/stratum_api/routes/retrieval.py).
- **Live end-to-end proof ([phase04a_live_sidecar_verification.json](file:///E:/STRATUM/artifacts/phase04a_live_sidecar_verification.json)):**
  - Unauthenticated `/health` → `401`; wrong token `/retrieve` → `401`.
  - `dense` (`1272.7ms` cold, CUDA) → `PluginManager.register` (`5/5` valid, `0` rejected).
  - `hybrid` (`19.3ms` warm, CUDA) → `PluginManager.register` (`5/5` valid, `0` rejected).
  - `dsi` (`6907.5ms` cold, `dsi_lineage_indexed_seed42`, CUDA) → emitted `DOC_00659` → resolved to valid `PluginManager.get_canonical_name` (`1/1` valid, `0` rejected).
  - `zero_shot_structural` (`4985.9ms`, base Qwen via `disable_adapter()`, CUDA) → emitted 5 lines, validator rejected `4` `NOT_IN_SNAPSHOT`, returned `PluginManager.register` (`1/1` valid).
  - *Scope note:* Verified via lightweight `.venv` API functions calling the live `.venv-ml` HTTP sidecar; default Docker Compose stack stays lightweight (`bm25` live + `503 MODE_RUNTIME_UNAVAILABLE` for B2–B5). A dedicated Playwright spec with the sidecar attached to Compose was not run.
- **Final checks:** `mypy` `0` errors (`65` files), `ruff` `0` errors on all Phase 04A production/sidecar/policy files, isolated PG `pytest` **`112 passed, 1 warning in 25.73s` (`87%` cov)**, Docker `api`/`migrate` rebuilt (`PHASE_01_SMOKE_PASS`), Playwright E2E **`8 passed (8.4s)`** (`desktop-chrome` + `mobile-chrome`).

---

# Phase 04B Addendum — Full-Stack ML-Profile Browser E2E & Review Handoff (`2026-12-26`)

- **Gate Status:** **`PARTIAL`** *(All technical, security, regression, and **full-stack live ML-profile browser E2E** items are **VERIFIED**. Remains `PARTIAL` strictly pending user decisions on the 24-row human review packet.)*
- **Phase 05 Readiness:** **`NO`** *(pending actual human review decisions and any review-driven remediation).*

## B1. Previous Sidecar Exit-1 Root Cause & Transport Proof
- Initial direct test run failed (`exit 1`) because it invoked `test_live_ml_sidecar.py` with `.venv-ml` (missing `fastapi`). Running the API driver with `.venv` while spawning `serve_ml_sidecar.py` under `.venv-ml` succeeded (`exit 0`, `24s`).
- Verified Docker Desktop on Windows forwards `http://host.docker.internal:8090` cleanly to a strict `127.0.0.1:8090`-only loopback host listener (`RC=0 OUT=PING_OK`), requiring zero `0.0.0.0` binding or firewall changes.

## B2. Full-Stack Live ML-Profile Browser E2E (`tests/e2e/phase04_ml_profile.spec.ts`)
- Chain verified end-to-end: **Authenticated React browser → nginx (`:3000`) → Docker FastAPI (`127.0.0.1:8001->8000`) → loopback GPU ML sidecar (`127.0.0.1:8090`, ephemeral CSPRNG Bearer token)**.
- Updated [SearchPage.tsx](file:///E:/STRATUM/apps/web/src/features/search/SearchPage.tsx) to render dynamic mode readiness labels from `/api/v1/retrieval/modes` and display `model_id@revision` + `raw_invalid=` honestly in the results header.
- **ML-profile Playwright E2E:** **`2 passed (14.6s)`** (`desktop-chrome`: `10.2s`, `mobile-chrome`: `14.1s`, `0` failed, `0` skipped) verifying live `B2 dense` (`BAAI/bge-small-en-v1.5@5c38ec7c40`, `hash_verified=true`), `B3 hybrid` (`rrf_k0_60`), `B4 dsi` (`Qwen/Qwen2.5-Coder-1.5B-Instruct@2e1fd397ee`, `dsi_lineage_indexed_seed42`), `B5 zero_shot_structural` (`max_ctx_symbols=120`), and honest `B6` `UNSUPPORTED_MODE`.
- **Invalid sidecar token fail-closed check inside Docker API:** Verified `bm25=ready` and `dense/hybrid/dsi/zero_shot_structural=offline_ml_runtime` (`INVALID_SIDECAR_TOKEN_FAIL_CLOSED_OK`).
- **Default non-ML stack restored & verified:** **`8 passed (7.4s)`** (`desktop-chrome` + `mobile-chrome`), `postgres`/`api`/`web`/`worker` healthy, `migrate` exited `0`, host port `8000` untouched.

## B3. Preservation, Determinism Audit & Unit Tests
- Before/after verified: `README.md` LF hash (`b1702f3c...f4cbf`), `v1` manifest (`eff7ba0d...60b6`, `15` runs), `v2` manifest (`2f9c9a23...5e3b`, `39` runs), all 7 LoRA `adapter_model.safetensors` checkpoints, and PostgreSQL **`DB_TOTAL=54` (`V1=15`, `V2=39`)**.
- Non-destructive determinism addendum written to [determinism_proof_audit.json](file:///E:/STRATUM/experiments/results/phase04_baselines_v2/determinism_proof_audit.json) referencing genuine per-run `identical_repeat: true` proofs inside `bm25`/`dense`/`hybrid` `*_uncal_val_v2.summary.json`.
- `tests/unit/test_sidecar_policy.py` (hermetic `URLError`/`401`/SSRF/LF/cache-key): **`5 passed in 0.84s`**. Frontend ESLint + Vitest: **`3 passed`**.
- Sanitized report: [phase04b_verification_report.txt](file:///E:/STRATUM/artifacts/phase04b_verification_report.txt).

## B4. Human Review Handoff (`pending_human_review`)
- **Markdown packet (24 rows):** [phase04_human_review_packet_v2.md](file:///E:/STRATUM/data/manifests/phase04_human_review_packet_v2.md) (`SHA-256: c5773facdb77bb1ca2bb66a1df2a226626b39b9d8c4222fa20e0c0f0bd05c164`).
- **JSON response template:** [phase04_human_review_response_template.json](file:///E:/STRATUM/data/manifests/phase04_human_review_response_template.json) (`SHA-256: 6b6392ef66ede1047049c5183111391f98f8c4b60cad2c98f4f0c338cfa0eb67`).
- **Row 1 quality concern flagged (not mutated):** `q2_bef831caa69f31f6` (`low_overlap_hard`) contains over-masked regex phrasing (`"A this unit this unit in a :class:`this unit`"`). Original preserved for human `ACCEPT / REJECT / NEEDS CLARIFICATION`.

---

# Phase 04C Addendum — Reviewed Dataset Repair & `stratum_py_real_v3` Closure (`2026-12-26`)

- **Gate Status:** **`PARTIAL`** *(All machine-verifiable `v2` defects repaired in `stratum_py_real_v3`, all 39 `v3` B1–B5 evaluations freshly run incl. 3-seed B4 retraining, top-level determinism proofs verified, and 20-row delta packet prepared. Remains `PARTIAL` pending user review sign-off on the delta packet and starting Docker Desktop to load the 39 `v3` runs into PostgreSQL.)*
- **Phase 05 Readiness:** **`NO`**.
- **Companion note:** `phase04_review_recommendations.json` was **not** present in `data/manifests/` or anywhere under `E:\STRATUM`; repairs were executed directly from the authoritative `v2` corpus/queries/packet evidence and Prompt 04C §1 findings (nothing fabricated).

## C1. Full Audit of All 383 `v2` Queries
- `83 / 383` destructive `"this unit"` masks (`100%` of `low_overlap_hard`).
- `263 / 263` `"paraphrased_doc"` rows were exact wrapped docstring extracts.
- `99` cross-split wrapper-stripped duplicates (`exact` or `Jaccard ≥ 0.70`), including **Rows 2/5** (`_safe`) and **Rows 12/14** (`_same_origin`).
- `85` cross-split same-`(repo, lineage_id, body_hash)` collisions (`train↔test: 42`, `val↔test: 25`, `train↔val: 18`).

## C2. `stratum_py_real_v3` Repairs & Checksums (`repeated_public_repo_diagnostic_v3`)
- Protocol addendum: [stratum_eval_v1_addendum_p04c.yaml](file:///E:/STRATUM/experiments/protocols/stratum_eval_v1_addendum_p04c.yaml)
- Manifest: [phase04_dataset_manifest_v3.json](file:///E:/STRATUM/data/manifests/phase04_dataset_manifest_v3.json) (`ae43e07ce815e62143085439ed6960ca094e7687ac979722539bc06af69dc666`)
- `corpus.jsonl` (raw==LF, identical to `v1`/`v2`): `3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032` (`4,230` candidates)
- `queries.jsonl` (raw==LF): `9dd2b99e91c9076985278d97dfb9c4ab1afcc5c1a258e88f5ca80601db09460a` (`373` queries: `train=135`, `val=81 [71+10]`, `test=121 [111+10]`, `test_unseen_repo=36 [30+6]`)
- Lexical classes (honestly labeled): `copied_docstring_wrapped=293`, `lexical_structural=54`, `out_of_scope=16`, `absent_in_snapshot=10`.
- Checks: `0` `"this unit"` masks | `0` `query_family_id` violations | `0` wrapper-stripped cross-split duplicates (`≥ 0.70`, `4` dropped) | `0` raw duplicates (`≥ 0.80`).
- Diff & reproducible no-answer proofs: [phase04_v2_to_v3_diff.json](file:///E:/STRATUM/data/manifests/phase04_v2_to_v3_diff.json), [phase04_no_answer_evidence_v3.json](file:///E:/STRATUM/data/manifests/phase04_no_answer_evidence_v3.json).

## C3. `v3` Baseline Evaluations (`index_summary.json`: `d9062866...97b24`, `39` runs)
- **Top-level determinism proof:** `bm25=true`, `dense=true`, `hybrid=true`.
- **`bm25` `val`-cal (`thr=18.701`):** `test` `R@1=0.937 / R@5=0.973 / neg_R=1.000 / neg_P=0.769`; `unseen` `R@1=0.900 / neg_R=1.000 / neg_P=0.857`.
- **`dense` `val`-cal (`thr=0.719`):** `test` `R@1=0.811 / R@5=0.982 / neg_R=1.000 / neg_P=1.000`; `unseen` `R@1=0.867 / neg_R=1.000 / neg_P=0.857`.
- **`hybrid` `val`-cal (`thr=0.032266`):** `test` `R@1=0.901 / R@5=0.955 / neg_R=0.900 / neg_P=0.643`; `unseen` `R@1=0.933 / R@5=1.000 / neg_R=1.000 / neg_P=1.000`.
- **`zero_shot_structural` (`cap=120`):** `val` `R@5=0.500` in-cap (`34`) vs `0.000` out (`37`); `test` `R@5=0.514` in-cap (`35`) vs `0.000` out (`76`); `unseen` `R@5=0.433` (`30/30`).
- **`dsi_strict_v1_compat` (3 seeds `[13, 42, 1337]`, freshly retrained):** `train_anchor` `24.4% / 54.1% / 41.5%`; `val`/`test`/`unseen` `R@1 = 0.0000 ± 0.0000`, `viol = 0`.
- **`dsi_lineage_indexed` (3 seeds `[13, 42, 1337]`, freshly retrained):** `train_anchor` `11.9% / 7.4% / 15.6%`; `val` `R@1 = 0.0188 ± 0.0215` (`raw_inv=0.0864`), `test` `R@1 = 0.0060 ± 0.0052` (`raw_inv=0.1736`), `unseen` `R@1 = 0.0000 ± 0.0000` (`raw_inv=1.0000`), `viol = 0`.
- **PostgreSQL persistence (verified `2026-12-26`):** Run 1: `LOADED_V3=39 V1=15 V2=39 V3=39 TOTAL_IN_DB=93` (`exit 0`); Run 2 (idempotency): `LOADED_V3=0 V1=15 V2=39 V3=39 TOTAL_IN_DB=93` (`exit 0`). All `54` existing `v1`+`v2` records preserved intact.

## C4. Consolidated Delta Review Handoff (`pending_human_review`)
- **Delta packet (20 rows):** [phase04_human_review_delta_v3.md](file:///E:/STRATUM/data/manifests/phase04_human_review_delta_v3.md) (`SHA-256: 758bffed49cb5c1e07a6e3277391ce80df2239723af20c0432cb95f84962515c`)
- **JSON template:** [phase04_human_review_delta_template_v3.json](file:///E:/STRATUM/data/manifests/phase04_human_review_delta_template_v3.json) (`SHA-256: bd7a190ddefab5443f56aebca052a75f6196839518bb073c7f98919e1a05c585`)
- **Report:** [phase04c_verification_report.txt](file:///E:/STRATUM/artifacts/phase04c_verification_report.txt)

---

# Phase 04 Closure Addendum — Signed `v3` Human Review & `PASS` Gate (`2026-12-26`)

- **Final Phase 04 Gate Status:** **`PASS`** *(Diagnostic benchmark gate closed by explicit human review of Prayas Kar on `26 December 2026`; staged semantic & version-absence benchmark plan approved for Phase 09.)*
- **Signed review record (originals untouched):** [phase04_human_review_delta_signed_v3.json](file:///E:/STRATUM/data/manifests/phase04_human_review_delta_signed_v3.json)
  - **Accepted (`19/20`):** Rows `1–3`, `5–16` (`Row 10` alternates verified: `_PDataSerializer.loads` is an empty stub, `_CompactJSON.loads` is JSON helper, `TimedSerializer.loads` is distinct `max_age` subclass; `Serializer.loads` matches docstring verbatim), and Rows `17–20` (**strictly as out-of-domain no-answer examples, NOT historical deletion**).
  - **Rejected (`1/20`):** **Row 4** (`q3_8a91ebd1b87f70ab` — ambiguous `@overload` typing stub `src/click/termui.py::prompt#overload-2`).
- **Non-destructive Row 4-excluded `val` recomputation:** [row4_excluded_val_recomputed.json](file:///E:/STRATUM/experiments/results/phase04_baselines_v3/row4_excluded_val_recomputed.json) *(original `v3` files and `93` DB rows completely untouched).*
- **Approved staged benchmark plan:** `stratum_py_real_v3` remains the common engineering diagnostic benchmark for Phase 05; a separate, independently reviewed hard semantic & version-specific absence benchmark will be frozen prior to final Phase 09 scientific claims.
