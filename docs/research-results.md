# STRATUM Research Results — Final Frozen Evaluation (`stratum_py_real_final_v2`)

- **Benchmark:** `stratum_py_real_final_v2` (`131` queries: `val=26`, `test=81`, `test_unseen_repo=24`; `101` total families, `81` held-out families, **`80` independent cross-repo semantic clusters**; `4,230` candidate versions across `pallets/click`, `encode/httpx`, `pytest-dev/pluggy`, `pallets/itsdangerous`).
- **Human Review:** `27/27` sampled active rows explicitly accepted by **Prayas Kar** on `2026-12-27 (IST)` ([phase09_human_review_signed_v2.json](../data/manifests/phase09_human_review_signed_v2.json), packet raw SHA-256 `f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c`). `v1` Row 4 (`Option._check_name_is_normalized`, `f9_a969ffbd0d569d`) excluded as a whole temporal pair due to prior `v1`/`v3` overlap.
- **Historical Diagnostics Preserved:** `v1`–`v3` (`120` prior PostgreSQL `evaluation_runs`, `8` checkpoints) remain untouched and strictly labeled diagnostic. On docstring-wrapped `v3`, BM25 reached `93.7%` R@1; on this fresh hard-semantic benchmark, BM25 drops **`-50.8 pp`** to `42.86%` R@1.
- **Statistical Protocol:** Cluster-paired bootstrap (`seed=2026`, `10,000` iterations, `95%` CI, clustering by `semantic_cluster_id`), exact McNemar binary test, Holm-Bonferroni correction across `10` paired comparisons. All metrics independently recomputed from raw per-query JSONL by [analyze_phase09_results.py](../scripts/analyze_phase09_results.py) → [phase09_analysis_report.json](../experiments/results/phase09_final_v2/phase09_analysis_report.json).

---

## 1. Main Results — Seen-Repo Hard Semantic & Temporal Test (`n=81`; `63` answerable, `18` no-answer)

Stochastic arms report `mean ± std` over seeds `[13, 42, 1337]`; deterministic arms (`B1`, `B2`, `B3`, `B5`) ran once (`det`). `Inv` = per-query **top-1** raw invalid identifier rate (not diluted by beam width `5`). `Disj R@5` = strictly **`prior_train_symbol_disjoint`** subset (`n=62` test queries).

| Method | Type | R@1 | R@5 | MRR@10 | No-Ans R | Top-1 Raw Inv | Pub Viol | Disj R@5 | p50 / p95 ms |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `B1_bm25` | `det` | `0.4286` | `0.5873` | `0.4847` | `0.4444` | `0.000` | `0` | `0.6136` | `0.9 / 1.3` |
| `B2_dense` (`bge-small-en-v1.5`) | `det` | **`0.5079`** | **`0.6984`** | `0.5901` | `0.2778` | `0.000` | `0` | **`0.6591`** | `7.2 / 8.7` |
| `B3_hybrid` (RRF `k0=60`) | `det` | **`0.5079`** | **`0.6984`** | **`0.5926`** | `0.1667` | `0.000` | `0` | **`0.6591`** | `8.5 / 10.7` |
| `B4_dsi_strict` (opaque `sv_id`) | `3sd` | `0.0000 ± 0.0000` | `0.0000` | `0.0000` | `0.7963` | `0.786` | `0` | `0.0000` | `411.0 / 452.2` |
| `B4_dsi_lineage` (opaque `lin_id`) | `3sd` | `0.0106 ± 0.0183` | `0.0106` | `0.0106` | `0.2963` | `0.189` | `0` | `0.0152` | `409.3 / 470.0` |
| `B5_zero_shot` (`Qwen2.5-1.5B` trie) | `det` | `0.0476` | `0.0794` | `0.0595` | `0.1111` | `0.000` | `0` | `0.1136` | `577.5 / 687.5` |
| `B6_trained_stair` (static `s0`) | `3sd` | `0.2804 ± 0.0183` | `0.3810 ± 0.0159` | `0.3143` | `0.4074` | `0.000` | `0` | `0.3409` | `757.3 / 913.7` |
| `B6_raw_beam5_diag` (unconstrained) | `3sd` | `0.1429 ± 0.0159` | `0.1481 ± 0.0183` | `0.1455` | `0.9074` | `0.881` | `0` | `0.0909` | `687.8 / 1114.4` |
| `B7_naive_no_replay` | `3sd` | `0.2963 ± 0.0242` | `0.4021 ± 0.0183` | `0.3359` | `0.3333` | `0.000` | `0` | `0.3636` | `744.2 / 909.3` |
| `B7_naive_matched` | `3sd` | `0.2804 ± 0.0092` | `0.4021 ± 0.0242` | `0.3270` | `0.3148` | `0.000` | `0` | `0.3864` | `699.4 / 818.3` |
| **`P1_full_adaptive` (STRATUM)** | `3sd` | **`0.4444 ± 0.0275`** | `0.5714 ± 0.0000` | `0.4941` | `0.2593` | `0.000` | **`0`** | `0.5833` | `699.4 / 875.1` |
| `A1_no_structure` (bare leaf) | `3sd` | `0.1746 ± 0.0159` | `0.2857 ± 0.0794` | `0.2198` | `0.3333` | `0.000` | `0` | `0.3106` | `322.4 / 397.8` |
| `A2_no_dynamic` (param-only) | `3sd` | `0.2646 ± 0.0330` | `0.3810 ± 0.0275` | `0.3084` | `0.3519` | `0.000` | `0` | `0.3485` | `697.8 / 874.3` |
| `A3_fixed_router` (equal RRF) | `3sd` | `0.4180 ± 0.0330` | `0.6296 ± 0.0330` | `0.4990` | `0.0000` | `0.000` | `0` | `0.5985` | `699.5 / 875.2` |
| `A4_no_replay` (`B7m` + dyn + router) | `3sd` | `0.4392 ± 0.0242` | `0.5714 ± 0.0159` | `0.4903` | `0.3148` | `0.000` | `0` | `0.5985` | `700.3 / 818.4` |
| `A5_no_trie_diag` (raw beam-5) | `3sd` | `0.1534 ± 0.0092` | `0.1640 ± 0.0183` | `0.1587` | `0.9259` | **`0.864`** | `0` | `0.1136` | `634.4 / 853.1` |

> **Honest headline:** `P1_full_adaptive` beats static `B6_trained_stair` (`+16.4 pp` R@1, **`+19.05 pp` R@5**, Holm `p=0.042`), beats `B1_bm25` on R@1 (`0.4444` vs `0.4286`) and MRR (`0.4941` vs `0.4847`), and eliminates `86.4%` raw top-1 hallucinations — while bi-encoder `B2_dense` and `B3_hybrid` remain stronger on pure hard-semantic ranking (`0.5079` R@1 / `0.6984` R@5, `p=0.085` / `0.058`, not significant after Holm correction).

---

## 2. Pre-Registered Hypotheses (`H1–H4`, Exact Unchanged Frozen Thresholds)

| Hypothesis | Comparison & Rule | Measured Result | Verdict |
| --- | --- | --- | :---: |
| **`H1_acquisition`** | `P1` vs `B6`, changed `test` (`n=27`), R@5 `Δ > +10 pp` AND `CI95_low > 0` | **`+50.62 pp`**, `95% CI [+30.86, +70.37]`, McNemar `16v2` (`p=0.001312`), Holm `p<0.0001` | **`SUPPORTED`** |
| **`H2_retention`** | `P1` vs `B7_naive_no_replay`, paired `unchanged` `s0→s2` (`n=12`), `loss_P1 < loss_B7`, `CI95` excl. `0`, `loss_P1 ≤ 2.0 pp` | `P1` loss **`+25.00 pp`** vs `B7` `+2.78 pp` (`Δ = +22.22 pp`, `CI95 [+2.78, +44.44]`, Holm `p=0.2448`) | **`NOT SUPPORTED`** |
| **`H3_version_consistency`** | `P1` published vs `A5` raw unconstrained: `published_version_violations == 0` | `P1` viol = **`0`**, `A5` raw top-1 invalid = **`86.4%`** (`R@1=0.1534`) | **`SUPPORTED`** |
| **`H4_update_economics`** | `P1` vs `B8` (`cand-03` `pluggy`, `39.611 s` mean): `dyn < 0.05×B8` AND `consol < 0.35×B8` | `dyn = 0.002324 s` (**`0.0059%`** of `B8`, PASS `850×` margin); `consol = 21.932 s` (**`55.37%`** of `B8`, FAIL `<35%`)* | **`NOT SUPPORTED`** |

*\*Scope caveat noted honestly without altering `H4`: `P1` consolidation time (`21.932 s` mean across seeds) updated **all 3 seen repos** (`click+httpx+pluggy` `s0→s1`, `195` deltas + `120` replay = `315` pairs), whereas `B8` (`39.611 s` mean: `51.17 / 34.88 / 32.78 s`, `5.06 GB` VRAM) retrained `cand-03` `pluggy` alone.*

---

## 3. Key Diagnostic Findings & Ablations (All `10` Holm-Bonferroni Comparisons)

1. **Structure conditioning (`P1` vs `A1_no_structure`):** **`+28.57 pp` R@5** (`CI95 [+15.92, +41.79]`, McNemar `27v5`, Holm **`p=0.0018`**) on seen multi-file repos. **Nuance on unseen `pallets/itsdangerous` (`n=24`):** `A1_no_structure` reached `R@1=0.6481` (vs `P1=0.4815`, `B6=0.4074`) because predicting unique short bare names avoids synthesizing unseen `src/itsdangerous/...::` module prefixes when the target repo is small.
2. **Dynamic memory (`P1` vs `A2_no_dynamic`):** **`+19.05 pp` R@5** (`CI95 [+5.97, +33.33]`, Holm **`p=0.0256`**). Per-category `test` R@5: `added` `0.250→0.625`, `modified` `0.300→0.700`, `extracted_helper` `0.000→1.000`, `moved_or_renamed` `0.000→0.714`.
3. **Why `H2` failed (exact root cause diagnosed):** Parametric-only `A2_no_dynamic` lost only **`+2.78 pp`** on `s0→s2` unchanged pairs (`0.417→0.417`). Adding dynamic memory (`188` changed symbols in `click` `s2`) caused the `val`-calibrated router to fire `dynamic_only` on non-delta unchanged queries and deleted API names, dropping `P1` `s2` unchanged R@5 to `0.167` (`loss=+25.00 pp`) and `temporal_explicit_api` no-answer recall from `0.667` (`B6`) / `0.500` (`A2`) down to `0.000`.
4. **Adaptive vs fixed router (`P1` vs `A3_fixed_router`):** `A3` achieves higher R@5 (`0.6296` vs `0.5714`, `Δ=-5.82 pp`, `CI95 [-11.46, 0.00]`, Holm `p=0.288`) because `A3` **never abstains** (`no_answer_recall=0.0000`, `coverage=1.000`), whereas `P1` achieves higher R@1 (`0.4444` vs `0.4180`) and `25.9%` no-answer recall.
5. **Replay ablation (`P1` vs `A4_no_replay`):** `Δ=+0.00 pp` R@5 (`CI95 [-2.69, +3.18]`, Holm `p=1.000`). At this single `s0→s1` update scale (`195` symbols), dynamic memory and routing dominate the replay difference.
6. **True temporal absence vs out-of-scope (`test`, `n=18` no-answer):**

| Method | Out-of-Scope (`n=6`) | Temporal Behavioral (`n=6`) | Temporal Explicit API (`n=6`) |
| --- | :---: | :---: | :---: |
| `B1_bm25` | `0.8333` | `0.3333` | `0.1667` |
| `B2_dense` | `0.8333` | **`0.0000`** | **`0.0000`** |
| `B3_hybrid` | `0.5000` | **`0.0000`** | **`0.0000`** |
| `B6_trained_stair` | `0.8333` | `0.1667` | **`0.6667`** |
| `A2_no_dynamic` | `0.5000` | `0.3333` | `0.5000` |
| `P1_full_adaptive` | `0.5000` | `0.3333` | `0.0000` |

> Static bi-encoder cosine thresholds detect out-of-domain queries (`83.3%`) yet **completely fail (`0.0%`)** on genuine version-specific temporal absence — confirming why `v3`'s out-of-domain proxy was insufficient.

---

## 4. Threats to Validity & Limitations

1. **AI-authored sample-reviewed benchmark:** Queries were AI-authored from source excerpts (`27/27` sampled rows approved by Prayas Kar); remaining `104` rows share the same builder and automated audits (`masks=0`, `ident_leaks=0`, `path_leaks=0`, max docstring n-gram `3`).
2. **Pretraining overlap:** Public repositories (`click`, `httpx`, `pluggy`, `itsdangerous`) may overlap `Qwen2.5-Coder-1.5B-Instruct` pretraining. `test_unseen_repo` strictly means unseen by STRATUM's fine-tuned adapters and dynamic indexes.
3. **Sample size:** `80` independent held-out cross-repo semantic clusters yields wide confidence intervals on small strata (e.g., `n=12` unchanged retention pairs, `n=6` per negative class).
4. **Update scale for `H4`:** Single `s0→s1` consolidation (`195` symbols across 3 repos) vs `cand-03` `pluggy` full rebuild (`469` pairs).
5. **No post-hoc tuning:** All negative findings (`H2`, `H4`, `P1` vs `B2_dense`, `A4` replay equivalence, `P1` `temporal_explicit_api` abstention regression) are reported verbatim without modifying frozen rules.
