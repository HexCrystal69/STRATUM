"""Minimal STRATUM CLI reusing `stratum_sdk` and `/api/v1` (zero direct DB/sidecar access).

Security:
  - NO `--password` CLI flag (uses `STRATUM_PASSWORD` env var or interactive `getpass`).
  - Never prints cookies, CSRF tokens, or raw passwords.
  - Nonzero exit codes on HTTP errors, timeouts, unavailable runtimes, or failed jobs.
  - Valid retrieval abstention exits 0 with explicit `abstained=true`.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from typing import Any

from stratum_sdk import DEFAULT_BASE_URL, StratumClient, StratumClientError

from stratum_cli import __version__


def _emit(data: Any, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2))
        return
    if isinstance(data, dict):
        for k, v in data.items():
            if k in ("csrf_token",):
                continue
            print(f"{k}: {v}")
    else:
        print(data)


def _get_credentials(args: argparse.Namespace) -> tuple[str, str]:
    user = args.username or os.environ.get("STRATUM_USERNAME", "").strip()
    if not user:
        user = input("Username: ").strip()
    pw = os.environ.get("STRATUM_PASSWORD", "")
    if not pw:
        pw = getpass.getpass("Password: ")
    if not user or not pw:
        raise ValueError("Username and password are required (via STRATUM_PASSWORD or prompt).")
    return user, pw


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stratum", description="STRATUM research retrieval CLI")
    p.add_argument("--version", action="version", version=f"stratum-cli {__version__}")
    p.add_argument(
        "--base-url",
        default=os.environ.get("STRATUM_BASE_URL", DEFAULT_BASE_URL),
        help=f"STRATUM API base URL (default: {DEFAULT_BASE_URL})",
    )
    p.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout in seconds")
    p.add_argument(
        "--username",
        default="",
        help="Username (password via STRATUM_PASSWORD or prompt)",
    )
    p.add_argument("--json", action="store_true", help="Emit JSON output")

    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health", help="Check /health/ready")

    p_login = sub.add_parser("auth-check", help="Authenticate and verify /api/v1/auth/me")
    p_login.add_argument("--logout", action="store_true", help="Also log out immediately")

    sub.add_parser("repos", help="List authorized repositories")

    p_reg = sub.add_parser("import", help="Register repository and enqueue ingestion job")
    p_reg.add_argument("--name", required=True)
    p_reg.add_argument(
        "--origin-kind",
        choices=["https_allowlisted", "local_fixture"],
        required=True,
    )
    p_reg.add_argument("--origin-url", required=True)
    p_reg.add_argument("--commit", required=True, help="Exact 40-char commit SHA")
    p_reg.add_argument("--allow-training", action="store_true")
    p_reg.add_argument("--wait", action="store_true")

    p_sync = sub.add_parser("sync", help="Sync repository to an exact descendant commit SHA")
    p_sync.add_argument("--repo-id", required=True)
    p_sync.add_argument("--commit", required=True)
    p_sync.add_argument("--wait", action="store_true")

    p_q = sub.add_parser("query", help="Run version-pinned retrieval query")
    p_q.add_argument("--repo-id", required=True)
    p_q.add_argument("--commit", required=True)
    p_q.add_argument("--text", required=True)
    p_q.add_argument("--mode", default="bm25")
    p_q.add_argument("--top-k", type=int, default=10)
    p_q.add_argument("--checkpoint-key", default=None)

    p_job = sub.add_parser("job", help="Inspect or wait on a durable job")
    p_job.add_argument("job_id")
    p_job.add_argument("--wait", action="store_true")
    p_job.add_argument("--cancel", action="store_true")

    p_eval = sub.add_parser("evaluate", help="Enqueue allowlisted fixture_smoke_v1 evaluation")
    p_eval.add_argument("--repo-id", required=True)
    p_eval.add_argument("--commit", required=True)
    p_eval.add_argument("--mode", default="bm25")
    p_eval.add_argument("--checkpoint-key", default=None)
    p_eval.add_argument("--seed", type=int, default=42)
    p_eval.add_argument("--wait", action="store_true")

    sub.add_parser("models", help="List registered checkpoints")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        with StratumClient(args.base_url, timeout_seconds=args.timeout) as client:
            if args.cmd == "health":
                res = client.health_ready()
                _emit(res, as_json=args.json)
                return 0 if res.get("status") == "ready" else 2

            user, pw = _get_credentials(args)
            client.login(user, pw)
            try:
                if args.cmd == "auth-check":
                    me = client.me()
                    me.pop("csrf_token", None)
                    _emit(me, as_json=args.json)
                    return 0
                if args.cmd == "repos":
                    _emit(client.list_repositories(), as_json=args.json)
                    return 0
                if args.cmd == "import":
                    out = client.register_repository(
                        name=args.name,
                        origin_kind=args.origin_kind,
                        origin_url=args.origin_url,
                        commit_or_ref=args.commit,
                        allow_parametric_training=args.allow_training,
                    )
                    if args.wait:
                        final_job = client.wait_for_job(out["job"]["id"])
                        out["job"] = final_job
                        _emit(out, as_json=args.json)
                        return 0 if final_job.get("status") == "succeeded" else 3
                    _emit(out, as_json=args.json)
                    return 0
                if args.cmd == "sync":
                    out = client.sync_repository(args.repo_id, commit_or_ref=args.commit)
                    job = out.get("job")
                    if args.wait and isinstance(job, dict):
                        final_job = client.wait_for_job(job["id"])
                        out["job"] = final_job
                        _emit(out, as_json=args.json)
                        return 0 if final_job.get("status") == "succeeded" else 3
                    _emit(out, as_json=args.json)
                    return 0
                if args.cmd == "query":
                    out = client.query(
                        repository_id=args.repo_id,
                        commit_sha=args.commit,
                        query=args.text,
                        mode=args.mode,
                        top_k=args.top_k,
                        checkpoint_key=args.checkpoint_key,
                    )
                    _emit(out, as_json=args.json)
                    return 0  # valid abstention is exit 0 with abstained=true
                if args.cmd == "job":
                    if args.cancel:
                        out = client.cancel_job(args.job_id)
                    elif args.wait:
                        out = client.wait_for_job(args.job_id)
                    else:
                        out = client.get_job(args.job_id)
                    _emit(out, as_json=args.json)
                    if args.wait and out.get("status") != "succeeded":
                        return 3
                    return 0
                if args.cmd == "evaluate":
                    out = client.enqueue_evaluation(
                        repository_id=args.repo_id,
                        commit_sha=args.commit,
                        mode=args.mode,
                        checkpoint_key=args.checkpoint_key,
                        seed=args.seed,
                    )
                    if args.wait:
                        final_job = client.wait_for_job(out["job_id"])
                        out["final_job"] = final_job
                        if final_job.get("status") == "succeeded":
                            run_id = (final_job.get("result") or {}).get("evaluation_run_id")
                            if run_id:
                                out["evaluation"] = client.get_evaluation(run_id)
                        _emit(out, as_json=args.json)
                        return 0 if final_job.get("status") == "succeeded" else 3
                    _emit(out, as_json=args.json)
                    return 0
                if args.cmd == "models":
                    _emit(client.list_models(), as_json=args.json)
                    return 0
            finally:
                client.logout()
    except StratumClientError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 4
    except TimeoutError as exc:
        print(f"TIMEOUT: {exc}", file=sys.stderr)
        return 5
    except ValueError as exc:
        print(f"INVALID_INPUT: {exc}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
