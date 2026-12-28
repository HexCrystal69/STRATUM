# STRATUM Known Limitations, Assumptions and Open Unknowns

> **Status:** Phase 00 honest risk and limitation register. Updated as phases complete.

## 1. Research & Literature Limitations

1. **Incomplete full-text verification of STAIR (`arXiv:2609.03874`):** Phase 00 reviewed arXiv abstract, Hugging Face cards, and secondary technical summaries—not the full raw PDF. Exact prompt wording, negative sampling ratio, loss weighting, beam width, and training GPU hours of original STAIR remain `unverified`.
2. **SearchTome unavailability:** The original `anonymous.4open.science` link cited in the STAIR preprint is reported inactive. STRATUM therefore cannot claim a direct reproduction on SearchTome; it builds an independent, permissively licensed Python repository evolution benchmark instead.
3. **No global novelty claim:** The literature review covers the 10 starting references from `README.md` Section 13. Other concurrent 2025–2026 generative retrieval papers may overlap parts of the design. Research claims will be scoped strictly to what is measured on STRATUM's benchmark.
4. **Pretrained code contamination:** Open-weight code LMs (e.g., `Qwen2.5-Coder-1.5B-Instruct`) were likely pretrained on popular public Python repositories (`click`, `httpx`, `pluggy`, `itsdangerous`). Zero-shot baseline `B5` and newly authored/delta-specific queries help quantify—but cannot completely eliminate—contamination bias.
5. **Dynamic memory transparency vs. pure parametric GR:** STRATUM's dynamic path (`P1`) uses transparent version-scoped lexical/structural retrieval (`versioned_bm25_structural`), not a pure neural memory head like PAMT. Pure parametric performance must always be read from `trained_stair` (`B6`) and ablation `A2_no_dynamic`.

## 2. Technical & Algorithmic Limitations

1. **Python-only initial scope:** Only Python files are parsed in v1 (Tree-sitter Python + stdlib `ast`). Multi-language repositories will record non-Python files as excluded rather than parsing them poorly.
2. **First-parent history only:** Experimental evolution and diffing follow an explicitly selected first-parent chain. Side-branch commits inside merges are treated atomically unless explicitly ingested separately.
3. **Conservative rename/move tracking:** Ambiguous swaps or very small functions (`< 5` AST nodes) intentionally split into new `lineage_id`s rather than fabricating false continuity.
4. **Constrained decoding ≠ semantic quality or security:** The snapshot prefix trie restricts tokens to valid active `qualified_address` strings when properly implemented; it cannot guarantee relevance, calibrate confidence, or enforce authorization.
5. **Single-GPU resource contention:** On a single 16 GB RTX 5070 Ti, exclusive training/consolidation jobs cannot safely share arbitrary VRAM with live LLM serving; during exclusive training, GPU retrieval returns `503 MODEL_BUSY`.
6. **Non-trivial syntax errors / dynamic Python:** Runtime-generated symbols (`exec`, `setattr`, metaclass injection, monkey-patching) cannot be discovered by static inert parsing.

## 3. Security, Privacy & Deletion Limitations

1. **Retrieval deletion ≠ machine unlearning:** Deleting a symbol from active snapshot membership or dynamic memory hides it from future-snapshot queries, and deleting a repo removes repo-scoped artifacts and marks repo-scoped adapters `purged`. It does **not** mathematically unlearn data memorized in pretrained weights, previously exported checkpoints, or retained backups.
2. **Not invulnerable:** Controls in [threat-model.md](threat-model.md) reduce known risks (SSRF, Git hooks, XSS, IDOR, pickle RCE) but cannot guarantee immunity from zero-days in upstream runtimes or OS kernels.
3. **No default multi-node HA or external IdP:** v1 is local-first, single-node PostgreSQL + local artifact storage with local Argon2id user accounts. Enterprise SSO/OIDC and distributed object storage are out of scope.

## 4. Environment & Open Decisions (Updated at Phase 01)

1. **Project outbound license (`RESOLVED`):** Official unmodified **Apache-2.0** text added at [LICENSE](../LICENSE) (`11,358` bytes, SHA-256 `CFC7749B96F63BD31C3C42B5C471BF756814053E847C10F3EB003417BC523D30`). Appendix copyright placeholder left unattributed rather than guessing an owner name.
2. **Python version (`RESOLVED`):** Isolated project-local **Python 3.11.18** provisioned via `uv 0.14.0` in `E:\STRATUM\.venv`; global Python `3.10.0` untouched.
3. **Sandbox verification limits (Phase 01 runtime):** Host RAM observed (`31.72 GB`), but Docker daemon (`//./pipe/docker_engine` not found, `~/.docker/config.json` denied) and `wsl -l -v` are blocked inside the sandbox. Live 4-service Compose boot, PostgreSQL integration tests, and Playwright E2E require host execution.
4. **Blackwell (`sm_120`) ML stack validation pending (Phase 05):** `torch 2.11.0+cu128` sees the RTX 5070 Ti (`cuda_available: True`) in global Python 3.10, but Phase 01 intentionally excludes ML/CUDA deps from core/API/worker. No GPU tensor/training test has been run.
5. **Candidate dataset commit SHAs pending (Phases 02–04):** Exact Git commit SHAs and dataset manifest SHA-256 hashes for `cand-01..05` remain unset until ingestion.
