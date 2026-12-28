# STRATUM Models & Checkpoint Manifests

External pretrained base weights and large trained LoRA adapters are **NOT** bundled inside the source release archive (`STRATUM-v1.0.0-rc.1-source.zip`). Every model artifact is pinned by exact upstream revision and SHA-256 checksum.

## 1. Pinned External Pretrained Models (Independent Download)

| Model | Repository | Pinned Revision | License | Used For | Manifest |
| --- | --- | --- | --- | --- | --- |
| `Qwen2.5-Coder-1.5B-Instruct` | `Qwen/Qwen2.5-Coder-1.5B-Instruct` | `2e1fd397ee46e1388853d2af2c993145b0f1098a` | `Apache-2.0` | `B5`, `B6`, `B7`, `B8`, `P1`, `A1`–`A5` | `models/manifests/b6_stair_v3.json` |
| `bge-small-en-v1.5` | `BAAI/bge-small-en-v1.5` | `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` | `MIT` | `B2_dense`, `B3_hybrid` | `models/manifests/bge_small_en_v1_5.json` |

Both models are loaded strictly in `safetensors` format with `trust_remote_code=False` and `local_files_only=True` during serving/evaluation.

## 2. Offline CPU Fixture Demo Model (`cpu_fixture_demo_v1`)

- **Architecture:** `stratum_tiny_char_causal_lm_v1` (`317,664` parameters, original first-party PyTorch code, `Apache-2.0`).
- **Scope:** Strictly synthetic local fixture `stratum-fixture-py` (`C0`–`C4`); **excluded from all research tables**.
- **Weights SHA-256:** `01bc69aa3ed3f1eeed6c6f7b4b2126eb17393fd14207b47be933bbf1ebbdb991`
- **Tokenizer SHA-256:** `61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c`
- **Regeneration (zero downloads):**
  ```bash
  .venv-ml/Scripts/python.exe scripts/prepare_demo_checkpoint.py
  ```

## 3. Trained Research Checkpoints (Manifests & Digests)

All manifests live under `models/manifests/`:

- `b4_dsi_seed42.json` (`v1` diagnostic)
- `b4_v2_dsi_lineage_indexed.json`, `b4_v2_dsi_strict_v1_compat.json` (`v2` diagnostic)
- `b4_v3_dsi_lineage_indexed.json`, `b4_v3_dsi_strict_v1_compat.json` (`v3` diagnostic)
- `b6_stair_v3.json` (3-seed `Qwen2.5-Coder-1.5B-Instruct` BF16 LoRA adapters; seed `42` SHA-256 `5c85d21a6b0e2300746639b1b28db5a87d45d62aca4d589194c21edba12a217b`, seed `13` `c8bdc1cbd7502a97b8b4878240f4add1eaa113057abeed639aa0c64d2764f696`, seed `1337` `4171c05ae157200c8a82d69cfb0539c595e983146f589413c98018bca2770ace`)

Phase 09 `P1` / `B7` / `B8` / `A1`–`A4` LoRA adapter hashes are recorded in `experiments/results/phase09_final_v2/b8_full_rebuild_report.json` and the PostgreSQL `model_checkpoints` registry (`8` rows verified intact).

See [docs/model-card.md](../docs/model-card.md) for detailed architecture, training splits, measured performance, and limitations.
