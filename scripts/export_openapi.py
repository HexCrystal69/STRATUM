"""Export FastAPI OpenAPI schema JSON without requiring a live PostgreSQL connection."""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault(
    "STRATUM_DATABASE_URL",
    "postgresql+psycopg://schema_export:unused@localhost:5432/stratum_schema_only",
)
os.environ.setdefault("STRATUM_ENV", "test")

from stratum_api.main import create_app  # noqa: E402


def main() -> int:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("apps/web/openapi.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    app = create_app()
    schema = app.openapi()
    out_path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Exported OpenAPI schema to {out_path} ({len(schema.get('paths', {}))} paths).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
