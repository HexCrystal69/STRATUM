# ADR-0001: Model Selection, CPU Smoke Checkpoint & Hardware Strategy

- **Status:** Proposed (Phase 00 baseline decision; weights NOT downloaded yet)
- **Date:** 2026-12-24
- **Related:** `README.md` §§2, 4, 7; [docs/setup.md](../setup.md)

## Context

STRATUM needs a **real trained STAIR-style causal LM** that fits comfortably within the target workstation GPU (**NVIDIA RTX 5070 Ti, 16 GB VRAM**, observed `16303 MiB` total / `13546 MiB` free at idle, Blackwell `sm_120`, `torch 2.11.0+cu128` installed) without defaulting prematurely to an 8B model before profiling. It also requires a **separate CPU-compatible smoke/demo checkpoint** so `compose --profile smoke` executes genuine neural decoding on CPU-only machines.

## Decision

1. **Primary Research / Workstation Model:** **`Qwen/Qwen2.5-Coder-1.5B-Instruct`**
   - **Pinned Hugging Face revision SHA:** `2e1fd397ee46e1388853d2af2c993145b0f1098a` (verified via HF search; SHA-256 of weight files to be recorded upon Phase 05 download).
   - **License:** `Apache-2.0`.
   - **Parameters:** ~1.54B total (~1.31B non-embedding); 28 layers, GQA (12Q/2KV), tied embeddings, 32K context.
   - **Tokenizer:** Qwen2.5 BPE tokenizer (exact `tokenizer_sha256` computed and pinned upon download).
   - **Fine-tuning approach:** Start with **BF16 LoRA** (`peft`, rank 16–32, target `q_proj,k_proj,v_proj,o_proj,gate_proj,up_proj,down_proj`, gradient checkpointing if needed). At ~3.1 GB weights in BF16, LoRA fits well inside the 13.0 GB VRAM budget **without** requiring `bitsandbytes` 4-bit kernels on Windows Blackwell (`sm_120`). Evaluate QLoRA 4-bit (`bitsandbytes`) only if profiling shows need or when testing a larger 3B–7B model later (WSL2 fallback if Windows kernels lag).
2. **CPU Smoke / Demo Model (Separate Artifact):** **`Qwen/Qwen2.5-Coder-0.5B-Instruct`**
   - **Pinned Hugging Face revision SHA:** `ea3f2471cf1b1f0db85067f1ef93848e38e88c25`.
   - **License:** `Apache-2.0`.
   - **Parameters:** ~0.49B total (~0.36B non-embedding).
   - **Purpose:** Genuinely fine-tuned tiny LoRA adapter on `stratum-fixture-py` for deterministic CPU-compatible Docker smoke tests and Playwright E2E. Explicitly **never** reported as main research benchmark accuracy.
3. **Dense Baseline Embedding Model (`B2`/`B3`):** **`BAAI/bge-small-en-v1.5`**
   - **License:** `MIT` (more permissive than `all-MiniLM-L6-v2` whose pretraining data includes MS MARCO notes).
   - **Parameters:** ~33.4M, 384-dim vectors, FAISS CPU index (baseline only). Revision SHA to be pinned on Phase 04 download.
4. **Optional Future Scaling Candidate (Deferred):** `Qwen/Qwen3-1.7B` (`Apache-2.0`, ~1.7B) or 3B–4B class — tested only after 1.5B profiling and end-to-end Phase 09 baseline completion.
5. **Compatibility & GPU Policy:**
   - Observed `torch 2.11.0+cu128` sees `NVIDIA GeForce RTX 5070 Ti` (`sm_120`). Actual BF16 matmul, LoRA 1-step train, peak VRAM, and `safetensors` reload tests are **mandatory gates in Phase 05** before claiming GPU compatibility.
   - Single-GPU concurrency uses an explicit `gpu_exclusive` lease during training/consolidation; concurrent GPU queries fail cleanly with `503 MODEL_BUSY` (no silent fallback, no OOM kill).
   - Always load with `trust_remote_code=False`, `safetensors` only, and verified SHA-256 checksums.

## Consequences

- **Positive:** Fast iteration on 16 GB VRAM, permissive Apache-2.0/MIT licensing, avoids early `bitsandbytes` Windows Blackwell blockers, true small-model CPU smoke path.
- **Negative / Risks:** Smaller 1.5B capacity vs. 7B–8B models; possible public-code pretraining contamination (mitigated via `B5` zero-shot measurement and delta/paraphrased queries).
