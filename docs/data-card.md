# STRATUM Dataset Card — `stratum_py_real_v1`

- **Status:** Frozen dataset manifest generated (`phase04_dataset_manifest_v1.json`); query human-review packet is **`pending_human_review`**.
- **Schema version:** `stratum_dataset_v1`
- **Protocol ID / SHA-256:** `stratum_eval_v1` / `b49e841b0f08576d0f35adb71eb2aed408db1c509993a0fd50b0ebc742b2256d`
- **Manifest SHA-256:** `eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6`
- **Seed:** `42`
- **Corpus JSONL SHA-256:** `3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032`
- **Queries JSONL SHA-256:** `5b380953ea1ec824734cf5b8c38d3208067754529a46d2b3013303c5bebff10b`

## 1. Provenance and Licenses

All source repositories are publicly hosted on GitHub, ingested via STRATUM's hardened bare-object Git reader at exact pinned commits on verified first-parent chains. Synthetic fixture `stratum-fixture-py` (`C0`–`C4`) is **strictly excluded** from this benchmark (`synthetic_fixture_excluded: true`).

| Manifest ID | Repository | License (SPDX) | License File SHA-256 (HEAD) | Role | `allow_parametric_training` | Snapshots (oldest → newest) | Symbols |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `cand-03` | `pytest-dev/pluggy` | `MIT` | `d6b65e6c...` | `seen_repo` | `true` | `54fb4ddda7` → `83ecca4612` → `0484f3b0ac` *(Phase 02 anchor)* | 153 / 158 / 158 |
| `cand-01` | `pallets/click` | `BSD-3-Clause` | `9a8ad106...` | `seen_repo` | `true` | `6ec99f8926` → `61b69e967e` → `433aba86a6` | 662 / 683 / 658 |
| `cand-02` | `encode/httpx` | `BSD-3-Clause` | `4ec59d54...` | `seen_repo` | `true` | `6212e8fa3b` → `4fb9528c2f` → `e347fb5e93` | 559 / 556 / 556 |
| `cand-04` | `pallets/itsdangerous` | `BSD-3-Clause` | `63af0989...` | `test_unseen_repo` | `false` | `672971d66a` | 87 |

Full 40-hex commit SHAs, tree SHAs, parent SHAs, license file hashes, and snapshot manifest SHA-256 digests are recorded in [phase04_dataset_manifest_v1.json](file:///E:/STRATUM/data/manifests/phase04_dataset_manifest_v1.json). Raw extracted JSONL files live locally under `data/generated/phase04_v1/` (gitignored to avoid redistributing third-party source excerpts in Git).

## 2. Splits and Chronological Isolation

- **Total corpus candidates:** `4,230` active symbol-version records across 10 immutable snapshots.
- **Total queries:** `314` (`train: 120`, `val: 51`, `test: 110`, `test_unseen_repo: 33`).
  - `train`: `120` answerable (`0` no-answer), strictly oldest commit per seen repo (`pluggy@54fb4ddda7`, `click@6ec99f8926`, `httpx@6212e8fa3b`).
  - `val`: `51` answerable (`0` no-answer), strictly middle commit per seen repo (`pluggy@83ecca4612`, `click@61b69e967e`, `httpx@4fb9528c2f`).
  - `test`: `104` answerable + `6` out-of-scope no-answer (`110` total), strictly newest commit per seen repo (`pluggy@0484f3b0ac`, `click@433aba86a6`, `httpx@e347fb5e93`).
  - `test_unseen_repo`: `30` answerable + `3` out-of-scope no-answer (`33` total), held-out repository `pallets/itsdangerous@672971d66a` (`allow_parametric_training: false`).

### Category & Lexical Class Breakdown

- **Change categories:** `anchor: 150`, `unchanged: 122`, `modified: 16`, `added: 14`, `no_answer_out_of_scope: 9`, `renamed_or_moved_fuzzy: 2`, `moved: 1`.
- **Lexical classes:** `paraphrased_doc: 220`, `lexical_structural: 85`, `out_of_scope: 9`.

## 3. Leakage Audit

- **`query_family_id` cross-split violations:** `0`.
- **Dropped near-duplicates vs. `train` (Jaccard ≥ 0.80):** `10` queries dropped during split construction.
- **Remaining cross-split near-duplicates (Jaccard ≥ 0.80):** `6` pairs — inspected individually:
  - `3` exact pairs (`sim=1.0`) are shared `no_answer_out_of_scope` templates between `test` and `test_unseen_repo` (neither touches `train` or `val`).
  - `3` pairs (`sim=0.818–0.857`) are `unchanged` docstring-based templates between `val` and `test` (neither touches `train`).
  - **Zero** cross-split near-duplicate pairs (`≥ 0.80`) involve `train`.

## 4. Query Provenance and Review Status

- **Generation policy:** `synthetic_code_verified_no_external_llm` — generated locally from parsed AST/docstring metadata and verified against exact commit SHA, relative path, line span, and active symbol membership. No third-party source code was sent to an external API.
- **Human review status:** **`pending_human_review`**. No query is labeled `human_authored` or `human_reviewed`.
- **Review packet:** [phase04_human_review_packet.md](file:///E:/STRATUM/data/manifests/phase04_human_review_packet.md) contains 20 stratified rows across `train`, `val`, `test`, and `test_unseen_repo` awaiting user sign-off.

## 5. Known Limitations & Contamination Risks

1. **Pretrained model contamination risk:** `pluggy`, `click`, `httpx`, and `itsdangerous` are popular open-source Python packages whose historical commits likely appeared in the pretraining corpora of `BAAI/bge-small-en-v1.5` and `Qwen/Qwen2.5-Coder-1.5B-Instruct`. Evaluation must not treat zero-shot/parametric recall on public symbols as contamination-free generalization.
2. **Lexical shortcut strength:** Because `220` queries derive from cleaned docstrings and `85` derive from symbol/module names, lexical `BM25` already achieves `R@1=0.875 / R@10=0.990` on `test`. Harder natural developer queries without docstring overlap remain an explicit future benchmark upgrade item.
3. **Sparse rare-change categories:** Only `2` `renamed_or_moved_fuzzy` and `1` `moved` real-repo examples exist in these 3-commit chains; `deleted` queries are evaluated deterministically in `stratum-fixture-py` rather than overstated here.
4. **No-answer calibration:** `val` contains `0` no-answer examples, so abstention thresholds were **not** fitted on `val`; uncalibrated B1/B2/B3 report `coverage=1.0`, `no_answer_recall=0.0` honestly.
5. **Unverified external STAIR/SearchTome reproduction:** The original SearchTome benchmark link from `arXiv:2609.03874` remains expired; this dataset is an independent evolving-repository benchmark, not a SearchTome reproduction.

---

## Addendum — Final Frozen Evaluation Dataset (`stratum_py_real_final_v2`, Phase 09)

- **Role:** Primary frozen research benchmark (`v1`–`v3` preserved strictly as historical diagnostic datasets).
- **Manifest:** `data/manifests/phase09_dataset_manifest_v2.json` (`queries.jsonl` SHA-256 `676e571b9846e731914f14246bc79ea4b8bffc5e74c94edc2da3d477abebf890`).
- **Size:** `131` queries (`val=26`, `test=81`, `test_unseen_repo=24`), `101` total families, `81` held-out families, **`80` independent cross-repo semantic clusters**, `4,230` candidate versions across `pallets/click`, `encode/httpx`, `pytest-dev/pluggy`, `pallets/itsdangerous`.
- **Human Review:** `27/27` sampled active rows explicitly accepted by **Prayas Kar** on `2026-12-27 (IST)` (`data/manifests/phase09_human_review_signed_v2.json`, raw SHA-256 `1c3dbbd34b8b1c6e1baf4a4f4ed24a4d17113a634e10cc2b4097021625a80459`; packet raw SHA-256 `f905a830ca7830bfcc7f3b8a179c64e21e951a9395f12c4849b1a57abe86bc0c`).
- **Key Difference vs. `v1`–`v3`:** Designed for hard-semantic phrasing (zero masks, identifier leaks, or path leaks; max docstring n-gram `3`) plus genuine temporal-absence negatives (`out_of_scope`, `temporal_behavioral`, `temporal_explicit_api`). Remaining `104` non-sampled rows share the same builder and automated audits. See [docs/research-results.md](research-results.md) for measured results and limitations.

---

## 6. Phase 04A Addendum — `stratum_py_real_v2`

- **Status:** Frozen dataset manifest generated (`phase04_dataset_manifest_v2.json`); consolidated 24-row human review packet is **`pending_human_review`**.
- **Evaluation label:** `repeated_public_repo_diagnostic_v2` (preserves untouched v1 manifest `eff7ba0d...60b6` and 15 DB runs).
- **Addendum:** [stratum_eval_v1_addendum_p04a.yaml](file:///E:/STRATUM/experiments/protocols/stratum_eval_v1_addendum_p04a.yaml)
- **Canonical LF checksums (raw == LF):**
  - `manifest_sha256`: `2f9c9a23bae0c38d3ca2024990f4ed287327bc708cc6bc33679c28219aea5e3b`
  - `corpus_jsonl_sha256`: `3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032` (`4,230` candidates — identical universe to v1)
  - `queries_jsonl_sha256`: `c35ea7fb843f3dea038d6cd77debfebcadd54167ceabd54415230b5ea2dfff5d` (`383` queries)
- **Splits:** `train: 135`, `val: 82 (72 ans + 10 neg)`, `test: 130 (120 ans + 10 neg)`, `test_unseen_repo: 36 (30 ans + 6 neg)`.
- **Leakage audit:** `query_family_violations = 0`; `dropped_cross_split_near_duplicates_ge_080 = 3`; `remaining_cross_split_near_duplicates_ge_080 = 0` (all 6 split pairs checked; zero shared no-answer templates!).
- **Disclosed query-quality defect:** Regex masking in `low_overlap_hard` produced over-masked text on Row 1 (`"A this unit this unit in a :class:`this unit`"`). Flagged honestly for human review rather than silently altered.
- **Review artifacts:** [phase04_human_review_packet_v2.md](file:///E:/STRATUM/data/manifests/phase04_human_review_packet_v2.md) + [phase04_human_review_response_template.json](file:///E:/STRATUM/data/manifests/phase04_human_review_response_template.json).

---

## 7. Phase 04C Addendum — `stratum_py_real_v3` (Repaired Diagnostic Dataset)

- **Status:** Frozen manifest generated; 20-row delta review packet is **`pending_human_review`**.
- **Evaluation label:** `repeated_public_repo_diagnostic_v3` (preserves untouched `v1` `eff7ba0d...` and `v2` `2f9c9a23...`).
- **Addendum:** [stratum_eval_v1_addendum_p04c.yaml](file:///E:/STRATUM/experiments/protocols/stratum_eval_v1_addendum_p04c.yaml)
- **Canonical LF checksums (raw == LF):**
  - `manifest_sha256`: `ae43e07ce815e62143085439ed6960ca094e7687ac979722539bc06af69dc666`
  - `corpus_jsonl_sha256`: `3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032` (`4,230` candidates)
  - `queries_jsonl_sha256`: `9dd2b99e91c9076985278d97dfb9c4ab1afcc5c1a258e88f5ca80601db09460a` (`373` queries)
- **Repairs vs. `v2`:** `0` destructive `"this unit"` masks (down from `83`); complete-sentence paragraph extraction; `263` `"paraphrased_doc"` honestly relabeled to `copied_docstring_wrapped`; `0` wrapper-stripped cross-split duplicates (`≥ 0.70`, down from `99`); `0` same-`(repo, lineage, body_hash)` cross-split collisions (down from `85`); `0` raw cross-split duplicates (`≥ 0.80`).
- **Reproducible no-answer proof:** [phase04_no_answer_evidence_v3.json](file:///E:/STRATUM/data/manifests/phase04_no_answer_evidence_v3.json) (`26` cases: `16 out_of_scope`, `10 absent_in_snapshot`, each with BM25 top-3 + target/other-snapshot term counts).
- **Delta packet & template:** [phase04_human_review_delta_v3.md](file:///E:/STRATUM/data/manifests/phase04_human_review_delta_v3.md) + [phase04_human_review_delta_template_v3.json](file:///E:/STRATUM/data/manifests/phase04_human_review_delta_template_v3.json).
