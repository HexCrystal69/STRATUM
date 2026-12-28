"""Minimal typed Python 3.11 SDK reusing STRATUM /api/v1, cookies, and CSRF.

Security invariants:
  - Never accesses PostgreSQL or ML sidecar directly.
  - Enforces TLS verification on non-loopback HTTPS URLs (verify=True default).
  - Keeps session cookie and CSRF token strictly in memory (never logs/prints them).
  - Bounded timeouts; retries only idempotent GET requests or callers passing Idempotency-Key.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

import httpx

from stratum_sdk.errors import StratumClientError

DEFAULT_BASE_URL = "http://127.0.0.1:8001"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _validate_base_url(base_url: str) -> str:
    cleaned = base_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid STRATUM base URL: {base_url!r}")
    if parsed.scheme == "http" and (parsed.hostname or "") not in _LOOPBACK_HOSTS:
        raise ValueError("Refusing plain HTTP for non-loopback host; use HTTPS.")
    return cleaned


class StratumClient:
    """Synchronous typed client for the STRATUM REST API."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout_seconds: float = 30.0,
        csrf_header: str = "X-STRATUM-CSRF",
        verify_tls: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.timeout_seconds = timeout_seconds
        self.csrf_header = csrf_header
        self._csrf_token: str | None = None
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=timeout_seconds,
            verify=verify_tls,
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> StratumClient:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        allow_503_json: bool = False,
    ) -> dict[str, Any]:
        req_headers = dict(headers or {})
        if method.upper() in ("POST", "PUT", "PATCH", "DELETE") and self._csrf_token:
            req_headers.setdefault(self.csrf_header, self._csrf_token)

        resp = self._http.request(
            method.upper(),
            path,
            params=params,
            json=json_body,
            headers=req_headers,
        )
        if allow_503_json and resp.status_code == 503:
            try:
                return dict(resp.json())
            except ValueError:
                pass  # non-JSON 503 falls through to StratumClientError
        if resp.status_code >= 400:
            code = f"HTTP_{resp.status_code}"
            msg = resp.reason_phrase or "Request failed"
            cid: str | None = None
            try:
                body = resp.json()
                err = body.get("error", {}) if isinstance(body, dict) else {}
                if isinstance(err, dict):
                    code = str(err.get("code", code))
                    msg = str(err.get("message", msg))
                    raw_cid = err.get("correlation_id")
                    cid = str(raw_cid) if raw_cid else None
            except ValueError:
                pass  # keep fallback HTTP error code/message
            raise StratumClientError(resp.status_code, code, msg, correlation_id=cid)
        if resp.status_code == 204 or not resp.content:
            return {}
        data = resp.json()
        return dict(data) if isinstance(data, dict) else {"data": data}

    # --- Health & Auth ---
    def health_live(self) -> dict[str, Any]:
        return self._request("GET", "/health/live")

    def health_ready(self) -> dict[str, Any]:
        return self._request("GET", "/health/ready", allow_503_json=True)

    def login(self, username: str, password: str) -> dict[str, Any]:
        data = self._request(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": username, "password": password},
        )
        tok = data.get("csrf_token")
        if isinstance(tok, str) and tok:
            self._csrf_token = tok
        return data

    def logout(self) -> None:
        try:
            self._request("POST", "/api/v1/auth/logout")
        finally:
            self._csrf_token = None

    def me(self) -> dict[str, Any]:
        data = self._request("GET", "/api/v1/auth/me")
        tok = data.get("csrf_token")
        if isinstance(tok, str) and tok:
            self._csrf_token = tok
        return data

    # --- Repositories / Snapshots / Diff / Evidence ---
    def list_repositories(self, *, limit: int = 25, offset: int = 0) -> dict[str, Any]:
        return self._request(
            "GET", "/api/v1/repositories", params={"limit": limit, "offset": offset}
        )

    def register_repository(
        self,
        *,
        name: str,
        origin_kind: str,
        origin_url: str,
        commit_or_ref: str,
        allow_parametric_training: bool = False,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        hdrs = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        return self._request(
            "POST",
            "/api/v1/repositories",
            json_body={
                "name": name,
                "origin_kind": origin_kind,
                "origin_url": origin_url,
                "commit_or_ref": commit_or_ref,
                "allow_parametric_training": allow_parametric_training,
            },
            headers=hdrs,
        )

    def get_repository(self, repo_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/v1/repositories/{repo_id}")

    def sync_repository(
        self,
        repo_id: str,
        *,
        commit_or_ref: str,
        expected_base_sha: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        hdrs = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        body: dict[str, Any] = {"commit_or_ref": commit_or_ref}
        if expected_base_sha:
            body["expected_base_sha"] = expected_base_sha
        return self._request(
            "POST", f"/api/v1/repositories/{repo_id}/sync", json_body=body, headers=hdrs
        )

    def delete_repository(self, repo_id: str, *, confirm_name: str) -> dict[str, Any]:
        return self._request(
            "DELETE",
            f"/api/v1/repositories/{repo_id}",
            params={"confirm_name": confirm_name},
        )

    def list_snapshots(self, repo_id: str, *, limit: int = 25, offset: int = 0) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/api/v1/repositories/{repo_id}/snapshots",
            params={"limit": limit, "offset": offset},
        )

    def get_diff(self, repo_id: str, *, from_sha: str, to_sha: str) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/api/v1/repositories/{repo_id}/diff",
            params={"from": from_sha, "to": to_sha},
        )

    def get_evidence(self, repo_id: str, commit_sha: str, symbol_version_id: str) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/symbols/{symbol_version_id}",
        )

    # --- Retrieval ---
    def list_modes(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/retrieval/modes")

    def query(
        self,
        *,
        repository_id: str,
        commit_sha: str,
        query: str,
        mode: str = "bm25",
        top_k: int = 10,
        allow_degraded: bool = False,
        checkpoint_key: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "repository_id": repository_id,
            "commit_sha": commit_sha,
            "query": query,
            "mode": mode,
            "top_k": top_k,
            "allow_degraded": allow_degraded,
        }
        if checkpoint_key:
            body["checkpoint_key"] = checkpoint_key
        return self._request("POST", "/api/v1/retrieval/query", json_body=body)

    # --- Jobs ---
    def list_jobs(
        self, *, limit: int = 25, offset: int = 0, status: str | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if status:
            params["status"] = status
        return self._request("GET", "/api/v1/jobs", params=params)

    def get_job(self, job_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/v1/jobs/{job_id}")

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/v1/jobs/{job_id}/cancel")

    def retry_job(self, job_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/v1/jobs/{job_id}/retry")

    def wait_for_job(
        self,
        job_id: str,
        *,
        poll_interval_seconds: float = 0.5,
        timeout_seconds: float = 120.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_seconds
        while True:
            job = self.get_job(job_id)
            if job.get("status") in ("succeeded", "failed", "cancelled"):
                return job
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for job {job_id} after {timeout_seconds}s")
            time.sleep(poll_interval_seconds)

    # --- Models & Evaluations ---
    def list_models(self, *, repository_id: str | None = None) -> dict[str, Any]:
        params = {"repository_id": repository_id} if repository_id else None
        return self._request("GET", "/api/v1/models", params=params)

    def enqueue_evaluation(
        self,
        *,
        repository_id: str,
        commit_sha: str,
        mode: str = "bm25",
        protocol_id: str = "fixture_smoke_v1",
        checkpoint_key: str | None = None,
        seed: int = 42,
        top_k: int = 10,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        hdrs = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        body: dict[str, Any] = {
            "repository_id": repository_id,
            "commit_sha": commit_sha,
            "protocol_id": protocol_id,
            "mode": mode,
            "seed": seed,
            "top_k": top_k,
        }
        if checkpoint_key:
            body["checkpoint_key"] = checkpoint_key
        return self._request("POST", "/api/v1/evaluations", json_body=body, headers=hdrs)

    def list_evaluations(self, *, limit: int = 50, mode: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if mode:
            params["mode"] = mode
        return self._request("GET", "/api/v1/evaluations", params=params)

    def get_evaluation(self, run_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/v1/evaluations/{run_id}")
