# ADR-0009: Phase 04 Frozen Dataset Design, Baselines (B1–B5) & Isolated ML Runtime

- **Status:** Accepted (Phase 04 implementation; user approved `.venv-ml`, pinned model downloads, and candidate repo fetches on `2026-12-25`)
- **Date:** 2026-12-25
- **Related:** [ADR-0001](ADR-0001-model-selection-and-hardware-strategy.md); [ADR-0003](ADR-0003-retrieval-dynamic-memory-and-consolidation.md); [ADR-0005](ADR-0005-dataset-evaluation-and-licensing.md); [experiments/protocols/stratum_eval_v1.yaml](../../experiments/protocols/stratum_eval_v1.yaml); [data/manifests/candidate_repositories.yaml](../../data/manifests/candidate_repositories.yaml)

## Context

Phase 04 constructs the independent, leakage-controlled, permissively licensed Python repository benchmark and implements the shared retrieval interface, mandatory post-validator, metric engine, and baselines **B1–B5** (strictly stopping before Phase 05 fine-tuned STAIR `B6`, continual updates `B7`, full retrain `B8`, and `STRATUM` `P1`).

## Decisions

1. **STAIR / SearchTome Availability & Labeling:**
   - Web verification (`2026-12-25`) confirms `arXiv:2609.03874`'s official anonymous artifact link remains expired; community SearchTome subsets (`SGK86/searchtome-subset`) are static book datasets, not evolving Python repositories.
   - STRATUM uses its independent permissively licensed evolving-Python benchmark. Phase 05 will be labeled a **STAIR-style adaptation**, not an exact paper reproduction.

2. **Real Licensed Repositories & Chronology (No Fixture Mixing):**
   - **Seen evolution repos (`train`/`val`/`test` chronological first-parent chains):**
     - `cand-03`: `pytest-dev/pluggy` (`MIT`) — preserving verified Phase 02 anchor `0484f3b0ac17c056a1ddcb0edf1cde924146b63f` and selecting a bounded first-parent evolution chain.
     - `cand-01`: `pallets/click` (`BSD-3-Clause`) — first-parent evolution chain.
     - `cand-02`: `encode/httpx` (`BSD-3-Clause`) — first-parent evolution chain.
   - **Unseen generalization repo (`test_unseen_repo` ONLY — zero train/val/replay/tuning exposure):**
     - `cand-04`: `pallets/itsdangerous` (`BSD-3-Clause`).
   - Deterministic synthetic fixture `stratum-fixture-py` (`C0`–`C4`) is strictly isolated for correctness/regression testing and **never** averaged into real-corpus metrics.
   - Explicit dataset-scope training consent for allowed licensed public repos is recorded in the dataset manifest (`allow_parametric_training: true` for `train` split of seen licensed repos only; `false` for `test_unseen_repo` and private repos by default).

3. **Query Provenance & Honest Human Review Packet:**
   - Queries are generated locally without sending third-party source code to external APIs, using code-grounded templates/extractors that deliberately avoid pasting the full qualified address verbatim.
   - Relevance adjudication runs as a separate verification pass asserting every gold `symbol_version_id` resolves to active source evidence at the exact commit SHA (plus explicit `no_answer` negative queries and ambiguous/duplicate cases).
   - **Strict provenance labeling:** Agent-generated/code-verified queries are labeled `synthetic_code_verified`, **never** `human_authored` or `human_reviewed`. A concise human review packet (`data/manifests/phase04_human_review_packet.md`) is produced for actual user inspection and marked `pending_human_review` until signed off by a human reviewer.

4. **Isolated ML Runtime (`.venv-ml`) vs. Lightweight Platform Stack:**
   - Heavy ML packages (`torch` `cu128` for RTX 5070 Ti `sm_120`, `transformers`, `peft`, `accelerate`, `safetensors`, `faiss-cpu`, `numpy`, `scipy`, `huggingface-hub`) install into a dedicated **`E:\STRATUM\.venv-ml`** Python 3.11 environment (leaving `.venv` and base API/worker Docker images free of multi-GB CUDA dependencies, and leaving global Python 3.10 untouched).
   - Optional local artifact-backed serving:
     - **B1 (`bm25`)** executes live in-process inside the lightweight FastAPI API over the exact pinned snapshot's active symbols from PostgreSQL (zero ML deps required!).
     - **B2 (`dense`)** and **B3 (`hybrid`)** run natively through `.venv-ml` (`BAAI/bge-small-en-v1.5`, MIT, pinned revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, 384-dim normalized inner-product FAISS `IndexFlatIP`, saved with SHA-256 manifest under `artifacts/indexes/`). Inside the lightweight Docker API container without ML deps, B2/B3/B4/B5 return explicit `503 MODE_RUNTIME_UNAVAILABLE` (or serve from verified host ML sidecar when enabled) with **zero silent fallback** to B1.
     - **B4 (`dsi`)** implements a genuine trained unstructured opaque-ID causal LM baseline (`Qwen/Qwen2.5-Coder-1.5B-Instruct`, Apache-2.0, pinned rev `2e1fd397ee46e1388853d2af2c993145b0f1098a`, BF16 LoRA on RTX 5070 Ti, `trust_remote_code=False`, `safetensors` only) mapping natural-language queries to opaque corpus doc IDs (`DOC_00001`, …) with **no structural path/ToC conditioning**. Pre-cutoff train split only; static post-cutoff (new symbols remain unknown and are reported honestly!).
     - **B5 (`zero_shot_structural`)** runs the pinned base `Qwen/Qwen2.5-Coder-1.5B-Instruct` **without fine-tuning**, given a bounded deterministic hierarchy outline of the target snapshot's active qualified addresses (no gold IDs or qrels), outputting candidate addresses directly under exact constrained prefix checks + mandatory post-validation.

5. **Forward Migration `0004_phase04_evaluations`:**
   - Adds `evaluation_runs` and `metrics` tables to persist genuine measured baseline evaluation runs, manifests, hardware metadata, per-slice metrics, and CIs for the Benchmark/Retrieval Workspace UI — without touching migrations `0001`–`0003` or altering any existing Phase 01–03 rows.

6. **DNS-Pin Correction (`CURLOPT_RESOLVE`):**
   - Removed the leading `+` prefix from `format_curlopt_resolve` (`HOST:PORT:IP[,IP...]`), fixing the libcurl expiring-entry behavior so DNS pins remain non-expiring for the lifetime of each single `git fetch` process.

## Consequences

- **Positive:** Fully reproducible, genuinely measured B1–B5 baselines on real licensed Python histories; lightweight Docker platform stack preserved; honest separation of synthetic vs. human-reviewed labels and raw vs. validated results.
- **Negative:** B2–B5 live interactive serving in the base Docker `api` image requires either running the optional host/GPU ML service profile or inspecting persisted evaluation artifacts; B4 static DSI baseline is expected to struggle on unseen future symbols (reported honestly).
