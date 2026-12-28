# STRATUM Deployment Guide (`v1.0.0-rc.1`)

> **Supported profile:** Local-first single-workstation loopback deployment (`127.0.0.1` only). **Not** configured for public internet exposure or multi-tenant SaaS hosting.

## 1. Architecture & Services (`compose.yaml`)

| Service | Image / Dockerfile | Network(s) | Host Binding | Notes |
| --- | --- | --- | --- | --- |
| `postgres` | `stratum-postgres:16-hardened` (`db/postgres/Dockerfile`) | `backend` (internal) | **None** | `PostgreSQL 16.16`, `UID 70` via `su-exec`, flattened `FROM scratch` |
| `migrate` | `apps/api/Dockerfile` (one-shot) | `backend` | None | Runs `alembic upgrade head` (`0008_phase08_evaluation_jobs`) + idempotent `bootstrap_admin.py` |
| `api` | `apps/api/Dockerfile` | `backend`, `frontend` | `127.0.0.1:${STRATUM_API_PORT:-8000}:8000` | `cap_drop: ALL`, `no-new-privileges`, `mem_limit: 1g`, `pids_limit: 256` |
| `worker` | `apps/worker/Dockerfile` | `backend`, `egress` | None | Hardened Git `2.39.5+` reader, lease-fenced queue, `cap_drop: ALL`, `mem_limit: 2g` |
| `web` | `apps/web/Dockerfile` (`nginx-unprivileged:alpine`) | `frontend` | `127.0.0.1:${STRATUM_WEB_PORT:-3000}:8080` | `USER 101`, same-origin `/api/v1` proxy, CSP headers, `mem_limit: 256m` |

**Port conflict note:** If host port `8000` is occupied by another local service, set `STRATUM_API_PORT=8001` in `.env`. Internal container-to-container traffic always uses `http://api:8000`.

## 2. Bootstrap & Start

```bash
# First-time secret generation (mode 600 .env, never prints secrets)
bash scripts/bootstrap.sh

# Validate Compose quietly without leaking secrets
docker compose config --quiet

# Build and start all 5 services (4 persistent + 1 one-shot migrate)
docker compose up --build -d
docker compose ps
```

## 3. Verification Commands

```bash
# Basic health/auth/worker smoke test (nonzero exit on failure)
bash scripts/smoke_test.sh

# Full clean-export release verification (fresh isolated project -p stratum-rc1)
bash scripts/verify_release.sh
```

## 4. Isolated Stack & Data Safety

Always pass a dedicated Compose project name (`-p <name>`) and non-conflicting ports when testing so you never touch primary volume `stratum_stratum_pgdata_v1616` (or offline rollback volume `stratum_stratum_pgdata`):

```bash
STRATUM_API_PORT=8041 STRATUM_WEB_PORT=3041 docker compose -p stratum-rc1 up --build -d
# ... verify ...
docker compose -p stratum-rc1 down -v   # deletes ONLY stratum-rc1 volumes
```

## 5. ML Sidecar Connectivity (Optional)

By default `STRATUM_MODEL_MODE_ENABLED=false`, so `/health/ready` reports `model_availability.status = "not_configured"` and ML retrieval modes return explicit `not_ready` errors. To attach a local CPU fixture or GPU sidecar:
1. Generate a strong random bearer token (never commit it).
2. Start the sidecar bound to loopback / Docker gateway with explicit token verification (unauthenticated requests return `401`).
3. Set `STRATUM_ML_SIDECAR_URL` (e.g., `http://host.docker.internal:8090`) and `STRATUM_ML_SIDECAR_TOKEN` in `.env` and recreate `api` and `worker`.
4. Confirm exact adapter/model SHA-256 pinning and `VRAM` headroom (`~5.2–5.6 GB` on RTX 5070 Ti).

## 6. Stopping Safely

```bash
docker compose down
```

Never run `docker compose down -v` on the primary deployment unless intentionally destroying all repositories, snapshots, evaluations, and model registry records.
