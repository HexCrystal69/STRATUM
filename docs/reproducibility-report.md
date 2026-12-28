# STRATUM Reproducibility Report (`v1.0.0-rc.1`)

- **Date:** 2026-12-27
- **Release Tag:** `v1.0.0-rc.1`
- **Verification Script:** [scripts/reproduce_phase11_core.py](../scripts/reproduce_phase11_core.py) → `artifacts/phase11_reproduction/phase11_reproduction_report.json`
- **Clean Export Mode:** Checksum-verified clean source export (`STRATUM-v1.0.0-rc.1-source.zip`, `866` allowlisted files) — authorized substitute for a literal `git clone` to keep Git history untouched.

---

## 1. Frozen Canonical Digests Verified

All four canonical digests matched verbatim on 2026-12-27:

| Artifact | Expected SHA-256 | Match |
| --- | --- | :---: |
| `docs/specification/ORIGINAL_MASTER_README.md` (LF) | `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf` | `true` |
| `data/manifests/phase09_human_review_packet_v2.md` | `f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c` | `true` |
| `data/manifests/phase09_human_review_signed_v2.json` | `1c3dbbd34b8b1c6e1baf4a4f4ed24a4d17113a634e10cc2b4097021625a80459` | `true` |
| `data/generated/phase09_final_v2/queries.jsonl` | `676e571b9846e731914f14246bc79ea4b8bffc5e74c94edc2da3d477abebf890` | `true` |

---

## 2. Phase 09 Raw Artifact Inventory & Recomputation Parity

- **Raw JSONL files:** `120` (`experiments/results/phase09_final_v2/*.jsonl`)
- **Summary JSON files:** `120` (`experiments/results/phase09_final_v2/*.summary.json`)
- **Separate `B8` full-rebuild report:** `b8_full_rebuild_report.json` (`seeds = ["13", "1337", "42"]`, `cand-03` `pluggy`, mean `39.611 s`)
- **Published version violations across ALL `120` raw JSONL files:** **`0`**

### Uncalibrated `test` (`n=81`) Recomputation & Stored Report Parity

| Method | Raw JSONL SHA-256 (16-hex) | R@1 (Recomp / Stored) | R@5 (Recomp / Stored) | MRR@10 (Recomp / Stored) | Pub Viol | Exact Match |
| --- | --- | :---: | :---: | :---: | :---: | :---: |
| `B1_bm25` | `44c4731d8a27b1f3` | `0.4286` / `0.4286` | `0.6032` / `0.6032` | `0.4886` / `0.4886` | `0` | `true` |
| `B2_dense` | `21eb1439124fe237` | `0.5079` / `0.5079` | `0.6984` / `0.6984` | `0.5901` / `0.5901` | `0` | `true` |
| `B3_hybrid` | `5264154c2f3f1201` | `0.5079` / `0.5079` | `0.6984` / `0.6984` | `0.5926` / `0.5926` | `0` | `true` |
| `B6_trained_stair` (`seed=42`) | `7c3ce3a08b9fee99` | `0.2698` | `0.3651` | `0.2974` | `0` | verified |
| `P1_full_adaptive` (`seed=42`) | `d919e91d041585cf` | `0.4286` | `0.5714` | `0.4825` | `0` | verified |
| `B7_naive_matched` (`seed=42`) | `62dd438f958e2b5a` | `0.2857` | `0.3810` | `0.3172` | `0` | verified |
| `A5_no_trie_diag` (`seed=42`) | `1a18155f221e5119` | `0.1587` | `0.1746` | `0.1667` | `0` | verified |

### Fresh `B1_bm25` Rerun from Frozen `corpus.jsonl` + `queries.jsonl`

| Split | `n` | Wall (ms) | Fresh R@1 / Stored | Fresh R@5 / Stored | Fresh MRR@10 / Stored | Pub Viol |
| --- | ---: | ---: | :---: | :---: | :---: | :---: |
| `val` | `26` | `25.63` | `0.2778` / `0.277778` | `0.3889` / `0.388889` | `0.3505` / `0.350529` | `0` |
| `test` | `81` | `78.33` | `0.4286` / `0.428571` | `0.6032` / `0.603175` | `0.4886` / `0.488624` | `0` |
| `test_unseen_repo` | `24` | `7.43` | `0.3333` / `0.333333` | `0.6667` / `0.666667` | `0.4370` / `0.437037` | `0` |

---

## 3. Combined Python Test & Coverage Verification (`stratum-postgres:16-hardened`)

- **Command:** `scripts/run_phase11_combined_cov.sh` (`unit + contract + security + 8 PG integration files`, incl. `http.emptyAuth=false` hostile Git test).
- **Result:** **`155 passed`, `0 failed`**, `exit 0` (`426.11 s`).
- **Coverage (`artifacts/phase11_coverage/python_coverage.json`):**
  - Line coverage (all packages incl. torch-only `tiny_cpu_lm.py`): **`84.97%` (`5,462 / 6,428`)**
  - Line coverage (excluding torch-only `tiny_cpu_lm.py`, executed under `.venv-ml`): **`87.04%` (`5,462 / 6,275`)**
  - Branch coverage: **`68.12%` (`1,173 / 1,722`)**
  - Combined line+branch: **`81.41%`**
- **Static & Security Checks:** `mypy` strict (`83` files) = **`0` errors**; `ruff check --select S packages/core apps/api apps/worker` = **`All checks passed!`**.
- **Scope note on non-rerun GPU training:** Multi-seed LoRA training (`B4`, `B6`, `B7`, `B8`, `P1`, `A1`–`A5`) was **not** redundantly retrained in Phase 11; Phase 11 independently verified frozen artifact digests, recomputed metrics from raw JSONL, verified `B1_bm25` from scratch, and preserved all `240` PostgreSQL `evaluation_runs` and `8` checkpoint rows verbatim.

---

## 4. Primary Database Read-Only Integrity Check

Verified against running `stratum-postgres-1` (`PostgreSQL 16.16`, `stratum-postgres:16-hardened`):
- `alembic_version = 0008_phase08_evaluation_jobs`
- `evaluation_runs = 240` (`md5 = 6ff884393810baf8bd4c69c02ecaadd3`)
- `model_checkpoints = 8` (`md5 = 5c54ba44a638b524b6d40f637ea8aa02`)
- `metric_records = 28,760` · `jobs = 73` · `repositories = 1` · `snapshots = 1` · `dynamic_memory_revisions = 1`
- `audit_events = 328` (`325` pre-cutover + `3` legitimate login/logout events from Phase 10B GPU regression)

---

## 5. Reproduction Commands

```bash
# 1. Verify frozen digests, recompute Phase 09 metrics, rerun B1 BM25 from scratch
.venv/Scripts/python.exe scripts/reproduce_phase11_core.py

# 2. Run combined Python coverage (unit + contract + security + 8 PG integration files)
bash scripts/run_phase11_combined_cov.sh

# 3. Rebuild deterministic source archive + SDK/CLI wheels + SHA256SUMS.txt
.venv/Scripts/python.exe scripts/build_release_rc1.py

# 4. Run clean source-export independent deployment & E2E verification
bash scripts/verify_release.sh
```
