# STRATUM Setup and Environment Inventory (`v1.0.0-rc.1`)

> **Status:** Updated for Phase 11 release candidate (`v1.0.0-rc.1`). Original Phase 00 specification is archived verbatim at [docs/specification/ORIGINAL_MASTER_README.md](specification/ORIGINAL_MASTER_README.md).

## 1. Verified Reference Workstation Environment

| Component | Verified Value | Status |
| --- | --- | --- |
| OS | Windows 11 (`Microsoft Windows NT 10.0.26300.0`, 20 logical CPUs, `31.72 GB` RAM) | `VERIFIED` |
| GPU (optional ML profile) | `NVIDIA GeForce RTX 5070 Ti` (`16,303 MiB` VRAM, Blackwell `sm_120`, Driver `621.47`) | `VERIFIED` |
| Storage | `E:` SSD (`~991.8 GB` free) | `VERIFIED` |
| Project Python (app/tests) | `Python 3.11.18` in `.venv` via project-local `.tools/uv/uv.exe` (`uv 0.14.0`, `uv.lock`) | `VERIFIED` |
| Project Python (optional ML) | `.venv-ml` (`torch 2.11.0+cu128`, `cuda=True`, `setuptools 84.2.1`, `transformers 5.27.1`, `peft 0.22.0`, `safetensors 0.8.0`) | `VERIFIED` |
| Node / npm | Node `v24.16.0` / `npm.cmd 11.13.0` (`apps/web/package-lock.json`); container `node:22-alpine` (`v22.24.0`) | `VERIFIED` |
| Docker Engine / Compose | Docker Engine `29.10.2`, Compose `v5.8.1` | `VERIFIED` |
| Hardened PostgreSQL Image | `stratum-postgres:16-hardened` (`PostgreSQL 16.16`, `su-exec 0.3-r0`, flattened `FROM scratch`) | `VERIFIED` |

> Global system Python (`3.10.0`) is never modified. On Windows PowerShell, prefer `npm.cmd` when script execution policy blocks `npm.ps1`.

## 2. Quickstart — Clean Source Export (Default CPU Stack)

No GPU, Hugging Face downloads, or paid API keys are required for the default platform stack (including BM25 retrieval, ingestion, versioned snapshots, diffs, and Benchmark Lab).

```bash
# 1. Extract the checksum-verified release archive into a fresh directory
sha256sum -c SHA256SUMS.txt
unzip STRATUM-v1.0.0-rc.1-source.zip -d /path/to/stratum-rc1
cd /path/to/stratum-rc1

# 2. Generate fresh cryptographically random .env secrets (never printed)
bash scripts/bootstrap.sh
# If host port 8000 is occupied, set STRATUM_API_PORT=8001 in .env

# 3. Build and launch all services (postgres, migrate, api, worker, web)
docker compose up --build -d
docker compose ps

# 4. Run end-to-end health & smoke verification (nonzero exit on failure)
bash scripts/smoke_test.sh

# Optional: regenerate deterministic local fixture Git repo (C0–C4 exact SHAs)
# python scripts/generate_fixture.py
```

Default endpoints (strictly loopback `127.0.0.1`):
- Web UI: `http://127.0.0.1:3000`
- API direct: `http://127.0.0.1:8001` (or `:8000` default)
- OpenAPI docs (local dev): `http://127.0.0.1:8001/docs`
- Liveness / Readiness: `http://127.0.0.1:3000/health/live` · `http://127.0.0.1:3000/health/ready`

## 3. Native Python & Frontend Development (Optional)

```bash
# Backend/core isolated env
uv sync --frozen

# Frontend
cd apps/web && npm ci && npm run build

# Release CLI / SDK wheels
pip install dist/release/wheels/stratum_sdk-0.1.0-py3-none-any.whl \
            dist/release/wheels/stratum_cli-0.1.0-py3-none-any.whl
```

## 4. Optional ML Sidecar Profiles

- **Offline CPU Fixture Demo (`TinyCharCausalLM`, `317K` params, zero downloads):**
  Generate/verify the fixture checkpoint with `scripts/prepare_demo_checkpoint.py` and start `scripts/serve_ml_sidecar.py` bound to loopback with a random bearer token (`STRATUM_ML_SIDECAR_URL` / `STRATUM_ML_SIDECAR_TOKEN`).
- **GPU Research Profile (RTX 5070 Ti `sm_120`, `BF16 LoRA`):**
  Requires `.venv-ml` (`torch 2.11.0+cu128`, `use_kernels=False` + `reset_kernels()` for native BF16 SDPA) and independently downloaded pinned `safetensors` revisions listed in [models/README.md](../models/README.md). Peak VRAM is `~5.2–5.6 GB`.
