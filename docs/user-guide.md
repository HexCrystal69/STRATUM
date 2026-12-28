# STRATUM User Guide (`v1.0.0-rc.1`)

STRATUM is a local-first web application, API, worker, CLI, and Python SDK for **version-consistent continual structure-aware generative retrieval** over evolving Python repositories.

> **Security boundary:** STRATUM binds to `127.0.0.1` (`web` on `:3000`, `api` on `:8001` when `:8000` is occupied). Do **not** expose it directly to untrusted networks without adding TLS termination, hardened secret management, and network isolation.

---

## 1. Web UI Screens (9 Routes)

| Route | Purpose |
| --- | --- |
| `/login` | Argon2id username/password sign-in issuing an opaque HttpOnly session cookie + CSRF token. |
| `/` | **Dashboard:** Live API/worker/database readiness, active model checkpoint summary, repository/job counts. |
| `/repositories` | **Repositories:** Register allowlisted public HTTPS Git repos (or local synthetic fixture when enabled), trigger ingestion or first-parent commit sync, view status. |
| `/repositories/:repoId/snapshots` | **Snapshot Explorer:** Select any immutable historical snapshot, browse module/class/function structural tree, inspect exact SHA-256 verified source evidence, and compare two snapshots (added/modified/moved/renamed/deleted/ambiguous/indeterminate). |
| `/search` | **Retrieval Workspace:** Query a pinned snapshot across available modes (`bm25`, `dense`, `hybrid`, `dsi`, `zero_shot`, `trained_stair`, `stratum_adaptive`). Shows explicit mode badge, route decision, abstention status, and source evidence drawer. Unconfigured ML modes return honest `not_ready` errors. |
| `/jobs` | **Jobs:** Monitor queued/running/succeeded/failed/cancelled asynchronous ingestion, sync, training, consolidation, and evaluation jobs; inspect sanitized logs; cancel active jobs. |
| `/models` | **Models & Lifecycle:** Inspect registered checkpoints (SHA-256, base revision, scope, status), active/candidate tuple (`checkpoint + anchor + dynamic revision + router policy`), trigger validation-gated promote or rollback. |
| `/benchmarks` | **Benchmark Lab:** View persisted evaluation runs across protocols (`v1`–`v3`, `stratum_py_real_final_v2`), launch authorized fixture evaluation jobs, and export formula-safe CSV summaries. |

---

## 2. Core Workflow (Repository Evolution & Versioned Evidence)

1. **Sign in** at `http://127.0.0.1:3000/login` using the bootstrap admin credentials from your local `.env`.
2. **Import Commit `C0`:** On `/repositories`, register an allowed repository (e.g., `pytest-dev/pluggy` at an exact 40-hex commit SHA, or local `stratum-fixture-py` `C0` in fixture-enabled profiles) and wait for the ingestion job to succeed on `/jobs`.
3. **Query & Verify Evidence:** On `/search`, pin `C0`, select `bm25` (default profile) or `stratum_adaptive` / `trained_stair` (ML sidecar profile), and inspect the exact file path, line span, and source slice.
4. **Synchronize to `C1`–`C4`:** On `/repositories`, trigger sync to a later first-parent commit. Failed or cancelled syncs never overwrite the last active snapshot generation.
5. **Compare & Revisit History:** On `/repositories/:repoId/snapshots`, switch back to `C0` to verify historical source evidence remains immutable, or diff `C0 → C3` to inspect deleted, moved, renamed, and modified symbols.
6. **Evaluate & Persist:** On `/benchmarks`, run a fixture evaluation or review frozen Phase 09 evaluation metrics (`240` runs in primary DB).

---

## 3. CLI & Python SDK (`stratum-cli` / `stratum-sdk`)

Install the release wheels into any Python 3.11+ virtual environment:

```bash
pip install dist/release/wheels/stratum_sdk-0.1.0-py3-none-any.whl \
            dist/release/wheels/stratum_cli-0.1.0-py3-none-any.whl
```

### CLI Usage

```bash
export STRATUM_BASE_URL="http://127.0.0.1:8001"
export STRATUM_USERNAME="admin"
export STRATUM_PASSWORD="<your-password>"

# List repositories & check health
stratum health
stratum repos list

# Register / sync / query / inspect jobs & evaluations
stratum repos register --name my-repo --url https://github.com/pytest-dev/pluggy.git --commit 0484f3b0ac17c056a1ddcb0edf1cde924146b63f
stratum search --repo-id <UUID> --commit-sha <40-hex> --mode bm25 --query "hookspec options"
stratum jobs list
stratum evaluations list
```

### SDK Usage

```python
from stratum_sdk import StratumClient

with StratumClient("http://127.0.0.1:8001") as client:
    client.login("admin", "<your-password>")
    print(client.health_ready())
    repos = client.list_repositories()
    print(repos)
    client.logout()
```

---

## 4. Troubleshooting

- **API port `8000` already in use:** Set `STRATUM_API_PORT=8001` in `.env` (web proxies internally to `http://api:8000`, so the UI stays on `http://127.0.0.1:3000`).
- **ML modes show `not_ready`:** Default Docker Compose runs without a GPU sidecar (`STRATUM_MODEL_MODE_ENABLED=false`). Start the authenticated local ML sidecar (CPU fixture or RTX 5070 Ti GPU profile) — see [docs/deployment.md](deployment.md).
- **Empty search results / abstention:** High-precision temporal abstention intentionally returns zero candidates rather than leaking stale or deleted symbols from a different commit.
- **Session invalidated after DB cutover/restart:** Log in again at `/login`; stale sessions are revoked automatically during maintenance cutovers.
