# STRATUM FastAPI Service — Python 3.11, non-root, locked uv dependencies (no ML/CUDA)
FROM python:3.11-slim-trixie AS builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY packages/core/pyproject.toml packages/core/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml

RUN uv sync --frozen --no-dev --no-install-workspace --package stratum-api

COPY packages/core/stratum_core packages/core/stratum_core
COPY apps/api/stratum_api apps/api/stratum_api
COPY db db
COPY scripts/bootstrap_admin.py scripts/bootstrap_admin.py

RUN uv sync --frozen --no-dev --no-editable --package stratum-api

FROM python:3.11-slim-trixie AS runtime

RUN apt-get update && \
    apt-get upgrade -y --no-install-recommends && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd --system --gid 10001 stratum && \
    useradd --system --uid 10001 --gid stratum --no-create-home stratum && \
    mkdir -p /app/artifacts && chown -R stratum:stratum /app/artifacts && \
    python -m pip uninstall -y pip setuptools wheel >/dev/null 2>&1 || true

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/db /app/db
COPY --from=builder /app/scripts/bootstrap_admin.py /app/scripts/bootstrap_admin.py

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STRATUM_ARTIFACTS_DIR="/app/artifacts"

USER stratum
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3).read()"]

CMD ["uvicorn", "stratum_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
