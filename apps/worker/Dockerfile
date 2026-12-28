# STRATUM Durable Background Worker — Python 3.11 + Git, non-root, locked uv deps (no ML/CUDA)
FROM python:3.11-slim-trixie AS builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY packages/core/pyproject.toml packages/core/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml

RUN uv sync --frozen --no-dev --no-install-workspace --package stratum-worker

COPY packages/core/stratum_core packages/core/stratum_core
COPY apps/worker/stratum_worker apps/worker/stratum_worker

RUN uv sync --frozen --no-dev --no-editable --package stratum-worker

FROM python:3.11-slim-trixie AS runtime

RUN apt-get update && \
    apt-get upgrade -y --no-install-recommends && \
    apt-get install -y --no-install-recommends git ca-certificates && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd --system --gid 10001 stratum && \
    useradd --system --uid 10001 --gid stratum --no-create-home stratum && \
    mkdir -p /app/artifacts && chown -R stratum:stratum /app/artifacts && \
    python -m pip uninstall -y pip setuptools wheel >/dev/null 2>&1 || true

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STRATUM_ARTIFACTS_DIR="/app/artifacts"

USER stratum

CMD ["python", "-m", "stratum_worker.main"]
