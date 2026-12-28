#!/usr/bin/env python3
"""STRATUM v1.0.0-rc.1 — Deterministic Source-Only Release Archive & Wheel Builder.

Produces strictly under dist/release/:
  - source_manifest.json
  - STRATUM-v1.0.0-rc.1-source.zip   (deterministic timestamp & sorted POSIX entries)
  - wheels/stratum_sdk-0.1.0-py3-none-any.whl
  - wheels/stratum_cli-0.1.0-py3-none-any.whl
  - BUILD_PROVENANCE.json
  - RELEASE_NOTES.md
  - SHA256SUMS.txt

ZERO Git mutations. Strictly excludes .git, .env, .venv*, .tools, node_modules,
backups, test outputs, caches, and large model weights.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RELEASE_TAG = "v1.0.0-rc.1"
ARCHIVE_NAME = f"STRATUM-{RELEASE_TAG}-source.zip"
OUT_DIR = REPO_ROOT / "dist" / "release"
WHEELS_DIR = OUT_DIR / "wheels"

FIXED_ZIP_DT = (2026, 12, 27, 0, 0, 0)

# Strictly allowlisted root files
ALLOW_ROOT_FILES = {
    ".dockerignore",
    ".editorconfig",
    ".env.example",
    ".gitignore",
    ".python-version",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "Makefile",
    "NOTICE",
    "README.md",
    "SECURITY.md",
    "compose.yaml",
    "pyproject.toml",
    "uv.lock",
}

# Strictly allowlisted top-level directories
ALLOW_ROOT_DIRS = {
    ".github",
    "apps",
    "data",
    "db",
    "docs",
    "experiments",
    "models",
    "packages",
    "scripts",
    "tests",
}

EXCLUDE_DIR_NAMES = {
    ".git",
    ".venv",
    ".venv-ml",
    ".tools",
    ".cache",
    ".hypothesis",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".python-install",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "playwright-report",
    "test-results",
    "coverage",
    "protected_primary_backup_10b",
    ".egg-info",
}

EXCLUDE_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".pyd",
    ".safetensors",
    ".bin",
    ".pt",
    ".pth",
    ".onnx",
    ".gguf",
    ".faiss",
    ".pkl",
    ".joblib",
    ".sqlite",
    ".sqlite3",
    ".zip",
    ".tar",
    ".gz",
    ".tgz",
    ".log",
}

EXCLUDE_EXACT_NAMES = {
    ".env",
    ".coverage",
    ".DS_Store",
    "Thumbs.db",
}


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _should_include(rel: Path) -> bool:
    parts = rel.parts
    if not parts:
        return False
    for part in parts[:-1]:
        if part in EXCLUDE_DIR_NAMES or part.endswith(".egg-info"):
            return False
    name = parts[-1]
    if name in EXCLUDE_EXACT_NAMES or name.startswith(".compose.") or name.endswith(".env"):
        if name != ".env.example":
            return False
    if name.startswith(".") and name not in ALLOW_ROOT_FILES and parts[0] != ".github":
        return False
    if rel.suffix.lower() in EXCLUDE_SUFFIXES:
        return False
    # Never include local generated secrets or backup dumps anywhere
    posix = rel.as_posix().lower()
    if "protected_primary_backup" in posix or "private_key" in posix:
        return False
    return True


def _collect_files() -> list[Path]:
    files: list[Path] = []
    for root_file in sorted(ALLOW_ROOT_FILES):
        p = REPO_ROOT / root_file
        if p.is_file():
            files.append(Path(root_file))
    for root_dir in sorted(ALLOW_ROOT_DIRS):
        base = REPO_ROOT / root_dir
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                d for d in dirnames if d not in EXCLUDE_DIR_NAMES and not d.endswith(".egg-info")
            )
            for fn in sorted(filenames):
                full = Path(dirpath) / fn
                rel = full.relative_to(REPO_ROOT)
                if _should_include(rel):
                    files.append(rel)
    files.sort(key=lambda p: p.as_posix())
    return files


def _build_wheels() -> list[dict[str, object]]:
    WHEELS_DIR.mkdir(parents=True, exist_ok=True)
    for old in WHEELS_DIR.glob("*.whl"):
        old.unlink()
    uv_exe = REPO_ROOT / ".tools" / "uv" / "uv.exe"
    if not uv_exe.is_file():
        uv_exe_str = shutil.which("uv")
        if not uv_exe_str:
            raise RuntimeError("uv executable not found (.tools/uv/uv.exe or PATH).")
        uv_exe = Path(uv_exe_str)

    built: list[dict[str, object]] = []
    for pkg in ("packages/sdk", "packages/cli"):
        pkg_dir = REPO_ROOT / pkg
        cmd = [
            str(uv_exe),
            "build",
            "--wheel",
            "--offline",
            "--out-dir",
            str(WHEELS_DIR),
            str(pkg_dir),
        ]
        env = {**os.environ, "UV_CACHE_DIR": str(REPO_ROOT / ".tools" / "uv-cache")}
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)  # noqa: S603
        if proc.returncode != 0:
            # Fallback without --offline only if explicitly permitted by env
            if os.environ.get("STRATUM_ALLOW_ONLINE_BUILD") == "1":
                cmd_online = [c for c in cmd if c != "--offline"]
                proc = subprocess.run(cmd_online, capture_output=True, text=True, env=env, check=False)  # noqa: S603
            if proc.returncode != 0:
                raise RuntimeError(f"Wheel build failed for {pkg}:\n{proc.stdout}\n{proc.stderr}")
    for whl in sorted(WHEELS_DIR.glob("*.whl")):
        built.append(
            {
                "filename": whl.name,
                "size_bytes": whl.stat().st_size,
                "sha256": _sha256_file(whl),
            }
        )
    if len(built) != 2:
        raise RuntimeError(f"Expected 2 wheels (sdk + cli), built {len(built)}: {built}")
    return built


def _build_source_archive(files: list[Path]) -> tuple[dict[str, object], dict[str, object]]:
    zip_path = OUT_DIR / ARCHIVE_NAME
    manifest_entries: list[dict[str, object]] = []

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in files:
            full = REPO_ROOT / rel
            posix = rel.as_posix()
            data = full.read_bytes()
            is_exec = posix.endswith(".sh")
            if is_exec:
                data = data.replace(b"\r\n", b"\n")
            sha = hashlib.sha256(data).hexdigest()
            info = zipfile.ZipInfo(filename=posix, date_time=FIXED_ZIP_DT)
            info.compress_type = zipfile.ZIP_DEFLATED
            # Preserve executable bit for shell scripts
            info.external_attr = ((0o100755 if is_exec else 0o100644) << 16)
            zf.writestr(info, data)
            manifest_entries.append(
                {
                    "path": posix,
                    "size_bytes": len(data),
                    "sha256": sha,
                    "executable": is_exec,
                }
            )

    manifest = {
        "release_tag": RELEASE_TAG,
        "archive": ARCHIVE_NAME,
        "source_mode": "clean_allowlisted_source_export",
        "git_history_modified": False,
        "file_count": len(manifest_entries),
        "total_uncompressed_bytes": sum(int(e["size_bytes"]) for e in manifest_entries),
        "files": manifest_entries,
    }
    manifest_path = OUT_DIR / "source_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")

    # Verify original master README is preserved inside the manifest
    orig_entry = next(
        (e for e in manifest_entries if e["path"] == "docs/specification/ORIGINAL_MASTER_README.md"),
        None,
    )
    if not orig_entry:
        raise RuntimeError("Missing docs/specification/ORIGINAL_MASTER_README.md in release manifest.")

    archive_meta = {
        "filename": ARCHIVE_NAME,
        "size_bytes": zip_path.stat().st_size,
        "sha256": _sha256_file(zip_path),
        "file_count": len(manifest_entries),
    }
    return archive_meta, manifest


def _write_release_notes(archive_meta: dict[str, object], wheels: list[dict[str, object]]) -> None:
    lines = [
        f"# STRATUM Release Notes — `{RELEASE_TAG}`",
        "",
        f"- **Source Archive:** `{archive_meta['filename']}` (`{archive_meta['size_bytes']}` bytes, `{archive_meta['file_count']}` files)",
        f"- **Archive SHA-256:** `{archive_meta['sha256']}`",
        "- **License:** Apache-2.0 (original code & docs; third-party repos/models retain their licenses — see `NOTICE`)",
        "- **Deployment Boundary:** Local-first single-workstation loopback profile (`127.0.0.1` only)",
        "- **Clean Verification Mode:** Checksum-verified clean source export (Git history intentionally untouched per user decision)",
        "",
        "## Wheels",
    ]
    for w in wheels:
        lines.append(f"- `wheels/{w['filename']}` (`{w['sha256']}`)")
    lines.extend(
        [
            "",
            "## Headline Scientific Verdicts (`stratum_py_real_final_v2`)",
            "- `H1` (Acquisition, `P1` vs `B6` changed `n=27`): **SUPPORTED** (`+50.62 pp` R@5, `95% CI [+30.86, +70.37]`, exact McNemar `p=0.001312`)",
            "- `H2` (Retention, `P1` vs `B7` unchanged `s0->s2` `n=12`): **NOT SUPPORTED** (`P1` loss `+25.00 pp` vs `B7` `+2.78 pp`)",
            "- `H3` (Version Consistency): **SUPPORTED** (`0` published violations vs `86.4%` raw top-1 invalid for `A5`)",
            "- `H4` (Update Economics vs `B8` `cand-03` `pluggy` `39.611 s`): **NOT SUPPORTED** (`dyn=0.002324 s` PASS; 3-repo `consol=21.932 s`, `55.37%` FAIL; scope caveat preserved)",
            "",
            "## Verification & Checksums",
            "Verify every release artifact before extracting:",
            "```bash",
            "sha256sum -c SHA256SUMS.txt",
            "```",
            "",
            "## Suggested Future Git Tag Commands (NOT EXECUTED)",
            "```bash",
            "# Review git status first before staging anything",
            "# git add <reviewed-paths>",
            f"# git commit -m \"Release STRATUM {RELEASE_TAG}\"",
            f"# git tag -a {RELEASE_TAG} -m \"STRATUM {RELEASE_TAG} (local-first release candidate)\"",
            "```",
        ]
    )
    (OUT_DIR / "RELEASE_NOTES.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    files = _collect_files()
    print(f"Collected {len(files)} allowlisted release files.")

    # Quick sanity check: no secrets or forbidden paths slipped in
    forbidden = [p.as_posix() for p in files if p.name == ".env" or "protected_primary_backup" in p.as_posix() or p.parts[0] == ".git"]
    if forbidden:
        raise RuntimeError(f"Forbidden paths detected in release list: {forbidden}")

    archive_meta, _ = _build_source_archive(files)
    print(f"Built {archive_meta['filename']} ({archive_meta['size_bytes']} bytes, sha256={archive_meta['sha256']})")

    wheels = _build_wheels()
    print(f"Built {len(wheels)} wheels: {[w['filename'] for w in wheels]}")

    orig_readme_sha = hashlib.sha256(
        (REPO_ROOT / "docs" / "specification" / "ORIGINAL_MASTER_README.md")
        .read_bytes()
        .replace(b"\r\n", b"\n")
    ).hexdigest()
    if orig_readme_sha != "b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf":
        raise RuntimeError(f"ORIGINAL_MASTER_README.md hash mismatch: {orig_readme_sha}")

    provenance = {
        "release_tag": RELEASE_TAG,
        "built_at_utc": datetime.now(UTC).isoformat(),
        "python_version": sys.version.split()[0],
        "git_history_modified": False,
        "original_master_readme_lf_sha256": orig_readme_sha,
        "archive": archive_meta,
        "wheels": wheels,
        "excluded_external_models": {
            "Qwen/Qwen2.5-Coder-1.5B-Instruct": "2e1fd397ee46e1388853d2af2c993145b0f1098a",
            "BAAI/bge-small-en-v1.5": "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        },
        "source_manifest_sha256": _sha256_file(OUT_DIR / "source_manifest.json"),
    }
    (OUT_DIR / "BUILD_PROVENANCE.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8", newline="\n")

    _write_release_notes(archive_meta, wheels)

    # Write SHA256SUMS.txt covering every artifact inside dist/release/
    sum_lines: list[str] = []
    for p in sorted(OUT_DIR.rglob("*")):
        if p.is_file() and p.name not in {"SHA256SUMS.txt", ".gitignore"}:
            rel_posix = p.relative_to(OUT_DIR).as_posix()
            sum_lines.append(f"{_sha256_file(p)}  {rel_posix}")
    (OUT_DIR / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote SHA256SUMS.txt ({len(sum_lines)} entries).")


if __name__ == "__main__":
    main()
