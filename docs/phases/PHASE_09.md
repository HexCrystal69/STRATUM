# Phase 09 Report — Final Scientific Evaluation, Ablations & Analysis

- **Status:** **`PASS`** (all Phase 09 frozen benchmark, ablation, statistical, DB idempotency, restart persistence, and live `P1`/mobile E2E exit gates verified; Phase 10 **NOT STARTED**)
- **Date:** 2026-12-27 (IST)
- **Governing Contract:** [README.md](../../README.md) (LF SHA-256 `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`, verified unchanged)
- **ADR & Frozen Protocol:** [ADR-0014](../adr/ADR-0014-phase09-final-benchmark-and-evaluation-plan.md), [stratum_eval_v1_addendum_p09_frozen.yaml](../../experiments/protocols/stratum_eval_v1_addendum_p09_frozen.yaml)
- **Signed Human Review:** [phase09_human_review_signed_v2.json](../../data/manifests/phase09_human_review_signed_v2.json) (`Prayas Kar`, `2026-12-27 IST`, packet raw SHA-256 `f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c`, `27/27` accepted, `v1` Row 4 excluded)
- **Full Scientific Report:** [research-results.md](../research-results.md)
- **Machine-Readable Analysis:** [phase09_analysis_report.json](../../experiments/results/phase09_final_v2/phase09_analysis_report.json)

## 1. Completed & Verified Exit Criteria

| Item | Evidence | Status |
| --- | --- | :---: |
| Frozen human-reviewed benchmark (`stratum_py_real_final_v2`, `131` queries / `80` held-out clusters) | `7/7` Stage A pytest tests passed (`0.12s`); `v1` untouched | `PASS` |
| Deterministic baselines (`B1`, `B2`, `B3`, `B5`) | `12` JSONL + summary runs, determinism verified | `PASS` |
| `B4_dsi_strict` & `B4_dsi_lineage` (`3` seeds, exact `[repo_id, id]` re-resolution) | `18` JSONL + summary runs (`strict R@1=0.000`, `lineage R@1=0.011`) | `PASS` |
| `B6_trained_stair` + matched beam-5 `B6_raw_beam5_diag` (`3` seeds) | `18` JSONL + summary runs | `PASS` |
| Genuine `A1_no_structure`, `B7_naive`, `B7_matched`, `P1_full_adaptive`, `A2–A5` (`3` seeds) | `72` JSONL + summary runs (`120` total summary files in `phase09_final_v2/`) | `PASS` |
| `B8_full_rebuild` reference (`cand-03` `pytest-dev/pluggy`, `3` seeds) | `b8_full_rebuild_report.json` (`51.17 / 34.88 / 32.78 s`, `5.06 GB` VRAM) | `PASS` |
| Independent recomputation, cluster-paired bootstrap (`10,000` iters), Holm-Bonferroni, `prior_train_symbol_disjoint`, `H1–H4` | `analyze_phase09_results.py` (`H1` **`SUPPORTED`**, `H3` **`SUPPORTED`**, `H2` **`NOT SUPPORTED`**, `H4` **`NOT SUPPORTED`**) | `PASS` |
| Preserved historical artifacts (`v1–v3`, `README.md`, `120` prior runs, `8` checkpoints) | Verified SHA-256 hashes untouched | `PASS` |

## 2. Host Verification, PostgreSQL Persistence & Live `P1` / Mobile E2E (All `PASS`)

| Check | Result |
| --- | --- |
| Primary DB idempotent load (`protocol_id=stratum_eval_v1_p09_final_v2`) | **`pass 1`: `loaded=120, skipped_existing=0`**; **`pass 2`: `loaded=0, skipped_existing=120`** |
| Prior records preserved untouched | **`evaluation_runs_total=240`** (`prior=120`, `p09=120`), **`model_checkpoints=8`**, `repositories=1`, `snapshots=1`, `jobs=73`, `dynamic_memory_revisions=1` |
| Controlled `api` + `worker` restart persistence | **`PASS`** (`HTTP 200` `/health/ready`, `at_head:0008_phase08_evaluation_jobs`, all `240` runs & `8` checkpoints retained) |
| Isolated live fixture `stratum` (`P1`) `C0→C3` + interactive mobile (`390×844`) Playwright E2E (`scripts/run_phase09_p1_mobile_e2e.sh`) | **`2 passed (20.5s)`, `exit 0`** — closes both remaining Phase 08 prerequisites (`p1_action=` trace + `90c602eb89a1` adapter + deleted `old_verify` absent at `C3` + historical `C0` + touch-enabled mobile drawer/search/nav) |
| Primary stack smoke check (`scripts/smoke_test.sh`) | **`PASS`** (primary `8001`/`3000` healthy; unrelated host port `8000` untouched) |

- **Raw host log:** [phase09_verification_report.txt](../../artifacts/phase09_verification_report.txt) (Steps 1–3 passed; Step 4 passed cleanly on re-run via `scripts/run_phase09_p1_mobile_e2e.sh`).
- **No Git commit/push** performed.
- **Phase 10 Readiness:** **`YES / READY`**. Stop strictly here — do not start Phase 10 until instructed.
