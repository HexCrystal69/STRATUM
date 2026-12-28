# Phase 09 Stage B — Pause & Resume Checkpoint

- **Paused At:** `2026-12-27 03:23 IST` (at user request to continue tomorrow)
- **Status:** **`PARTIAL — STAGE B IN PROGRESS (RESUMABLE)`**
- **Task Cancelled Cleanly:** `task-2372` (`run_phase09_gpu_suite.py --part existing`) — stopped mid-`B6_trained_stair_seed13` (`test`). Zero corruption; completed outputs saved on disk.

## 1. Human Sign-Off & Frozen Benchmark (Complete — Do NOT Modify)

- **Reviewer:** `Prayas Kar` | **Date:** `2026-12-27 (IST)`
- **Signed Approval:** [phase09_human_review_signed_v2.json](../../data/manifests/phase09_human_review_signed_v2.json) (`SHA-256: 1c3dbbd34b8b1c6e1baf4a4f4ed24a4d17113a634e10cc2b4097021625a80459`)
- **Approved Packet v2:** [phase09_human_review_packet_v2.md](../../data/manifests/phase09_human_review_packet_v2.md) (`raw SHA-256: f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c`, `27/27` active rows accepted; `v1` Row 4 `f9_a969ffbd0d569d` excluded as whole pair)
- **Frozen Addendum:** [stratum_eval_v1_addendum_p09_frozen.yaml](../../experiments/protocols/stratum_eval_v1_addendum_p09_frozen.yaml)
- **Dataset (`stratum_py_real_final_v2`):** `131` queries (`val=26`, `test=81`, `test_unseen_repo=24`), `101` total families, `81` held-out families, `80` held-out independent cross-repo semantic clusters (`manifest internal SHA-256: 4a12fed531fb5ffdb29763b84cd2ba5a3de05d832b3708bd7e1d8a091f1675b0`, `queries SHA-256: 676e571b9846e731914f14246bc79ea4b8bffc5e74c94edc2da3d477abebf890`).
- **Stage A Tests:** `7/7` passed (`test_phase09_dataset_and_audit.py` + `test_phase09_dataset_v2_and_audit.py`).
- **Preserved Untouched:** `README.md` LF (`b1702f3c…ef4cbf`), `v1`/`v2`/`v3` diagnostic manifests, `phase09_final_v1` + `v1` packet/template, `phase09_human_review_template_v2.json` (`pending_human_review`), `120` prior PostgreSQL `evaluation_runs`, `8` `model_checkpoints`.

## 2. Completed Stage B Runs (Saved in `experiments/results/phase09_final_v2/`)

Because `scripts/run_phase09_gpu_suite.py` is resumable (skips any run whose `test` JSONL + summary exist), **none of the completed runs below need to be repeated**:

- **`B1_bm25`** (`val`, `test`, `test_unseen_repo`) — `test_uncal R@1=0.4286, R@5=0.6032, MRR=0.4886` | `test_cal R@5=0.5873, no_ans_R=0.4444` | `unseen R@1=0.3333, R@5=0.6667`
- **`B2_dense`** (`val`, `test`, `test_unseen_repo`) — `test_uncal R@1=0.5079, R@5=0.6984, MRR=0.5901` | `test_cal R@5=0.6984, no_ans_R=0.2778` | `unseen R@1=0.5000, R@5=0.8889`
- **`B3_hybrid`** (`val`, `test`, `test_unseen_repo`) — `test_uncal R@1=0.5079, R@5=0.6984, MRR=0.5926` | `test_cal R@5=0.6984, no_ans_R=0.1667` | `unseen R@1=0.3889, R@5=0.8333`
- **`B5_zero_shot`** (`val`, `test`, `test_unseen_repo`) — COMPLETE
- **`B4_dsi_strict`** (`seed13`, `seed42`, `seed1337` × `val`/`test`/`test_unseen_repo`) — COMPLETE (`9` runs)
- **`B4_dsi_lineage`** (`seed13`, `seed42`, `seed1337` × `val`/`test`/`test_unseen_repo`) — COMPLETE (`9` runs)
- **`dynamic_memory_timings.json`** — COMPLETE
- **Partial (will resume automatically):** `B6_trained_stair_seed13_val.{jsonl,summary.json}` saved; `test` & `test_unseen_repo` still pending.

## 3. Ready Scripts (Already Written & Waiting)

- [run_phase09_gpu_suite.py](../../scripts/run_phase09_gpu_suite.py) — resumable GPU runner (`--part existing`, `--part train_and_eval`, `--part b8`)
- [analyze_phase09_results.py](../../scripts/analyze_phase09_results.py) — independent recomputation from raw JSONL, cluster-paired bootstrap (`seed=2026`, `10,000` iters, `semantic_cluster_id`), Holm-Bonferroni, `H1–H4`, `prior_train_symbol_disjoint` subset
- [load_phase09_evaluations.py](../../scripts/load_phase09_evaluations.py) — idempotent PostgreSQL loader (`protocol_id=stratum_eval_v1_p09_final_v2`, preserving prior `120` runs)
- [phase09_p1_and_mobile.spec.ts](../../tests/e2e/phase09_p1_and_mobile.spec.ts) — closes the two open Phase 08 prerequisites: live `stratum` (`P1`) fixture `C0→C3` browser flow + interactive mobile tap-through (`390×844`)

## 4. Exact Tomorrow Resume Sequence

1. **Finish existing checkpoint evals (`B6` seeds `13/42/1337` + matched beam-5 `B6_raw_beam5_diag`):**
   ```powershell
   e:\STRATUM\.venv-ml\Scripts\python.exe e:\STRATUM\scripts\run_phase09_gpu_suite.py --part existing
   ```
2. **Train & evaluate 3-seed continual/ablation arms (`A1_no_structure`, `P1_selective`, `B7_naive_no_replay`, `B7_naive_matched`, `A2_no_dynamic`, `A3_fixed_router`, `A4_no_replay`, `P1_full_adaptive`, `A5_no_trie_diag`):**
   ```powershell
   e:\STRATUM\.venv-ml\Scripts\python.exe e:\STRATUM\scripts\run_phase09_gpu_suite.py --part train_and_eval
   ```
3. **Run `B8_full_rebuild` reference on `cand-03` (`pytest-dev/pluggy`, seeds `13/42/1337`):**
   ```powershell
   e:\STRATUM\.venv-ml\Scripts\python.exe e:\STRATUM\scripts\run_phase09_gpu_suite.py --part b8
   ```
4. **Independent statistical analysis & recomputation (`H1–H4`, CIs, Holm-Bonferroni, `prior_train_symbol_disjoint`):**
   ```powershell
   e:\STRATUM\.venv\Scripts\python.exe e:\STRATUM\scripts\analyze_phase09_results.py
   ```
5. **Load final `phase09_final_v2` runs into PostgreSQL idempotently (verifying `120` prior runs preserved + idempotent re-run) — requires Docker Desktop running:**
   ```powershell
   e:\STRATUM\.venv\Scripts\python.exe e:\STRATUM\scripts\load_phase09_evaluations.py
   ```
6. **Run isolated live `stratum` (`P1`) fixture `C0→C3` + interactive mobile (`390×844`) Playwright E2E** using [phase09_p1_and_mobile.spec.ts](../../tests/e2e/phase09_p1_and_mobile.spec.ts), verify Benchmark Lab displays `stratum_eval_v1_p09_final_v2` distinctly from diagnostics, and verify restart persistence.
7. **Write final `docs/research-results.md`, `docs/phases/PHASE_09.md`, and update `docs/requirements-traceability.md`** — stop strictly before Phase 10.
