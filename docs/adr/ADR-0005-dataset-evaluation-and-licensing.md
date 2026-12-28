# ADR-0005: Independent Benchmark, Evaluation Controls & Licensing

- **Status:** Accepted (Outbound project license approved by user on 2026-12-24: **Apache-2.0**)
- **Date:** 2026-12-24
- **Related:** `README.md` §§8, 12; [docs/research-methodology.md](../research-methodology.md); [data/manifests/candidate_repositories.yaml](../../data/manifests/candidate_repositories.yaml); [LICENSE](../../LICENSE)

## Context

The STAIR paper (`arXiv:2609.03874`) evaluates on SearchTome (static books, `anonymous.4open.science` link reported inactive in web checks), which neither matches evolving Python repositories nor provides a verified redistributable benchmark source. Additionally, STRATUM itself has no `LICENSE` file yet, and Phase 00 rules forbid applying an arbitrary license to user-owned code without explicit authorization.

## Decision

1. **Independent Licensed Benchmark:** Do **not** depend on SearchTome. Construct STRATUM's reproducible evaluation suite from:
   - Synthetic deterministic multi-commit fixture `stratum-fixture-py` (full spec in [fixture_spec_v1.yaml](../../data/manifests/fixture_spec_v1.yaml)).
   - Permissively licensed public Python repositories (candidates: `pallets/click` BSD-3-Clause, `encode/httpx` BSD-3-Clause, `pytest-dev/pluggy` MIT, `pallets/itsdangerous` BSD-3-Clause as unseen-repo test, `python-attrs/attrs` MIT reserve).
   - Never redistribute third-party source verbatim inside Git unless strictly permitted by license; prefer manifest-driven checkout scripts pinning exact commit SHAs and SHA-256 checksums.
2. **Pre-Registered Frozen Protocol (`stratum_eval_v1`):**
   - Separate chronological `train`/`val`/`test` splits along explicit first-parent chains + separate `test_unseen_repo`.
   - Zero `test` data in training, replay, calibration, routing, abstention thresholding, or checkpoint promotion.
   - Distinguish `human_reviewed` vs. `synthetic_*` queries and lexical-overlap vs. paraphrased subsets.
   - Minimum 3 seeds (`13, 42, 1337`) for stochastic methods where feasible; paired bootstrap 95% CIs; honest reporting of negative or inconclusive findings.
3. **Third-Party Model & Dependency License Boundaries:**
   - Base/smoke models: `Apache-2.0` (`Qwen2.5-Coder-1.5B-Instruct`, `Qwen2.5-Coder-0.5B-Instruct`).
   - Dense baseline: `MIT` (`BAAI/bge-small-en-v1.5`).
   - Avoid copyleft contamination unless explicitly approved; license audit runs in Phase 10/11 (SBOM + notice file).
4. **STRATUM Outbound Project License (Decided 2026-12-24):**
   - **Approved license:** **Apache License, Version 2.0** (`Apache-2.0`).
   - Added unmodified official text to [LICENSE](../../LICENSE) fetched from `https://www.apache.org/licenses/LICENSE-2.0.txt` (`11,358` bytes, SHA-256 `CFC7749B96F63BD31C3C42B5C471BF756814053E847C10F3EB003417BC523D30`).
   - **Scope:** Applies solely to the user's original STRATUM project code and documentation. Does **not** relicense third-party code, models, repositories, datasets, or assets, which remain under their own independent licenses.
   - **Attribution:** The appendix placeholder `Copyright [yyyy] [name of copyright owner]` is intentionally left unmodified rather than guessing an owner name.
5. **STAIR Research Feasibility Note:** Preprint full-text internals and inactive `anonymous.4open.science` link remain recorded as replication boundaries to revisit prior to Phase 05; they do not block Phase 01 platform implementation.

## Consequences

- **Positive:** Lawful, auditable, domain-matched evaluation without dead-link dependencies; prevents accidental mislicensing of user-owned work.
- **Negative:** Cannot directly compare numerical Recall@1 against STAIR's reported SearchTome 82.6% (explicitly documented as a replication boundary).
