# STRATUM Technical Report — Version-Consistent Continual Structure-Aware Generative Retrieval

**Version:** `v1.0.0-rc.1` · **Date:** 2026-12-27 · **Author:** Prayas Kar  
**License:** Apache-2.0 (original code & docs; third-party repos/models retain their licenses)

---

## Abstract

Software repositories evolve continuously through commits that add, modify, move, rename, and delete code symbols. Static retrieval indexes become stale, while naive continual fine-tuning of parametric generative retrievers risks catastrophic forgetting and invalid or out-of-version identifier hallucinations. **STRATUM** implements and evaluates a local-first, full-stack continual structure-aware generative retrieval platform combining: (1) an immutable, first-parent versioned structural index separating `symbol_version_id`, `lineage_id`, and `qualified_address`; (2) a fine-tuned STAIR-style generative retriever (`Qwen2.5-Coder-1.5B-Instruct`, BF16 LoRA) decoded through a snapshot-scoped prefix trie; (3) a persistent version-scoped dynamic memory; (4) a validation-calibrated adaptive router; and (5) bounded replay consolidation with audited checkpoint promotion/rollback.

Evaluated under a frozen, human-sample-reviewed hard-semantic and temporal-absence benchmark (`stratum_py_real_final_v2`, `131` queries, `80` held-out cross-repo semantic clusters), STRATUM (`P1_full_adaptive`) significantly outperforms static parametric STAIR (`B6`) on changed-symbol acquisition (**`+50.62 pp` R@5**, `95% CI [+30.86, +70.37]`, exact McNemar `p=0.001312`, `H1 SUPPORTED`) and eliminates raw unconstrained top-1 hallucinations (**`0` published version violations** vs `86.4%` raw top-1 invalid for `A5`, `H3 SUPPORTED`). However, two pre-registered hypotheses were **not supported**: `H2` retention (`P1` lost `+25.00 pp` vs naive `B7` `+2.78 pp` on `n=12` unchanged `s0→s2` pairs due to dynamic-memory router interference) and `H4` update economics (dynamic indexing took `0.0023 s` — `0.0059%` of `B8` full rebuild — while 3-repo consolidation took `21.932 s`, `55.37%` of single-repo `B8` `39.611 s`). Strong non-parametric dense (`B2`) and hybrid (`B3`) baselines remain competitive or higher on pure hard-semantic ranking (`0.5079` R@1 / `0.6984` R@5), though they score `0.0%` on version-specific temporal absence.

---

## 1. System Architecture

STRATUM separates concerns across five deployed services (`postgres`, one-shot `migrate`, `api`, `worker`, `web`) plus an optional authenticated host ML sidecar (CPU fixture or GPU RTX 5070 Ti):

- **Hardened Acquisition & Structural Parsing (`packages/core/stratum_core/ingestion`):** Bare-object Git reader enforcing public HTTPS host allowlists, non-expiring per-fetch `http.curloptResolve` DNS pinning, disabled redirects/proxies/hooks/filters/submodules, `http.emptyAuth=false`, and exact 40-hex commit verification. Tree-sitter + Python AST extraction produces deterministic modules, classes, methods, functions, nested symbols, and exact byte-span SHA-256 hashes.
- **Versioned Structural Index (`packages/core/stratum_core/structure`):** Immutable snapshots along verified first-parent ancestry, conservative lineage mapping (`added`, `modified`, `moved`, `renamed`, `deleted`, `ambiguous`, `indeterminate`), and atomic staged index generation publish.
- **Generative Core (`packages/core/stratum_core/training` & `retrieval`):** Structure-conditioned BF16 LoRA fine-tuning of `Qwen2.5-Coder-1.5B-Instruct` (`sm_120`, `use_kernels=False`) generating canonical `qualified_address` strings (`stratum_addr_v1`), constrained by a snapshot-scoped token prefix trie and verified server-side against active snapshot membership and SHA-256 source hashes.
- **Dynamic Memory & Adaptive Routing (`packages/core/stratum_core/memory`):** Version-scoped index keyed by `(repository_id, namespace, symbol_version_id, valid_from, valid_to)`, fused with parametric outputs via validation-calibrated `router_policy_v1` (`dynamic_only`, `parametric_only`, `dual_rrf_weighted`, `abstain`).
- **Persistence & Serving:** PostgreSQL `16.16` (`stratum-postgres:16-hardened`, `alembic=0008`), FastAPI `/api/v1` with Argon2id + HttpOnly session + CSRF + `34/34` PG-tested authorization rules, durable lease-fenced background worker, React 18 / TypeScript / Vite UI (`nginx-unprivileged`), plus `stratum-sdk` and `stratum-cli`.

---

## 2. Related Work Positioning

Grounded in the Phase 00 literature review (`docs/research-methodology.md`), STRATUM builds on and differentiates from:

1. **Generative Retrieval:** Differentiable Search Index (DSI), Neural Corpus Indexer (NCI), and **STAIR** (structured symbolic address generation; original SearchTome benchmark artifacts remain unavailable, so STRATUM constructs an independent reproducible adaptation per ADR-0005).
2. **Continual Generative Retrieval:** DSI++, ICICLE, and dynamic generative retrieval — addressing catastrophic forgetting and new-document incorporation without full retraining.
3. **Code Evolution & Repository Retrieval:** PAMT, DOME, RepoBench, and RepoGraph — motivating exact commit pinning, AST/hierarchy structure conditioning, and multi-snapshot evaluation.

---

## 3. Experimental Setup & Pre-Registered Hypotheses

- **Benchmark:** `stratum_py_real_final_v2` (`131` queries: `val=26`, `test=81`, `test_unseen_repo=24`; `101` families, `81` held-out families, `80` cross-repo semantic clusters; `4,230` candidate versions across `pallets/click`, `encode/httpx`, `pytest-dev/pluggy`, `pallets/itsdangerous`).
- **Human Review:** `27/27` sampled active rows explicitly accepted by Prayas Kar on `2026-12-27 (IST)` (`packet` SHA-256 `f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c`).
- **Seeds & Statistics:** Deterministic arms (`B1`, `B2`, `B3`, `B5`) evaluated once; stochastic arms (`B4`, `B6`, `B7`, `B8`, `P1`, `A1`–`A5`) across seeds `[13, 42, 1337]`. Cluster-paired bootstrap (`10,000` iterations, `seed=2026`), exact McNemar test, Holm-Bonferroni correction across `10` comparisons.

---

## 4. Headline Results & Verdicts

Full tables and all `10` Holm-Bonferroni comparisons appear in [docs/research-results.md](research-results.md) and [experiments/results/phase09_final_v2/phase09_analysis_report.json](../experiments/results/phase09_final_v2/phase09_analysis_report.json).

- **Seen-Repo Test (`n=81`):** `P1_full_adaptive` = `0.4444 ± 0.0275` R@1 / `0.5714 ± 0.0000` R@5 / `0.4941` MRR@10 / `0` pub viol; `B6_trained_stair` = `0.2804` R@1 / `0.3810` R@5; `B1_bm25` = `0.4286` R@1 / `0.5873` R@5; `B2_dense` = `0.5079` R@1 / `0.6984` R@5; `B3_hybrid` = `0.5079` R@1 / `0.6984` R@5; `B4_dsi_strict` = `0.0000` R@1; `A5_no_trie_diag` = `0.1534` R@1 (`86.4%` raw top-1 invalid).
- **`H1` (Acquisition, `P1` vs `B6`, changed `n=27`):** **`+50.62 pp`** R@5, `95% CI [+30.86, +70.37]`, McNemar `16v2` (`p=0.001312`), Holm `p<0.0001` → **`SUPPORTED`**.
- **`H2` (Retention, `P1` vs `B7`, unchanged `s0→s2` `n=12`):** `P1` loss `+25.00 pp` vs `B7` `+2.78 pp` (`Δ=+22.22 pp`, `CI95 [+2.78, +44.44]`, Holm `p=0.2448`) → **`NOT SUPPORTED`**.
- **`H3` (Version Consistency):** `P1` published violations = `0` vs `A5` raw top-1 invalid = `86.4%` → **`SUPPORTED`**.
- **`H4` (Update Economics vs `B8` `cand-03` `pluggy` `39.611 s`):** `dyn = 0.002324 s` (`0.0059%`, PASS); `consol = 21.932 s` (`55.37%`, FAIL; scope caveat: `P1` consolidated all 3 seen repos vs single-repo `B8`) → **`NOT SUPPORTED`**.

---

## 5. Security, Hardening & Limitations

1. **Deployment Boundary:** Local-first single-workstation loopback (`127.0.0.1`). Not hardened as public multi-tenant SaaS.
2. **Pretraining Overlap:** Public evaluation repositories may appear in `Qwen2.5-Coder-1.5B-Instruct` pretraining. `test_unseen_repo` strictly denotes unseen by STRATUM's fine-tuned adapters and dynamic indexes.
3. **Negative Findings Preserved:** `H2` failure stems from router over-reliance on dynamic memory over deleted/unchanged symbols at `s2` (`click` `188` deltas). Static bi-encoders (`B2`/`B3`) outperform `P1` on semantic ranking yet completely fail (`0.0%`) on genuine temporal-absence queries.
4. **Future Work:** Delta-aware / abstention-calibrated routing (decoupling unchanged/deleted queries from dynamic-only firing), larger multi-repository consolidation benchmarks with matched `B8` scope, and human-authored zero-overlap query suites.
