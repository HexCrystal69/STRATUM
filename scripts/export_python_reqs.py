#!/usr/bin/env python3
"""Export exact installed distribution lists (excluding local editable stratum*) to requirements files."""

from __future__ import annotations

import importlib.metadata as meta
import json
import sys
from pathlib import Path


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("Usage: export_python_reqs.py <out_txt> <out_json>")
    out_txt = Path(sys.argv[1])
    out_json = Path(sys.argv[2])
    out_txt.parent.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[str, str, str]] = []
    for dist in meta.distributions():
        name = (dist.metadata.get("Name") or "").strip()
        if not name or name.lower().startswith("stratum"):
            continue
        ver = dist.version.strip()
        # Normalize local version suffix (+cu128) only for pip requirement note; keep raw in JSON
        lic = (dist.metadata.get("License-Expression") or dist.metadata.get("License") or "").strip()
        lic_short = lic.splitlines()[0][:120] if lic else "UNDECLARED"
        rows.append((name, ver, lic_short))
    rows.sort(key=lambda r: r[0].lower())
    seen: set[str] = set()
    dedup: list[tuple[str, str, str]] = []
    for r in rows:
        k = r[0].lower()
        if k not in seen:
            seen.add(k)
            dedup.append(r)
    out_txt.write_text("\n".join(f"{n}=={v}" for n, v, _ in dedup) + "\n", encoding="utf-8")
    out_json.write_text(
        json.dumps([{"name": n, "version": v, "license": lic} for n, v, lic in dedup], indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Exported {len(dedup)} packages -> {out_txt.name}")


if __name__ == "__main__":
    main()
