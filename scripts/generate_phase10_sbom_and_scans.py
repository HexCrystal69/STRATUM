#!/usr/bin/env python3
"""Generate real Phase 10 CycloneDX 1.5 SBOM, license inventory, secret scan & route authz matrix.

Pure local execution (zero external uploads, zero secret values printed).
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = ROOT / "artifacts"
SEC_DOCS = ROOT / "docs" / "security"

SECRET_PATTERNS = [
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github_pat", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("slack_token", re.compile(r"xox[baprs]-[0-9A-Za-z-]{10,}")),
    ("hf_token", re.compile(r"hf_[A-Za-z0-9]{25,}")),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{32,}")),
]

ROUTE_POLICY_MAP: dict[tuple[str, str], dict[str, str]] = {
    ("GET", "/health/live"): {"auth": "public_minimal", "scope": "liveness_only"},
    ("GET", "/health/ready"): {"auth": "public_minimal", "scope": "readiness_no_secrets"},
    ("POST", "/api/v1/auth/login"): {"auth": "public_rate_limited", "scope": "argon2id_session_issue"},
    ("POST", "/api/v1/auth/logout"): {"auth": "authenticated_csrf", "scope": "own_session_revoke"},
    ("GET", "/api/v1/auth/me"): {"auth": "authenticated", "scope": "own_user_only"},
    ("GET", "/api/v1/repositories"): {"auth": "authenticated", "scope": "authorized_memberships_filtered"},
    ("POST", "/api/v1/repositories"): {"auth": "authenticated_csrf", "scope": "server_assigned_owner"},
    ("GET", "/api/v1/repositories/{repo_id}"): {"auth": "member_viewer", "scope": "repo_id_scoped"},
    ("DELETE", "/api/v1/repositories/{repo_id}"): {"auth": "member_owner_csrf", "scope": "confirm_name_required"},
    ("POST", "/api/v1/repositories/{repo_id}/sync"): {"auth": "member_maintainer_csrf", "scope": "first_parent_allowlisted"},
    ("GET", "/api/v1/repositories/{repo_id}/diff"): {"auth": "member_viewer", "scope": "same_repo_both_snapshots"},
    ("GET", "/api/v1/repositories/{repo_id}/snapshots"): {"auth": "member_viewer", "scope": "repo_id_scoped"},
    ("GET", "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/dynamic-memory"): {"auth": "member_viewer", "scope": "exact_repo_and_commit"},
    ("GET", "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/structure"): {"auth": "member_viewer", "scope": "exact_repo_and_commit"},
    ("GET", "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/symbols/{symbol_version_id}"): {"auth": "member_viewer", "scope": "composite_repo_commit_symbol_sha"},
    ("GET", "/api/v1/retrieval/modes"): {"auth": "authenticated", "scope": "honest_runtime_readiness"},
    ("POST", "/api/v1/retrieval/query"): {"auth": "member_viewer_csrf", "scope": "exact_snapshot_post_validated"},
    ("GET", "/api/v1/jobs"): {"auth": "authenticated", "scope": "owner_or_authorized_repo"},
    ("POST", "/api/v1/jobs/diagnostics"): {"auth": "authenticated_csrf", "scope": "allowlisted_probe_only"},
    ("GET", "/api/v1/jobs/{job_id}"): {"auth": "owner_or_member", "scope": "job_id_scoped"},
    ("POST", "/api/v1/jobs/{job_id}/cancel"): {"auth": "owner_or_maintainer_csrf", "scope": "cooperative_cancel"},
    ("POST", "/api/v1/jobs/{job_id}/retry"): {"auth": "owner_or_maintainer_csrf", "scope": "immutable_new_job_row"},
    ("GET", "/api/v1/models"): {"auth": "authenticated", "scope": "verified_registry_metadata"},
    ("GET", "/api/v1/models/audits"): {"auth": "authenticated", "scope": "scoped_lifecycle_audits"},
    ("GET", "/api/v1/models/checkpoints"): {"auth": "authenticated", "scope": "verified_registry_metadata"},
    ("GET", "/api/v1/models/checkpoints/{checkpoint_key}"): {"auth": "authenticated", "scope": "registry_key_no_raw_weights"},
    ("POST", "/api/v1/models/{checkpoint_id}/promote"): {"auth": "admin_or_owner_csrf", "scope": "cas_epoch_val_gate"},
    ("POST", "/api/v1/models/{checkpoint_id}/rollback"): {"auth": "admin_or_owner_csrf", "scope": "cas_epoch_compatible_tuple"},
    ("POST", "/api/v1/training/runs"): {"auth": "admin_or_owner_csrf", "scope": "consented_repo_gpu_lease"},
    ("POST", "/api/v1/training/consolidations"): {"auth": "admin_or_owner_csrf", "scope": "consented_repo_gpu_lease"},
    ("GET", "/api/v1/evaluations"): {"auth": "authenticated", "scope": "authorized_repo_or_public"},
    ("POST", "/api/v1/evaluations"): {"auth": "member_viewer_csrf", "scope": "allowlisted_protocol_idempotent"},
    ("GET", "/api/v1/evaluations/{run_id}"): {"auth": "authenticated_or_member", "scope": "run_repo_scoped"},
    ("GET", "/api/v1/evaluations/{run_id}/export"): {"auth": "authenticated_or_member", "scope": "safe_filename_csv_sanitized"},
}


def build_sbom() -> dict[str, Any]:
    components: list[dict[str, Any]] = []
    # Python dependencies from uv.lock
    uv_data = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))
    for pkg in uv_data.get("package", []):
        name = pkg.get("name", "")
        ver = pkg.get("version", "")
        if not name or name.startswith("stratum"):
            continue
        components.append({
            "type": "library",
            "name": name,
            "version": ver,
            "purl": f"pkg:pypi/{name}@{ver}",
            "scope": "required",
        })
    # Node dependencies from apps/web/package-lock.json
    npm_lock = json.loads((ROOT / "apps" / "web" / "package-lock.json").read_text("utf-8"))
    for path_key, info in sorted(npm_lock.get("packages", {}).items()):
        if not path_key or not path_key.startswith("node_modules/"):
            continue
        name = path_key.split("node_modules/")[-1]
        ver = info.get("version", "")
        if not name or not ver:
            continue
        comp: dict[str, Any] = {
            "type": "library",
            "name": name,
            "version": ver,
            "purl": f"pkg:npm/{name}@{ver}",
            "scope": "optional" if info.get("dev") else "required",
        }
        if info.get("license"):
            comp["licenses"] = [{"license": {"id": info["license"]}}]
        components.append(comp)

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(UTC).isoformat(),
            "component": {
                "type": "application",
                "name": "stratum",
                "version": "0.10.0",
                "licenses": [{"license": {"id": "Apache-2.0"}}],
            },
        },
        "components": components,
    }


def build_license_inventory() -> dict[str, Any]:
    npm_lock = json.loads((ROOT / "apps" / "web" / "package-lock.json").read_text("utf-8"))
    npm_counts: dict[str, int] = {}
    for pk, info in npm_lock.get("packages", {}).items():
        if pk.startswith("node_modules/"):
            lic = str(info.get("license") or "UNDECLARED")
            npm_counts[lic] = npm_counts.get(lic, 0) + 1
    return {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "project_outbound_license": "Apache-2.0",
        "models_and_weights": [
            {"id": "Qwen/Qwen2.5-Coder-1.5B-Instruct", "revision": "2e1fd397ee46e1388853d2af2c993145b0f1098a", "license": "Apache-2.0", "redistribute_in_repo": False},
            {"id": "BAAI/bge-small-en-v1.5", "revision": "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a", "license": "MIT", "redistribute_in_repo": False},
            {"id": "stratum_tiny_char_causal_lm_v1", "revision": "local_first_party_v1", "license": "Apache-2.0", "redistribute_in_repo": True},
        ],
        "benchmark_repositories": [
            {"slug": "pallets/click", "license": "BSD-3-Clause"},
            {"slug": "encode/httpx", "license": "BSD-3-Clause"},
            {"slug": "pytest-dev/pluggy", "license": "MIT"},
            {"slug": "pallets/itsdangerous", "license": "BSD-3-Clause"},
        ],
        "node_lock_license_counts": dict(sorted(npm_counts.items())),
        "python_lock_package_count": len(tomllib.loads((ROOT / "uv.lock").read_text("utf-8")).get("package", [])),
    }


def run_secret_scan() -> dict[str, Any]:
    scan_roots = ["apps", "packages", "scripts", "tests", "db", "docs", "experiments/protocols", ".github", "compose.yaml", "pyproject.toml"]
    skip_dirs = {"node_modules", ".venv", ".venv-ml", "__pycache__", "dist", "test-results", ".pytest_cache"}
    skip_exts = {".png", ".jpg", ".safetensors", ".bin", ".faiss", ".zip", ".jsonl", ".lock"}
    findings: list[dict[str, Any]] = []
    scanned = 0

    for rel_root in scan_roots:
        p = ROOT / rel_root
        if not p.exists():
            continue
        files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
        for f in files:
            if any(part in skip_dirs for part in f.parts) or f.suffix.lower() in skip_exts:
                continue
            try:
                text = f.read_text("utf-8", errors="ignore")
            except OSError:
                continue
            scanned += 1
            for lineno, line in enumerate(text.splitlines(), start=1):
                for pname, pat in SECRET_PATTERNS:
                    if pat.search(line):
                        findings.append({
                            "rule": pname,
                            "path": str(f.relative_to(ROOT)).replace("\\", "/"),
                            "line": lineno,
                            "snippet_redacted": "[REDACTED]",
                        })

    # Self-test detector with inert synthetic sentinel (never written to repo!)
    sentinel = "AKIA" + "0123456789ABCDEF"
    detector_ok = any(pat.search(sentinel) for _, pat in SECRET_PATTERNS)
    return {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "files_scanned": scanned,
        "findings_count": len(findings),
        "findings": findings,
        "synthetic_sentinel_detected": detector_ok,
        "scope_note": "Scans source/config/scripts/docs/tests/protocols; excludes .env, large weights/blobs, node_modules, .venv*.",
    }


def build_route_matrix() -> dict[str, Any]:
    oa = json.loads((ROOT / "apps" / "web" / "openapi.json").read_text("utf-8"))
    ops = sorted(
        (m.upper(), p)
        for p, d in oa["paths"].items()
        for m in d
        if m.lower() in ("get", "post", "put", "patch", "delete")
    )
    entries = []
    missing = []
    for method, path in ops:
        pol = ROUTE_POLICY_MAP.get((method, path))
        if pol is None:
            missing.append(f"{method} {path}")
        else:
            entries.append({"method": method, "path": path, **pol})
    return {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "openapi_paths": len(oa["paths"]),
        "total_operations": len(ops),
        "classified_operations": len(entries),
        "missing_operations": missing,
        "default_deny": True,
        "operations": entries,
    }


def main() -> None:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    SEC_DOCS.mkdir(parents=True, exist_ok=True)

    sbom = build_sbom()
    sbom_p = ARTIFACTS / "phase10_sbom_cyclonedx.json"
    sbom_p.write_text(json.dumps(sbom, indent=2) + "\n", "utf-8")

    lic = build_license_inventory()
    lic_p = ARTIFACTS / "phase10_license_inventory.json"
    lic_p.write_text(json.dumps(lic, indent=2) + "\n", "utf-8")

    sec = run_secret_scan()
    sec_p = ARTIFACTS / "phase10_secret_scan.json"
    sec_p.write_text(json.dumps(sec, indent=2) + "\n", "utf-8")

    rmat = build_route_matrix()
    rmat_p = SEC_DOCS / "route-authz-matrix.json"
    rmat_p.write_text(json.dumps(rmat, indent=2) + "\n", "utf-8")

    print(f"SBOM: {len(sbom['components'])} components -> {sbom_p.name} sha={hashlib.sha256(sbom_p.read_bytes()).hexdigest()[:16]}")
    print(f"LICENSES: py={lic['python_lock_package_count']} npm_kinds={len(lic['node_lock_license_counts'])} -> {lic_p.name}")
    print(f"SECRETS: scanned={sec['files_scanned']} findings={sec['findings_count']} sentinel_ok={sec['synthetic_sentinel_detected']} -> {sec_p.name}")
    print(f"ROUTES: {rmat['classified_operations']}/{rmat['total_operations']} classified, missing={rmat['missing_operations']}")
    if rmat["missing_operations"] or sec["findings_count"] > 0 or not sec["synthetic_sentinel_detected"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
