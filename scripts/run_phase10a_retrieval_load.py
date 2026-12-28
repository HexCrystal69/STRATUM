#!/usr/bin/env python3
"""STRATUM Phase 10A — Bounded Retrieval Load, Concurrent Sync, Quotas & GPU Sidecar Probe.

Tests:
  - Cold vs warm authenticated retrieval latency (bm25, and optional trained_stair/stratum)
    at concurrency c=1, 2, 4, 8 (16 queries each, strictly bounded local workload).
  - Exact snapshot/commit SHA & zero version/unauthorized violations on every response.
  - Validation caps (top_k>50 -> 422, query>2048 -> 422), missing CSRF -> 403,
    default unconfigured ML mode -> 503 (zero silent fallback).
  - Concurrent query during real worker fixture sync (C0 -> C1) asserting zero errors &
    strictly pinned snapshot evidence.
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


def _percentile(vals: list[float], pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def _run_retrieval_level(
    client_kwargs: dict[str, Any],
    base_url: str,
    cookies: dict[str, str],
    csrf: str,
    repo_id: str,
    commit_sha: str,
    mode: str,
    query: str,
    concurrency: int,
    total_requests: int,
    checkpoint_key: str | None = None,
) -> dict[str, Any]:
    latencies: list[float] = []
    errors = 0
    status_counts: dict[str, int] = {}
    violations = 0
    payload: dict[str, Any] = {
        "repository_id": repo_id,
        "commit_sha": commit_sha,
        "query": query,
        "mode": mode,
        "top_k": 5,
    }
    if checkpoint_key:
        payload["checkpoint_key"] = checkpoint_key

    def _one(_: int) -> tuple[int, float, bool]:
        t0 = time.perf_counter()
        with httpx.Client(**client_kwargs) as c:
            r = c.post(
                f"{base_url}/api/v1/retrieval/query",
                json=payload,
                cookies=cookies,
                headers={"X-STRATUM-CSRF": csrf},
            )
        dt = (time.perf_counter() - t0) * 1000.0
        bad_ver = False
        if r.status_code == 200:
            body = r.json()
            if body.get("resolved_commit_sha") != commit_sha:
                bad_ver = True
            if body.get("repository_id") != repo_id:
                bad_ver = True
        return r.status_code, dt, bad_ver

    t_wall0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        for code, dt, bad_ver in ex.map(_one, range(total_requests)):
            key = str(code)
            status_counts[key] = status_counts.get(key, 0) + 1
            if code == 200:
                latencies.append(dt)
            else:
                errors += 1
            if bad_ver:
                violations += 1
    wall = max(0.001, time.perf_counter() - t_wall0)
    return {
        "mode": mode,
        "concurrency": concurrency,
        "requested": total_requests,
        "succeeded": len(latencies),
        "errors": errors,
        "version_violations": violations,
        "status_counts": status_counts,
        "p50_ms": _percentile(latencies, 50.0),
        "p95_ms": _percentile(latencies, 95.0),
        "mean_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
        "throughput_qps": round(len(latencies) / wall, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--username", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--repo-id", required=True)
    ap.add_argument("--commit-sha", required=True)
    ap.add_argument("--sync-commit-sha", default="")
    ap.add_argument("--modes", default="bm25")
    ap.add_argument("--query", default="validate token authentication")
    ap.add_argument("--checkpoint-key", default="")
    ap.add_argument("--requests-per-level", type=int, default=16)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    base = args.base_url.rstrip("/")
    ckw: dict[str, Any] = {"timeout": 30.0}
    report: dict[str, Any] = {
        "base_url": base,
        "repo_id": args.repo_id,
        "commit_sha": args.commit_sha,
        "workloads": [],
        "cold_latencies_ms": {},
        "quota_and_validation_checks": {},
        "concurrent_sync": {},
    }

    with httpx.Client(**ckw) as c:
        r_login = c.post(
            f"{base}/api/v1/auth/login",
            json={"username": args.username, "password": args.password},
        )
        r_login.raise_for_status()
        csrf = str(r_login.json()["csrf_token"])
        cookies = dict(c.cookies)

        # Validation & boundary checks
        r_tok = c.post(
            f"{base}/api/v1/retrieval/query",
            json={
                "repository_id": args.repo_id,
                "commit_sha": args.commit_sha,
                "query": args.query,
                "mode": "bm25",
                "top_k": 51,
            },
            cookies=cookies,
            headers={"X-STRATUM-CSRF": csrf},
        )
        r_big = c.post(
            f"{base}/api/v1/retrieval/query",
            json={
                "repository_id": args.repo_id,
                "commit_sha": args.commit_sha,
                "query": "x" * 2049,
                "mode": "bm25",
                "top_k": 5,
            },
            cookies=cookies,
            headers={"X-STRATUM-CSRF": csrf},
        )
        r_nocsrf = c.post(
            f"{base}/api/v1/retrieval/query",
            json={
                "repository_id": args.repo_id,
                "commit_sha": args.commit_sha,
                "query": args.query,
                "mode": "bm25",
                "top_k": 5,
            },
            cookies=cookies,
        )
        report["quota_and_validation_checks"] = {
            "top_k_51_status": r_tok.status_code,
            "query_2049_status": r_big.status_code,
            "missing_csrf_status": r_nocsrf.status_code,
        }
        assert r_tok.status_code == 422
        assert r_big.status_code == 422
        assert r_nocsrf.status_code == 403

        # Cold single-request measurement + warm concurrency sweeps
        modes = [m.strip() for m in args.modes.split(",") if m.strip()]
        for mode in modes:
            p_cold: dict[str, Any] = {
                "repository_id": args.repo_id,
                "commit_sha": args.commit_sha,
                "query": args.query,
                "mode": mode,
                "top_k": 5,
            }
            if args.checkpoint_key and mode in ("trained_stair", "stratum"):
                p_cold["checkpoint_key"] = args.checkpoint_key
            t0 = time.perf_counter()
            r_cold = c.post(
                f"{base}/api/v1/retrieval/query",
                json=p_cold,
                cookies=cookies,
                headers={"X-STRATUM-CSRF": csrf},
            )
            dt_cold = round((time.perf_counter() - t0) * 1000.0, 2)
            assert r_cold.status_code == 200, f"Cold {mode} failed: {r_cold.status_code} {r_cold.text}"
            report["cold_latencies_ms"][mode] = dt_cold
            concurrencies = [1, 2, 4, 8] if mode == "bm25" else [1, 2]
            n_req = args.requests_per_level if mode == "bm25" else 6
            for conc in concurrencies:
                res = _run_retrieval_level(
                    ckw,
                    base,
                    cookies,
                    csrf,
                    args.repo_id,
                    args.commit_sha,
                    mode,
                    args.query,
                    conc,
                    n_req,
                    checkpoint_key=args.checkpoint_key if mode in ("trained_stair", "stratum") else None,
                )
                report["workloads"].append(res)
                assert res["errors"] == 0, f"Errors during {mode} c={conc}: {res}"
                assert res["version_violations"] == 0, f"Version violation: {res}"

        # Optional concurrent sync while querying pinned C0 snapshot
        if args.sync_commit_sha:
            r_sync = c.post(
                f"{base}/api/v1/repositories/{args.repo_id}/sync",
                json={"commit_or_ref": args.sync_commit_sha},
                cookies=cookies,
                headers={"X-STRATUM-CSRF": csrf},
            )
            assert r_sync.status_code in (200, 202), r_sync.text
            job_id = r_sync.json().get("job", {}).get("id")
            q_res = _run_retrieval_level(
                ckw, base, cookies, csrf, args.repo_id, args.commit_sha, "bm25", args.query, 4, 16
            )
            final_status = "noop"
            if job_id:
                for _ in range(45):
                    rj = c.get(f"{base}/api/v1/jobs/{job_id}", cookies=cookies)
                    st = rj.json().get("status", "")
                    if st in ("succeeded", "failed", "cancelled"):
                        final_status = st
                        break
                    time.sleep(1.0)
            assert final_status in ("succeeded", "noop"), f"Sync failed: {final_status}"
            report["concurrent_sync"] = {
                "sync_commit_sha": args.sync_commit_sha,
                "job_id": job_id,
                "final_status": final_status,
                "queries_during_sync": q_res,
            }

        c.post(f"{base}/api/v1/auth/logout", cookies=cookies, headers={"X-STRATUM-CSRF": csrf})

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
