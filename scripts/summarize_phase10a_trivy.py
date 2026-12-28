#!/usr/bin/env python3
"""Summarize Trivy 0.77.0 JSON reports without printing secret values or huge dumps."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

SCAN_DIR = Path(__file__).resolve().parent.parent / "artifacts" / "phase10a_scans"


def summarize_report(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"file": path.name, "present": False}
    data = json.loads(path.read_text("utf-8"))
    vuln_sev: Counter[str] = Counter()
    vuln_high_crit: list[dict[str, str]] = []
    secret_hits: list[dict[str, str]] = []
    misconfig_sev: Counter[str] = Counter()
    misconfig_items: list[dict[str, str]] = []

    for res in data.get("Results") or []:
        target = str(res.get("Target", ""))
        for v in res.get("Vulnerabilities") or []:
            sev = str(v.get("Severity", "UNKNOWN"))
            vuln_sev[sev] += 1
            if sev in ("CRITICAL", "HIGH"):
                vuln_high_crit.append(
                    {
                        "id": str(v.get("VulnerabilityID", "")),
                        "sev": sev,
                        "pkg": str(v.get("PkgName", "")),
                        "installed": str(v.get("InstalledVersion", "")),
                        "fixed": str(v.get("FixedVersion", "")),
                        "target": target,
                    }
                )
        for s in res.get("Secrets") or []:
            secret_hits.append(
                {
                    "rule": str(s.get("RuleID", "")),
                    "sev": str(s.get("Severity", "")),
                    "target": target,
                    "line": str(s.get("StartLine", "")),
                }
            )
        for m in res.get("Misconfigurations") or []:
            sev = str(m.get("Severity", "UNKNOWN"))
            misconfig_sev[sev] += 1
            if sev in ("CRITICAL", "HIGH", "MEDIUM"):
                misconfig_items.append(
                    {
                        "id": str(m.get("ID", "")),
                        "sev": sev,
                        "title": str(m.get("Title", ""))[:120],
                        "target": target,
                    }
                )

    return {
        "file": path.name,
        "present": True,
        "artifact_name": data.get("ArtifactName"),
        "vuln_counts": dict(vuln_sev),
        "vuln_high_crit_count": len(vuln_high_crit),
        "vuln_high_crit_sample": vuln_high_crit[:40],
        "secret_count": len(secret_hits),
        "secret_hits_redacted": secret_hits[:20],
        "misconfig_counts": dict(misconfig_sev),
        "misconfig_items": misconfig_items[:30],
    }


def main() -> None:
    names = [
        "trivy_fs_report.json",
        "trivy_python_envs.json",
        "trivy_image_api.json",
        "trivy_image_worker.json",
        "trivy_image_web.json",
        "trivy_image_postgres.json",
    ]
    summary = {n: summarize_report(SCAN_DIR / n) for n in names}
    out = SCAN_DIR / "trivy_summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for n, s in summary.items():
        if not s["present"]:
            print(f"{n}: MISSING")
            continue
        print(
            f"{n}: vulns={s['vuln_counts']} (H/C={s['vuln_high_crit_count']}) "
            f"secrets={s['secret_count']} misconfig={s['misconfig_counts']}"
        )
    ver_p = SCAN_DIR / "trivy_version.json"
    if ver_p.is_file():
        print("TRIVY_VERSION:", ver_p.read_text("utf-8").strip())


if __name__ == "__main__":
    main()
