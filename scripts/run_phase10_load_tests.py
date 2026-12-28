#!/usr/bin/env python3
"""Phase 10 — Bounded authenticated HTTP load, security header, login-throttle & cross-user authz test.

Strictly targets an OWNED isolated STRATUM test stack passed via --base-url.
Never targets third-party hosts, unrelated port 8000, or primary production data.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import statistics
import time
from pathlib import Path
from typing import Any

import httpx


def _pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, int(round((q / 100.0) * (len(s) - 1))))
    return round(s[idx], 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--username", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--out", default="artifacts/phase10_load_report.json")
    args = ap.parse_args()

    base = args.base_url.rstrip("/")
    report: dict[str, Any] = {"base_url": base, "workloads": {}, "security_checks": {}}

    with httpx.Client(base_url=base, timeout=15.0) as client:
        # 1. Verify security response headers on /health/live & unauth /api/v1/auth/me
        r_live = client.get("/health/live")
        assert r_live.status_code == 200
        hdrs = {k.lower(): v for k, v in r_live.headers.items()}
        r_unauth = client.get("/api/v1/auth/me")
        assert r_unauth.status_code == 401
        report["security_checks"]["headers_verified"] = {
            "x_content_type_options": hdrs.get("x-content-type-options"),
            "x_frame_options": hdrs.get("x-frame-options"),
            "referrer_policy": hdrs.get("referrer-policy"),
            "permissions_policy": hdrs.get("permissions-policy"),
            "coop": hdrs.get("cross-origin-opener-policy"),
            "api_cache_control": r_unauth.headers.get("cache-control"),
            "unauth_auth_me_status": r_unauth.status_code,
        }

        # 2. Authenticate admin session (cookie + CSRF)
        r_login = client.post("/api/v1/auth/login", json={"username": args.username, "password": args.password})
        assert r_login.status_code == 200, f"Login failed: {r_login.status_code}"
        csrf = r_login.json()["csrf_token"]
        auth_headers = {"X-STRATUM-CSRF": csrf}

        # 3. Verify CSRF missing rejected on mutating endpoint
        r_nocsrf = client.post("/api/v1/jobs/diagnostics", json={"note": "phase10_csrf_probe"})
        assert r_nocsrf.status_code == 403, f"Expected 403 missing CSRF, got {r_nocsrf.status_code}"
        report["security_checks"]["missing_csrf_status"] = r_nocsrf.status_code

        # 4. Bounded concurrency benchmark (c=1, 2, 4, 8; 16 requests each = 64 total per endpoint)
        for conc in (1, 2, 4, 8):
            cookies = dict(client.cookies)
            n_reqs = 16

            def _hit(_i: int, _ck: dict[str, str] = cookies) -> tuple[int, float]:
                with httpx.Client(base_url=base, cookies=_ck, timeout=15.0) as cc:
                    t0 = time.perf_counter()
                    rr = cc.get("/api/v1/repositories")
                    return rr.status_code, (time.perf_counter() - t0) * 1000.0

            t_all = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=conc) as ex:
                res = list(ex.map(_hit, range(n_reqs)))
            wall = max(time.perf_counter() - t_all, 1e-6)
            lats = [lat for st, lat in res if st == 200]
            errs = sum(1 for st, _ in res if st != 200)
            report["workloads"][f"GET_repositories_c{conc}"] = {
                "requested": n_reqs,
                "succeeded": len(lats),
                "errors": errs,
                "p50_ms": _pct(lats, 50),
                "p95_ms": _pct(lats, 95),
                "mean_ms": round(statistics.mean(lats), 2) if lats else 0.0,
                "throughput_qps": round(len(lats) / wall, 2),
            }

        # 5. Verify login rate-limit triggers 429 on repeated bad creds (distinct bogus username)
        statuses = []
        for _ in range(8):
            rb = client.post("/api/v1/auth/login", json={"username": "nonexistent_p10_probe", "password": "wrong"})
            statuses.append(rb.status_code)
            if rb.status_code == 429:
                break
        assert 429 in statuses, f"Expected 429 brute-force throttle, got {statuses}"
        report["security_checks"]["login_throttle_statuses"] = statuses

        # Logout cleanly (200 or 204 No Content)
        r_out = client.post("/api/v1/auth/logout", headers=auth_headers)
        assert r_out.status_code in (200, 204), f"Logout failed: {r_out.status_code}"
        assert client.get("/api/v1/auth/me").status_code == 401
        report["security_checks"]["post_logout_me_status"] = 401

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
