# STRATUM — Version-Consistent Continual Structure-Aware Generative Retrieval

**Release Candidate:** `v1.0.0-rc.1` · **License:** Apache-2.0 (original code & docs; see [NOTICE](NOTICE)) · **Deployment Profile:** Local-first single workstation (`127.0.0.1`)

> **Original Contract Preserved:** The unmodified Phase 00 master specification is archived at [docs/specification/ORIGINAL_MASTER_README.md](docs/specification/ORIGINAL_MASTER_README.md) (LF SHA-256 `b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf`).

STRATUM is a full-stack research platform for **version-consistent, continual, structure-aware generative retrieval** over evolving Python repositories. It combines an immutable first-parent versioned structural index, a fine-tuned STAIR-style generative retriever (`Qwen2.5-Coder-1.5B-Instruct`, BF16 LoRA) with snapshot-scoped prefix-trie constrained decoding, a persistent version-scoped dynamic memory, a validation-calibrated adaptive router, and bounded replay consolidation with audited checkpoint promotion/rollback.

---

## Architecture

```mermaid
flowchart LR
  UI["React 18 / TS Web UI\n(nginx-unprivileged :3000)"] -->|/api/v1 same-origin proxy| API["FastAPI /api/v1\n(:8001 -> :8000)"]
  CLI["stratum-cli / stratum-sdk"] --> API
  API --> PG[("PostgreSQL 16.16\nstratum-postgres:16-hardened\n(internal backend net)")]
  API -->|lease-fenced jobs| WRK["Python 3.11 Worker\n(Hardened Git + Tree-sitter)"]
  WRK --> PG
  WRK -->|pinned HTTPS + DNS resolve| GIT["Allowlisted Git Repos"]
  API -.->|optional bearer token\nloopback only| ML["ML Sidecar\n(CPU Fixture or RTX 5070 Ti)"]
  WRK -.-> ML
```

- **Backend & Core:** Python `3.11.18`, FastAPI, SQLAlchemy 2.x, Alembic (`0008_phase08_evaluation_jobs`), `uv.lock`.
- **Frontend:** React 18, TypeScript, Vite 7, OpenAPI-generated typed client, WCAG 2 AA (`0` `@axe-core/playwright` violations on tested routes).
- **Database:** `stratum-postgres:16-hardened` (`PostgreSQL 16.16`, `UID 70` via `su-exec`, flattened `FROM scratch`).
- **ML Runtime (optional):** `.venv-ml` (`torch 2.11.0+cu128`, `sm_120`, `safetensors`, `trust_remote_code=False`, `local_files_only=True`).

---

## Quickstart (Clean Source Export — Default CPU Stack)

No GPU, Hugging Face downloads, or paid API keys are required for the default stack.

```bash
# 1. Verify release checksums and extract into a fresh workspace
sha256sum -c SHA256SUMS.txt
unzip STRATUM-v1.0.0-rc.1-source.zip -d /path/to/stratum-rc1
cd /path/to/stratum-rc1

# 2. Generate fresh .env secrets (mode 600, never printed)
bash scripts/bootstrap.sh
# Optional if host port 8000 is occupied: set STRATUM_API_PORT=8001 in .env

# 3. Build and start postgres, migrate, api, worker, web
docker compose up --build -d

# 4. Run smoke verification (exits nonzero on failure)
bash scripts/smoke_test.sh
```

Endpoints (bound strictly to `127.0.0.1`):
- **Web UI:** `http://127.0.0.1:3000`
- **API / OpenAPI:** `http://127.0.0.1:8001` (or `:8000` default) · `/docs` (local dev)
- **Health:** `/health/live` · `/health/ready`

To run the full automated clean-export verification (fresh isolated `-p stratum-rc1` stack, wheel install & SDK/CLI smoke, live Playwright desktop/mobile + `axe-core` E2E, restart persistence):
```bash
bash scripts/verify_release.sh
```

---

## Research Results Summary (`stratum_py_real_final_v2`)

Evaluated on the frozen, human-sample-reviewed hard-semantic and temporal-absence benchmark (`131` queries, `80` held-out cross-repo semantic clusters; `27/27` sampled rows accepted by Prayas Kar on `2026-12-27 IST`). **Negative findings are preserved verbatim:**

| Hypothesis | Result | Verdict |
| --- | --- | :---: |
| **`H1`** (Acquisition: `P1` vs `B6`, changed `n=27`) | **`+50.62 pp`** R@5, `95% CI [+30.86, +70.37]`, exact McNemar `p=0.001312` | **`SUPPORTED`** |
| **`H2`** (Retention: `P1` vs `B7`, unchanged `s0→s2` `n=12`) | `P1` loss `+25.00 pp` vs `B7` `+2.78 pp` (`Δ=+22.22 pp`, Holm `p=0.2448`) | **`NOT SUPPORTED`** |
| **`H3`** (Version Consistency) | `P1` published violations = **`0`** vs `A5` raw top-1 invalid = `86.4%` | **`SUPPORTED`** |
| **`H4`** (Update Economics vs `B8` `cand-03` `pluggy` `39.611 s`) | `dyn=0.002324 s` (`0.0059%`, PASS); 3-repo `consol=21.932 s` (`55.37%`, FAIL)* | **`NOT SUPPORTED`** |

*\*Scope caveat: `P1` consolidation updated all 3 seen repos (`click+httpx+pluggy` `s0→s1`), whereas `B8` retrained `cand-03` `pluggy` alone. On pure hard-semantic ranking (`test`, `n=81`), `B2_dense` and `B3_hybrid` achieve `0.5079` R@1 / `0.6984` R@5 vs `P1` `0.4444` R@1 / `0.5714` R@5, while scoring `0.0%` on version-specific temporal absence.*

Full tables and statistical analysis: [docs/research-results.md](docs/research-results.md) · [docs/technical-report.md](docs/technical-report.md).

---

## Documentation Index

| Document | Contents |
| --- | --- |
| [docs/user-guide.md](docs/user-guide.md) | Web UI screens (9 routes), core evolution workflow, CLI/SDK usage, troubleshooting |
| [docs/setup.md](docs/setup.md) | Workstation environment, clean-export quickstart, CPU/GPU profiles |
| [docs/deployment.md](docs/deployment.md) | Hardened Docker Compose topology, isolated stacks, ML sidecar |
| [docs/operations.md](docs/operations.md) | Health checks, migrations, backup/restore, monitored advisories |
| [docs/technical-report.md](docs/technical-report.md) | System overview, methodology, results, limitations |
| [docs/research-results.md](docs/research-results.md) | Full `stratum_py_real_final_v2` tables & Holm-Bonferroni comparisons |
| [docs/data-card.md](docs/data-card.md) · [docs/model-card.md](docs/model-card.md) | Dataset provenance & model cards |
| [models/README.md](models/README.md) | Pinned external model revisions & SHA-256 digests |
| [SECURITY.md](SECURITY.md) | Verified controls & monitored upstream advisories |
| [CHANGELOG.md](CHANGELOG.md) · [NOTICE](NOTICE) | Release history & third-party notices |
| [docs/specification/ORIGINAL_MASTER_README.md](docs/specification/ORIGINAL_MASTER_README.md) | Verbatim archived Phase 00 master contract |

---

## Local-Only Security Boundary & Git Notice

- **Not a public SaaS:** Default deployment binds strictly to `127.0.0.1` without public TLS termination or multi-tenant isolation.
- **Git history untouched:** Per user authorization, `v1.0.0-rc.1` release verification used a checksum-verified clean source export rather than a literal `git clone` or new Git commit/tag. Suggested future tag commands are documented in `dist/release/RELEASE_NOTES.md` and were **not** executed.
